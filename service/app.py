"""FleetSense forecast API. Serves the committed artifact built by phase2.release."""
import csv
import io
import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np
from fastapi import FastAPI, HTTPException, Query, Response

API_VERSION = '2.4.0'
ARTIFACT = Path(__file__).parent / 'forecast.json'
NEW_YORK = 'America/New_York'
CLINIC_START, CLINIC_END = 6, 22  # clinic hours are 06:00 to 22:00; the rest is overnight

MODEL_CARD = {
    'intended_use': 'Seven-day planning of accepted yellow-taxi pickups per NYC taxi zone, hourly and '
                    'in four-hour shifts. A planning aid, not a dispatch guarantee.',
    'training_data': '2025 NYC TLC yellow-taxi trips that pass the project quality checks, plus scheduled '
                     'arrival times at JFK and LGA from the BTS Reporting Carrier On-Time Performance files.',
    'model': 'LightGBM correction (absolute-error loss) on the median of the same hour in the last four weeks.',
    'known_weaknesses': [
        'Scheduled arrivals add almost nothing to accuracy in backtests; the four-week median alone does '
        'about as well.',
        'The arrival table covers US reporting carriers only, so international flights are missing.',
        'The arrival table is the published schedule as recorded afterwards; late schedule changes are '
        'not reconstructed.',
        'Holidays, storms and events move demand outside the interval more often than the level suggests.',
        'Rows rejected by quality checks are not counted, so this is not total demand.',
    ],
    'when_not_to_trust': [
        'Holiday weeks and severe weather.',
        'Any date far from the data, which ends on 31 December 2025.',
        'Hours around daylight-saving clock changes.',
    ],
    'client_specific': {
        'question': 'Can a wave of airport pickups be seen ahead from scheduled flight arrivals?',
        'answer': 'Only partly. Airport zones are forecast better than seasonal-naive, but the arrival '
                  'feature itself does not measurably improve them.',
    },
}


def day_windows(stamps):
    """Split hourly timestamps into clinic-hours (06:00 to 22:00) and overnight (22:00 to 06:00)
    windows. An overnight window belongs to the evening it starts on. Returns, in time order, each
    window with the positions of its hours in `stamps`."""
    windows = {}
    for i, stamp in enumerate(stamps):
        time = datetime.fromisoformat(stamp)
        clinic = CLINIC_START <= time.hour < CLINIC_END
        day = time.date() if time.hour >= CLINIC_START else time.date() - timedelta(days=1)
        start = datetime(day.year, day.month, day.day, CLINIC_START if clinic else CLINIC_END)
        length = CLINIC_END - CLINIC_START if clinic else 24 - (CLINIC_END - CLINIC_START)
        row = windows.setdefault(start, {'window': 'clinic_hours' if clinic else 'overnight',
                                         'date': day.isoformat(), 'start': start.isoformat(),
                                         'end': (start + timedelta(hours=length)).isoformat(),
                                         'full_length': length, 'index': []})
        row['index'].append(i)
    return [{'window': w['window'], 'date': w['date'], 'start': w['start'], 'end': w['end'],
             'hours': len(w['index']), 'complete': len(w['index']) == w['full_length'],
             'index': w['index']} for w in windows.values()]


def create_app(artifact_path=ARTIFACT):
    data = json.loads(Path(artifact_path).read_text())
    names = {z['zone_id']: z['zone_name'] for z in data['zones']}
    times = data['timestamps']
    app = FastAPI(title='FleetSense forecast API', version=API_VERSION,
                  description='Hourly and four-hour shift demand forecasts per NYC taxi zone. '
                              'Times are New York civil time.')

    def interval(zone_id, point, level):
        quantiles = data['shift_residual_quantiles'][str(zone_id)]
        low = quantiles[round((1 - level) / 2 * 200)]
        high = quantiles[round((1 + level) / 2 * 200)]
        lower = max(0, int(np.floor(point + low)))
        return lower, max(lower, int(np.ceil(point + high)))

    def header(zone_id):
        if zone_id not in names or str(zone_id) not in data['forecast']:
            raise HTTPException(404, 'unknown zone id')
        return {'zone_id': zone_id, 'zone_name': names[zone_id], 'generated_at': data['generated_at'],
                'data_as_of': data['data_as_of'], 'model_version': data['model_version']}

    def window_totals(zone_id, hours=None):
        """The zone's clinic-hours and overnight forecast, window by window and summed, over the
        whole horizon or only its first `hours` hours."""
        values = data['forecast'][str(zone_id)]
        rows, totals = [], {'clinic_hours': 0.0, 'overnight': 0.0}
        for window in day_windows(times[:hours]):
            trips = sum(values[i] for i in window.pop('index'))
            totals[window['window']] += trips
            rows.append(window | {'predicted_trips': round(trips, 2)})
        return {'window_totals': {k: round(v, 2) for k, v in totals.items()}, 'windows': rows}

    @app.get('/health')
    def health():
        return {'status': 'ok'}

    @app.get('/version')
    def version():
        return {'api_version': API_VERSION, 'model_name': data['model_name'],
                'model_version': data['model_version'], 'data_version': data['data_version']}

    boroughs = sorted({z['borough'] for z in data['zones']})

    def borough_name(borough):
        """The borough as the artifact spells it, whatever the case; 422 if there is no such borough."""
        match = next((b for b in boroughs if b.lower() == borough.strip().lower()), None)
        if match is None:
            raise HTTPException(422, f'unknown borough; choose one of {boroughs}')
        return match

    @app.get('/zones')
    def zones(borough: str | None = None, q: str | None = Query(None, min_length=1)):
        """Every taxi zone, or only those of one borough (`?borough=Queens`, any case), or those
        whose name contains `q` (`?q=airport`, any case), to find a zone id without the full list."""
        rows, out = data['zones'], {}
        if borough is not None:
            out['borough'] = borough_name(borough)
            rows = [z for z in rows if z['borough'] == out['borough']]
        if q is not None:
            out['query'] = q.strip()
            rows = [z for z in rows if out['query'].casefold() in z['zone_name'].casefold()]
        return out | {'zones': rows}

    @app.get('/zones/{zone_id}')
    def zone(zone_id: int):
        """One taxi zone by id: its name and borough, and whether it is an airport zone with
        scheduled arrivals in the forecast."""
        row = next((z for z in data['zones'] if z['zone_id'] == zone_id), None)
        if row is None:
            raise HTTPException(404, 'unknown zone id')
        return row | {'has_forecast': str(zone_id) in data['forecast'],
                      'airport_arrivals': bool(data['arrivals'].get(str(zone_id)))}

    @app.get('/forecast/{zone_id}')
    def forecast(zone_id: int, hours: int | None = Query(None, ge=1, le=len(times))):
        """Hourly forecast for the whole horizon, or only its first `hours` hours (`?hours=24`)."""
        out = header(zone_id)
        arrivals = data['arrivals'].get(str(zone_id))
        rows = []
        for i, (stamp, value) in enumerate(zip(times, data['forecast'][str(zone_id)])):
            row = {'timestamp': stamp, 'predicted_trips': value}
            if arrivals:
                row['scheduled_arrivals'] = arrivals[i]
                row['airport_arrival_flag'] = arrivals[i] > 0
            rows.append(row)
        rows = rows[:hours]
        # The window totals cover the same hours as the rows, so ?hours=24 sums one day, not seven.
        return out | {'horizon_hours': len(rows), 'forecasts': rows} | window_totals(zone_id, hours)

    @app.get('/forecast/{zone_id}/csv', response_class=Response,
             responses={200: {'content': {'text/csv': {}}}})
    def forecast_csv(zone_id: int, hours: int | None = Query(None, ge=1, le=len(times))):
        """The hourly forecast as a CSV file to open in a spreadsheet, for the whole horizon or
        its first `hours` hours. Airport zones also get the scheduled arrivals column."""
        rows = forecast(zone_id, hours)['forecasts']
        columns = ['timestamp', 'predicted_trips'] + (['scheduled_arrivals'] if 'scheduled_arrivals' in rows[0] else [])
        text = io.StringIO()
        writer = csv.DictWriter(text, fieldnames=columns, extrasaction='ignore', lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
        return Response(text.getvalue(), media_type='text/csv', headers={
            'Content-Disposition': f'attachment; filename="forecast_zone_{zone_id}.csv"'})

    @app.get('/forecast/{zone_id}/daily')
    def daily(zone_id: int):
        """One row per calendar day (New York time): the day's forecast total and its busiest hour,
        to plan a week at a glance without adding up 168 hours."""
        out = header(zone_id)
        days = {}
        for stamp, value in zip(times, data['forecast'][str(zone_id)]):
            days.setdefault(stamp[:10], []).append((stamp, value))
        rows = []
        for day, hours in days.items():
            # max keeps the first of equal values, so the earliest hour wins a tie.
            peak = max(hours, key=lambda h: h[1])
            rows.append({'date': day, 'hours': len(hours), 'predicted_trips': round(sum(v for _, v in hours), 2),
                         'busiest_hour': peak[0], 'busiest_hour_trips': peak[1]})
        return out | {'days': rows}

    @app.get('/forecast/{zone_id}/windows')
    def windows(zone_id: int):
        """Clinic-hours (06:00 to 22:00) and overnight totals for one zone over the seven days.
        The first and last overnight windows are cut off by the forecast horizon (`complete` is false)."""
        return header(zone_id) | window_totals(zone_id)

    @app.get('/metrics/windows/{zone_id}')
    def window_check(zone_id: int):
        """One backtest week for a zone: forecast and actual trips in each clinic-hours and overnight window."""
        out = header(zone_id)
        check = data['window_check']
        rows = [window | {'predicted_trips': p, 'actual_trips': a}
                for window, p, a in zip(check['windows'], check['predicted'][str(zone_id)],
                                        check['actual'][str(zone_id)])]
        return {'zone_id': zone_id, 'zone_name': out['zone_name'], 'week_start': check['week_start'],
                'windows': rows}

    @app.get('/metrics/windows')
    def window_error():
        """Mean absolute error per window over all backtest weeks, against seasonal-naive."""
        return data['window_check']['error']

    @app.get('/forecast/{zone_id}/shifts')
    def shifts(zone_id: int, level: float = Query(0.8, gt=0, lt=1),
               hours: int | None = Query(None, ge=4, le=len(times))):
        """Four-hour shift totals with an interval, for the whole horizon or only its first `hours`
        hours (`?hours=24` for the next six shifts), as /forecast/{zone_id}?hours= does for hours."""
        out = header(zone_id)
        if hours is not None and hours % 4:
            raise HTTPException(422, 'hours must be a whole number of four-hour shifts (4, 8, 12, ...)')
        values = data['forecast'][str(zone_id)][:hours]
        rows = []
        for i in range(0, len(values), 4):
            point = sum(values[i:i + 4])
            start = datetime.fromisoformat(times[i])
            lower, upper = interval(zone_id, point, level)
            rows.append({'shift_start': start.isoformat(), 'shift_end': (start + timedelta(hours=4)).isoformat(),
                         'predicted_trips': round(point, 2), 'lower': lower, 'upper': upper})
        return out | {'interval_level': level, 'shifts': rows}

    @app.get('/shifts/top')
    def top_ten(start: datetime, level: float = Query(0.8, gt=0, lt=1), borough: str | None = None,
                limit: int = Query(10, ge=1, le=50)):
        """The ten busiest zones forecast for the four-hour shift beginning at `start`,
        across the city or within one borough (`&borough=Brooklyn`); `&limit=` lists from 1 to 50."""
        if start.tzinfo is not None:
            # A time with an offset (2026-01-02T21:00:00Z) is the same instant in New York time,
            # which is how the forecast is indexed.
            try:
                start = start.astimezone(ZoneInfo(NEW_YORK)).replace(tzinfo=None)
            except ZoneInfoNotFoundError:
                raise HTTPException(422, 'give start in New York time without an offset')
        stamp = start.isoformat()
        if stamp not in times or times.index(stamp) % 4:
            raise HTTPException(422, f'start must be a shift start (00, 04, 08, 12, 16 or 20:00) '
                                     f'from {times[0]} to {times[-4]}, New York time')
        i = times.index(stamp)
        borough_of = {z['zone_id']: z['borough'] for z in data['zones']}
        wanted = borough_name(borough) if borough is not None else None
        totals = {z: sum(data['forecast'][str(z)][i:i + 4]) for z in names
                  if z <= 263 and wanted in (None, borough_of[z])}
        rows = []
        for rank, zone_id in enumerate(sorted(totals, key=lambda z: (-totals[z], z))[:limit], start=1):
            lower, upper = interval(zone_id, totals[zone_id], level)
            rows.append({'rank': rank, 'zone_id': zone_id, 'zone_name': names[zone_id],
                         'predicted_trips': round(totals[zone_id], 2), 'lower': lower, 'upper': upper})
        return {'shift_start': stamp, 'shift_end': (start + timedelta(hours=4)).isoformat(),
                **({'borough': wanted} if wanted else {}), 'interval_level': level, 'generated_at': data['generated_at'],
                'data_as_of': data['data_as_of'], 'model_version': data['model_version'], 'zones': rows}

    @app.get('/metrics/ranking')
    def ranking():
        """Backtest check of the forecast top ten against the actual top ten, shift by shift."""
        return data['ranking']

    @app.get('/metrics/coverage')
    def coverage(level: float = Query(0.8, gt=0, lt=1)):
        key = str(round(level * 100))
        if key not in data['coverage'] or abs(level * 100 - int(key)) > 1e-9:
            raise HTTPException(422, f'coverage is measured for levels {sorted(data["coverage"])} percent')
        return {'interval_level': level} | data['coverage'][key]

    @app.get('/metrics/backtest')
    def backtest():
        return data['backtest']

    @app.get('/model-card')
    def model_card():
        return MODEL_CARD | {'model_version': data['model_version'],
                             'metrics_by_segment': {k: data['backtest'][k] for k in
                                                    ('by_borough', 'by_hour_band', 'airport_zones')}}

    return app


app = create_app()
