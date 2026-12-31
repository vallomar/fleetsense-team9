"""Build the v2.0.0 forecast artifact: backtest, interval calibration and the next seven days.

python -m phase2.release --trips data/clean --arrivals data/arrivals

`trips` holds the cleaned monthly Parquet files and `arrivals` the BTS "Reporting Carrier On-Time
Performance" monthly zips. Only the scheduled arrival time is read from them, which airlines publish
before the flight, never the actual one.
"""
import argparse
import csv
import hashlib
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

from service.app import day_windows

SEED = 2026
HORIZON = 168
ZONES = 265
NAMED_ZONES = 263  # 264 and 265 are unknown or outside NYC
TOP_K = 10
AIRPORTS = {132: 'JFK', 138: 'LGA'}
FOLDS = ('2025-04-14', '2025-07-14', '2025-10-13', '2025-12-01')
ISSUE = pd.Timestamp('2026-01-01')
CALIBRATION = pd.Timedelta(days=42)
MODEL_VERSION = '2.0.0'


def load_arrivals(folder):
    frames = []
    for path in sorted(folder.glob('*.zip')):
        with zipfile.ZipFile(path) as archive:
            name = next(n for n in archive.namelist() if n.endswith('.csv'))
            data = pd.read_csv(archive.open(name), usecols=['FlightDate', 'Dest', 'CRSArrTime'])
        frames.append(data[data.Dest.isin(AIRPORTS.values())])
    data = pd.concat(frames)
    data['hour'] = pd.to_datetime(data.FlightDate) + pd.to_timedelta((data.CRSArrTime // 100) % 24, unit='h')
    data['zone_id'] = data.Dest.map({code: zone for zone, code in AIRPORTS.items()})
    return data.groupby(['hour', 'zone_id']).size().rename('n').reset_index()


def load_trips(folder):
    with duckdb.connect() as con:
        con.execute('SET threads=2')
        return con.execute("""SELECT zone_id, date_trunc('hour', pickup_datetime) AS hour, count(*) AS n
            FROM read_parquet(?) GROUP BY ALL""", [str(folder / '*.parquet')]).df()


def grid(frame, hours):
    table = frame.pivot_table(index='hour', columns='zone_id', values='n')
    return table.reindex(index=hours, columns=range(1, ZONES + 1)).fillna(0.0)


def build_features(trips, arrivals):
    """One row per hour and zone. Trip inputs are at least one full horizon (168 hours) old."""
    hours = pd.date_range('2025-01-01', ISSUE + pd.Timedelta(hours=HORIZON - 1), freq='h')
    demand = grid(trips[trips.hour < ISSUE], hours)
    demand.loc[hours >= ISSUE] = np.nan
    scheduled = grid(arrivals, hours)
    lags = {k: demand.shift(k) for k in (168, 336, 504, 672)}
    stack = np.stack([lag.values for lag in lags.values()])
    holidays = USFederalHolidayCalendar().holidays(start=hours[0], end=hours[-1])
    stamp = hours.repeat(ZONES)
    x = pd.DataFrame({f'lag_{k}h': lag.values.ravel() for k, lag in lags.items()})
    x['mean_4w'] = stack.mean(axis=0).ravel()
    x['median_4w'] = np.median(stack, axis=0).ravel()
    x['scheduled_arrivals'] = scheduled.values.ravel()
    x['arrivals_change'] = (scheduled - scheduled.shift(168)).values.ravel()
    x['airport_arrival_flag'] = (scheduled.values.ravel() > 0).astype(int)
    x['hour_of_day'] = stamp.hour
    x['day_of_week'] = stamp.dayofweek
    x['holiday'] = stamp.normalize().isin(holidays).astype(int)
    x['zone_id'] = np.tile(np.arange(1, ZONES + 1), len(hours))
    return stamp, x, demand.values.ravel()


def fit(stamp, x, y, cutoff):
    """LightGBM correction on top of the four-week median, using only hours before the cutoff."""
    train = (stamp >= pd.Timestamp('2025-01-29')) & (stamp < cutoff)
    model = lgb.LGBMRegressor(objective='l1', n_estimators=200, num_leaves=63, learning_rate=0.05,
                              random_state=SEED, deterministic=True, force_col_wise=True, n_jobs=2,
                              verbosity=-1)
    model.fit(x[train], y[train] - x.median_4w.values[train], categorical_feature=['zone_id'])
    return model


def predict(model, x, mask):
    return np.maximum(x.median_4w.values[mask] + model.predict(x[mask]), 0.0)


def shift_sums(values):
    """(hours, zones) starting at midnight to (four-hour shifts, zones)."""
    table = values.reshape(-1, ZONES)
    return table.reshape(-1, 4, ZONES).sum(axis=1)


def residual_quantiles(model, stamp, x, y, origin):
    mask = (stamp >= origin - CALIBRATION) & (stamp < origin)
    residual = shift_sums(y[mask]) - shift_sums(predict(model, x, mask))
    return np.quantile(residual, np.linspace(0, 1, 201), axis=0)


def bounds(point, quantiles, level):
    low = quantiles[round((1 - level) / 2 * 200)]
    high = quantiles[round((1 + level) / 2 * 200)]
    return np.maximum(np.floor(point + low), 0), np.maximum(np.ceil(point + high), 0)


def top_zones(totals, k=TOP_K):
    """Zone ids of the k largest totals among the named zones; ties go to the lower id."""
    order = np.argsort(-totals[:NAMED_ZONES], kind='stable')[:k]
    return [int(i) + 1 for i in order]


def rank_check(origin, actual, model, base):
    """Compare the forecast and seasonal-naive top ten with the actual top ten, shift by shift."""
    rows = []
    for i, truth in enumerate(actual):
        true_top, model_top = top_zones(truth), top_zones(model[i])
        rows.append({'shift_start': (origin + pd.Timedelta(hours=4 * i)).isoformat(),
                     'predicted_top': model_top, 'actual_top': true_top,
                     'hits': len(set(model_top) & set(true_top)),
                     'baseline_hits': len(set(top_zones(base[i])) & set(true_top))})
    return rows


def rank_summary(rows):
    return {'shifts': len(rows),
            'mean_hits': round(float(np.mean([r['hits'] for r in rows])), 2),
            'baseline_mean_hits': round(float(np.mean([r['baseline_hits'] for r in rows])), 2)}


def window_sums(origin, hourly):
    """(hours, zones) from `origin` to the windows and their (windows, zones) totals."""
    stamps = [t.isoformat() for t in pd.date_range(origin, periods=len(hourly), freq='h')]
    windows = day_windows(stamps)
    totals = np.stack([hourly[w.pop('index')].sum(axis=0) for w in windows])
    return windows, totals


def window_check(folds):
    """Score clinic-hours and overnight totals on every backtest week; keep the last week in full.
    `folds` holds (origin, actual, model, baseline) with hourly (hours, zones) arrays."""
    errors = {}
    for origin, actual, model, base in folds:
        windows, truth = window_sums(origin, actual)
        forecast, naive = window_sums(origin, model)[1], window_sums(origin, base)[1]
        for i, window in enumerate(windows):
            if window['complete']:
                pair = errors.setdefault(window['window'], ([], []))
                pair[0].append(np.abs(truth[i] - forecast[i])[:NAMED_ZONES])
                pair[1].append(np.abs(truth[i] - naive[i])[:NAMED_ZONES])
    error = {name: {'zone_windows': int(np.size(model)), 'model_mae': round(float(np.mean(model)), 2),
                    'baseline_mae': round(float(np.mean(base)), 2)} for name, (model, base) in errors.items()}
    return {'week_start': origin.date().isoformat(), 'windows': windows, 'error': error,
            'predicted': {str(z + 1): [round(float(v), 2) for v in forecast[:, z]] for z in range(truth.shape[1])},
            'actual': {str(z + 1): [int(v) for v in truth[:, z]] for z in range(truth.shape[1])}}


def segment(name, actual, model, base):
    model_mae = float(np.abs(actual - model).mean())
    base_mae = float(np.abs(actual - base).mean())
    return {'segment': name, 'rows': int(actual.size), 'model_mae': round(model_mae, 4),
            'baseline_mae': round(base_mae, 4), 'loses_to_baseline': model_mae > base_mae}


def backtest(stamp, x, y, boroughs):
    folds, scored, coverage = [], [], {p: [0, 0] for p in range(50, 100, 5)}
    ranked, rank_folds, hourly = [], [], []
    for number, text in enumerate(FOLDS, start=1):
        origin = pd.Timestamp(text)
        mask = (stamp >= origin) & (stamp < origin + pd.Timedelta(hours=HORIZON))
        point = predict(fit(stamp, x, y, origin), x, mask)
        naive = x.lag_168h.values[mask]
        folds.append({'fold': number, 'origin': text, 'model_mae': round(float(np.abs(y[mask] - point).mean()), 4),
                      'baseline_mae': round(float(np.abs(y[mask] - naive).mean()), 4)})
        scored.append(pd.DataFrame({'actual': y[mask], 'model': point, 'naive': naive,
                                    'zone_id': x.zone_id.values[mask], 'hour': x.hour_of_day.values[mask]}))
        calibration = fit(stamp, x, y, origin - CALIBRATION)
        quantiles = residual_quantiles(calibration, stamp, x, y, origin)
        actual, forecast = shift_sums(y[mask]), shift_sums(point)
        hourly.append((origin, y[mask].reshape(-1, ZONES), point.reshape(-1, ZONES), naive.reshape(-1, ZONES)))
        rows = rank_check(origin, actual, forecast, shift_sums(naive))
        rank_folds.append({'fold': number, 'origin': text} | rank_summary(rows))
        ranked += rows
        for percent, counts in coverage.items():
            low, high = bounds(forecast, quantiles, percent / 100)
            counts[0] += int(((actual >= low) & (actual <= high)).sum())
            counts[1] += actual.size
    data = pd.concat(scored)

    def score(name, part):
        return segment(name, part.actual.values, part.model.values, part.naive.values)

    segments = {
        'by_borough': [score(str(k), v) for k, v in data.groupby(data.zone_id.map(boroughs))],
        'by_hour_band': [score(f'{k * 6:02d}:00-{k * 6 + 5:02d}:59', v) for k, v in data.groupby(data.hour // 6)],
        'airport_zones': [score(AIRPORTS[k], v) for k, v in data[data.zone_id.isin(AIRPORTS)].groupby('zone_id')],
    }
    report = {'overall': score('all', data), 'folds': folds, **segments}
    report['segments_losing_to_baseline'] = [f"{group}: {row['segment']}" for group, rows in segments.items()
                                             for row in rows if row['loses_to_baseline']]
    observed = {str(p): {'observed_coverage': round(hit / n, 4), 'n_shifts': n} for p, (hit, n) in coverage.items()}
    ranking = {'top_k': TOP_K, 'overall': rank_summary(ranked), 'folds': rank_folds, 'by_shift': ranked}
    return report, observed, ranking, window_check(hourly)


def run(trips_dir, arrivals_dir, lookup, output):
    with lookup.open() as handle:
        zones = sorted(({'zone_id': int(r['LocationID']), 'zone_name': r['Zone'], 'borough': r['Borough']}
                        for r in csv.DictReader(handle)), key=lambda r: r['zone_id'])
    boroughs = {z['zone_id']: z['borough'] for z in zones}
    trips, arrivals = load_trips(trips_dir), load_arrivals(arrivals_dir)
    stamp, x, y = build_features(trips, arrivals)
    report, coverage, ranking, windows = backtest(stamp, x, y, boroughs)
    future = stamp >= ISSUE
    point = predict(fit(stamp, x, y, ISSUE), x, future).reshape(HORIZON, ZONES)
    quantiles = residual_quantiles(fit(stamp, x, y, ISSUE - CALIBRATION), stamp, x, y, ISSUE)
    scheduled = x.scheduled_arrivals.values[future].reshape(HORIZON, ZONES)
    if not all(scheduled[:, zone - 1].sum() for zone in AIRPORTS):
        raise ValueError('no scheduled arrivals for the forecast week')
    digest = hashlib.sha256()
    for path in sorted(trips_dir.glob('*.parquet')) + sorted(arrivals_dir.glob('*.zip')):
        digest.update(path.read_bytes())
    artifact = {
        'model_name': 'lightgbm-on-four-week-median', 'model_version': MODEL_VERSION,
        'data_version': digest.hexdigest()[:16], 'data_as_of': '2025-12-31T23:00:00',
        'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'timestamps': [t.isoformat() for t in pd.date_range(ISSUE, periods=HORIZON, freq='h')],
        'zones': zones,
        'forecast': {str(z): [round(float(v), 2) for v in point[:, z - 1]] for z in range(1, ZONES + 1)},
        'arrivals': {str(z): [int(v) for v in scheduled[:, z - 1]] for z in AIRPORTS},
        'shift_residual_quantiles': {str(z): [round(float(v), 2) for v in quantiles[:, z - 1]]
                                     for z in range(1, ZONES + 1)},
        'backtest': report, 'coverage': coverage, 'ranking': ranking, 'window_check': windows,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(artifact, separators=(',', ':')) + '\n')
    print(json.dumps(report['overall']), json.dumps(folds_of(report)), report['segments_losing_to_baseline'])
    print(ranking['overall'], ranking['folds'])
    print(windows['error'])
    print({k: v['observed_coverage'] for k, v in coverage.items()}, output.stat().st_size)


def folds_of(report):
    return [(f['model_mae'], f['baseline_mae']) for f in report['folds']]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trips', type=Path, required=True)
    parser.add_argument('--arrivals', type=Path, required=True)
    parser.add_argument('--lookup', type=Path, default=Path('data/raw/taxi_zone_lookup.csv'))
    parser.add_argument('--output', type=Path, default=Path('service/forecast.json'))
    args = parser.parse_args()
    run(args.trips, args.arrivals, args.lookup, args.output)
