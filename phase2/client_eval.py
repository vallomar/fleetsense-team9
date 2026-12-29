"""Score the released model on airport wave hours and log every fold to MLflow.

python -m phase2.client_eval --trips data/clean --arrivals data/arrivals --output runs/client-eval

A wave hour is an hour in which an airport zone's pickups reach the 90th percentile of that zone's
previous 49 days. The threshold is fixed at the forecast origin, so it uses no later data. A forecast
calls a wave when it reaches the same threshold.
"""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from phase2.release import (AIRPORTS, FOLDS, HORIZON, MODEL_VERSION, SEED, build_features, fit,
                            load_arrivals, load_trips, predict)

LOOKBACK = pd.Timedelta(days=49)


def wave_scores(actual, forecast, threshold):
    """MAE, WAPE and wave recall/precision. A ratio with a zero denominator is None."""
    wave, called = actual >= threshold, forecast >= threshold
    hits = int((wave & called).sum())
    error = np.abs(actual - forecast)
    return {'hours': int(actual.size), 'mae': round(float(error.mean()), 4),
            'wape': round(float(error.sum() / actual.sum()), 4) if actual.sum() else None,
            'wave_hours': int(wave.sum()), 'called': int(called.sum()), 'hits': hits,
            'recall': round(hits / int(wave.sum()), 4) if wave.any() else None,
            'precision': round(hits / int(called.sum()), 4) if called.any() else None}


def evaluate(stamp, x, y):
    """One scored row per fold, airport and hour, for the model and the seasonal-naive baseline."""
    rows = []
    for text in FOLDS:
        origin = pd.Timestamp(text)
        mask = (stamp >= origin) & (stamp < origin + pd.Timedelta(hours=HORIZON))
        point = predict(fit(stamp, x, y, origin), x, mask)
        for zone, code in AIRPORTS.items():
            in_zone = x.zone_id.values == zone
            past = y[in_zone & (stamp >= origin - LOOKBACK) & (stamp < origin)]
            own = x.zone_id.values[mask] == zone
            rows.append(pd.DataFrame({'fold': text, 'airport': code, 'actual': y[mask][own], 'model': point[own],
                                      'seasonal_naive': x.lag_168h.values[mask][own],
                                      'threshold': np.quantile(past, 0.9)}))
    return pd.concat(rows, ignore_index=True)


def summarise(data):
    def both(part):
        return {name: wave_scores(part.actual.values, part[name].values, part.threshold.values)
                for name in ('model', 'seasonal_naive')}

    return {'all': both(data), **{code: both(part) for code, part in data.groupby('airport')},
            'folds': {fold: both(part) for fold, part in data.groupby('fold')}}


def log_runs(report, output):
    import mlflow

    mlflow.set_tracking_uri('sqlite:///' + str((output / 'mlflow.db').resolve()))
    experiment = mlflow.create_experiment('FleetSense airport waves',
                                          artifact_location=(output / 'artifacts').resolve().as_uri())
    for fold, scores in report['folds'].items():
        for name, row in scores.items():
            with mlflow.start_run(experiment_id=experiment, run_name=f'{name}-{fold}'):
                mlflow.log_params({'model': name, 'model_version': MODEL_VERSION, 'origin': fold, 'seed': SEED,
                                   'data_version': report['data_version']})
                mlflow.log_metrics({k: v for k, v in row.items() if v is not None})
                mlflow.log_artifact(str(output / 'scores.json'), 'evaluation')


def run(trips_dir, arrivals_dir, output):
    import hashlib

    output.mkdir(parents=True, exist_ok=False)
    stamp, x, y = build_features(load_trips(trips_dir), load_arrivals(arrivals_dir))
    report = summarise(evaluate(stamp, x, y))
    digest = hashlib.sha256()
    for path in sorted(trips_dir.glob('*.parquet')) + sorted(arrivals_dir.glob('*.zip')):
        digest.update(path.read_bytes())
    report['data_version'] = digest.hexdigest()[:16]
    (output / 'scores.json').write_text(json.dumps(report, indent=2) + '\n')
    log_runs(report, output)
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trips', type=Path, required=True)
    parser.add_argument('--arrivals', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    run(args.trips, args.arrivals, args.output)
