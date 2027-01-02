"""Contract tests for the forecast API against the committed artifact."""
import pytest

fastapi = pytest.importorskip('fastapi')
from fastapi.testclient import TestClient  # noqa: E402

from service.app import app  # noqa: E402

client = TestClient(app)


def test_service_endpoints():
    assert client.get('/health').json() == {'status': 'ok'}
    assert {'api_version', 'model_name', 'model_version', 'data_version'} <= set(client.get('/version').json())
    assert client.get('/openapi.json').json()['paths']
    assert client.get('/docs').status_code == 200
    assert len(client.get('/zones').json()['zones']) >= 3


@pytest.mark.parametrize('zone', [1, 132, 265])
def test_seven_day_hourly_forecast(zone):
    body = client.get(f'/forecast/{zone}').json()
    assert body['zone_id'] == zone and body['horizon_hours'] == len(body['forecasts']) == 168
    assert all(row['predicted_trips'] >= 0 for row in body['forecasts'])


def test_arrival_flag_only_on_airport_zones():
    airport = client.get('/forecast/138').json()['forecasts']
    assert any(row['airport_arrival_flag'] for row in airport)
    assert 'airport_arrival_flag' not in client.get('/forecast/1').json()['forecasts'][0]


def test_shift_intervals():
    body = client.get('/forecast/132/shifts?level=0.8').json()
    assert body['interval_level'] == 0.8 and len(body['shifts']) == 42
    wide = client.get('/forecast/132/shifts?level=0.95').json()['shifts']
    for narrow, broad in zip(body['shifts'], wide):
        assert 0 <= narrow['lower'] <= narrow['upper']
        assert broad['lower'] <= narrow['lower'] and broad['upper'] >= narrow['upper']


@pytest.mark.parametrize('path,codes', [
    ('/forecast/999999', {404}), ('/forecast/abc', {422}), ('/forecast/-5', {404}),
    ('/forecast/1/shifts?level=1.5', {422}), ('/forecast/999999/shifts', {404}),
])
def test_bad_input_is_refused(path, codes):
    assert client.get(path).status_code in codes


def test_reports():
    report = client.get('/metrics/backtest').json()
    assert report['overall']['model_mae'] < report['overall']['baseline_mae']
    assert len(report['folds']) >= 3
    assert client.get('/metrics/coverage').json()['n_shifts'] > 0
    card = client.get('/model-card').json()
    assert {'intended_use', 'training_data', 'metrics_by_segment', 'known_weaknesses',
            'when_not_to_trust'} <= set(card)
    assert card['client_specific']['question']


def test_top_ten_zones_for_a_shift():
    body = client.get('/shifts/top?start=2026-01-02T16:00:00').json()
    rows = body['zones']
    assert [r['rank'] for r in rows] == list(range(1, 11))
    trips = [r['predicted_trips'] for r in rows]
    assert trips == sorted(trips, reverse=True) and all(r['zone_id'] <= 263 for r in rows)
    one = client.get(f"/forecast/{rows[0]['zone_id']}/shifts").json()['shifts']
    same = next(s for s in one if s['shift_start'] == body['shift_start'])
    assert same['predicted_trips'] == rows[0]['predicted_trips']


@pytest.mark.parametrize('start', ['2026-01-02T17:00:00', '2025-01-01T00:00:00'])
def test_top_ten_rejects_a_time_that_is_not_a_forecast_shift(start):
    assert client.get(f'/shifts/top?start={start}').status_code == 422


def test_ranking_is_checked_against_actuals():
    body = client.get('/metrics/ranking').json()
    assert body['top_k'] == 10 and len(body['by_shift']) == body['overall']['shifts'] == 168
    for row in body['by_shift']:
        assert row['hits'] == len(set(row['predicted_top']) & set(row['actual_top']))


@pytest.mark.parametrize('start', ['2026-01-02T21:00:00Z', '2026-01-02T22:00:00%2B01:00'])
def test_top_ten_takes_a_start_with_an_offset_as_new_york_time(start):
    # 21:00 UTC and 22:00 at +01:00 are both 16:00 in New York (EST, UTC-5) on 2 January.
    with_offset = client.get(f'/shifts/top?start={start}')
    assert with_offset.status_code == 200, with_offset.text
    local = client.get('/shifts/top?start=2026-01-02T16:00:00').json()
    assert with_offset.json()['shift_start'] == '2026-01-02T16:00:00'
    assert with_offset.json()['zones'] == local['zones']


def test_zones_of_one_borough():
    body = client.get('/zones?borough=queens').json()
    assert body['borough'] == 'Queens' and body['zones']
    assert all(z['borough'] == 'Queens' for z in body['zones'])
    assert {132, 138} <= {z['zone_id'] for z in body['zones']}, 'JFK and LaGuardia are in Queens'
    every = client.get('/zones').json()['zones']
    assert len(body['zones']) == sum(z['borough'] == 'Queens' for z in every)


def test_zones_of_an_unknown_borough_is_refused():
    response = client.get('/zones?borough=Hoboken')
    assert response.status_code == 422 and 'Manhattan' in response.text


def test_top_ten_within_one_borough():
    city = client.get('/shifts/top?start=2026-01-02T16:00:00').json()['zones']
    body = client.get('/shifts/top?start=2026-01-02T16:00:00&borough=brooklyn').json()
    assert body['borough'] == 'Brooklyn' and len(body['zones']) == 10
    brooklyn = {z['zone_id'] for z in client.get('/zones?borough=Brooklyn').json()['zones']}
    assert all(r['zone_id'] in brooklyn for r in body['zones'])
    trips = [r['predicted_trips'] for r in body['zones']]
    assert trips == sorted(trips, reverse=True)
    # A Brooklyn zone in the city-wide list keeps its trips in the borough list.
    for row in city:
        if row['zone_id'] in brooklyn:
            assert row['predicted_trips'] in trips
    assert client.get('/shifts/top?start=2026-01-02T16:00:00&borough=Hoboken').status_code == 422


def test_top_ten_of_a_borough_with_few_zones_lists_them_all():
    body = client.get('/shifts/top?start=2026-01-02T16:00:00&borough=EWR').json()
    assert [r['zone_id'] for r in body['zones']] == [1]


def test_forecast_for_the_next_hours_only():
    full = client.get('/forecast/132').json()['forecasts']
    body = client.get('/forecast/132?hours=24').json()
    assert body['horizon_hours'] == len(body['forecasts']) == 24
    assert body['forecasts'] == full[:24]


@pytest.mark.parametrize('hours', [0, -1, 169, 'day'])
def test_forecast_hours_out_of_range_is_refused(hours):
    assert client.get(f'/forecast/132?hours={hours}').status_code == 422


def test_clinic_and_overnight_windows():
    body = client.get('/forecast/138/windows').json()
    rows = body['windows']
    assert [r['window'] for r in rows[:3]] == ['overnight', 'clinic_hours', 'overnight']
    assert rows[1]['start'].endswith('T06:00:00') and rows[1]['end'].endswith('T22:00:00')
    assert rows[2]['start'].endswith('T22:00:00') and rows[2]['hours'] == 8
    assert sum(r['hours'] for r in rows) == 168
    assert [r['hours'] for r in rows if not r['complete']] == [6, 2]
    hourly = client.get('/forecast/138').json()
    clinic = sum(h['predicted_trips'] for h in hourly['forecasts'] if 6 <= int(h['timestamp'][11:13]) < 22)
    assert body['window_totals']['clinic_hours'] == pytest.approx(clinic, abs=0.05)
    assert hourly['window_totals'] == body['window_totals']


def test_window_totals_are_checked_against_actual_trips():
    body = client.get('/metrics/windows/132').json()
    assert body['week_start'] == '2025-12-01' and sum(r['hours'] for r in body['windows']) == 168
    assert all(r['actual_trips'] >= 0 and r['predicted_trips'] >= 0 for r in body['windows'])
    assert set(client.get('/metrics/windows').json()) == {'clinic_hours', 'overnight'}
    assert client.get('/metrics/windows/999').status_code == 404


def test_window_totals_follow_the_hours_asked_for():
    body = client.get('/forecast/138?hours=24').json()
    assert sum(r['hours'] for r in body['windows']) == 24
    clinic = sum(h['predicted_trips'] for h in body['forecasts'] if 6 <= int(h['timestamp'][11:13]) < 22)
    overnight = sum(h['predicted_trips'] for h in body['forecasts']) - clinic
    assert body['window_totals']['clinic_hours'] == pytest.approx(clinic, abs=0.05)
    assert body['window_totals']['overnight'] == pytest.approx(overnight, abs=0.05)
    full = client.get('/forecast/138').json()['window_totals']
    assert body['window_totals']['clinic_hours'] < full['clinic_hours']


def test_zones_found_by_part_of_their_name():
    body = client.get('/zones?q=airport').json()
    assert body['query'] == 'airport'
    assert {z['zone_id'] for z in body['zones']} >= {132, 138}
    assert all('airport' in z['zone_name'].lower() for z in body['zones'])
    queens = client.get('/zones?q=AIRPORT&borough=queens').json()
    assert queens['borough'] == 'Queens' and all(z['borough'] == 'Queens' for z in queens['zones'])
    assert client.get('/zones?q=nowhere-at-all').json()['zones'] == []
    assert client.get('/zones?q=').status_code == 422


def test_top_zones_take_a_limit():
    ten = client.get('/shifts/top?start=2026-01-02T16:00:00').json()['zones']
    three = client.get('/shifts/top?start=2026-01-02T16:00:00&limit=3').json()['zones']
    assert len(ten) == 10 and three == ten[:3]
    many = client.get('/shifts/top?start=2026-01-02T16:00:00&limit=25').json()['zones']
    assert [r['rank'] for r in many] == list(range(1, 26)) and many[:10] == ten


@pytest.mark.parametrize('limit', [0, 51, 'all'])
def test_top_zones_limit_out_of_range_is_refused(limit):
    assert client.get(f'/shifts/top?start=2026-01-02T16:00:00&limit={limit}').status_code == 422


def test_forecast_as_csv():
    import csv
    import io
    r = client.get('/forecast/132/csv?hours=24')
    assert r.status_code == 200 and r.headers['content-type'].startswith('text/csv')
    assert 'forecast_zone_132.csv' in r.headers['content-disposition']
    rows = list(csv.DictReader(io.StringIO(r.text)))
    hourly = client.get('/forecast/132?hours=24').json()['forecasts']
    assert len(rows) == 24 and list(rows[0]) == ['timestamp', 'predicted_trips', 'scheduled_arrivals']
    assert rows[0]['timestamp'] == hourly[0]['timestamp']
    assert float(rows[0]['predicted_trips']) == pytest.approx(hourly[0]['predicted_trips'])
    plain = list(csv.DictReader(io.StringIO(client.get('/forecast/1/csv').text)))
    assert len(plain) == 168 and list(plain[0]) == ['timestamp', 'predicted_trips']
    assert client.get('/forecast/999999/csv').status_code == 404


def test_one_zone_by_id():
    jfk = client.get('/zones/132').json()
    assert jfk['zone_id'] == 132 and jfk['borough'] == 'Queens' and 'JFK' in jfk['zone_name']
    assert jfk['has_forecast'] and jfk['airport_arrivals']
    listed = next(z for z in client.get('/zones').json()['zones'] if z['zone_id'] == 3)
    one = client.get('/zones/3').json()
    assert {k: one[k] for k in listed} == listed and one['airport_arrivals'] is False
    assert client.get('/zones/999').status_code == 404
    assert client.get('/zones/abc').status_code == 422


def test_daily_totals_and_busiest_hour():
    body = client.get('/forecast/132/daily').json()
    rows = body['days']
    assert body['zone_id'] == 132 and len(rows) == 7
    assert [r['date'] for r in rows] == sorted({r['date'] for r in rows})
    hourly = client.get('/forecast/132').json()['forecasts']
    for row in rows:
        same_day = [h for h in hourly if h['timestamp'].startswith(row['date'])]
        assert row['hours'] == len(same_day) == 24
        assert row['predicted_trips'] == pytest.approx(sum(h['predicted_trips'] for h in same_day), abs=0.05)
        assert row['busiest_hour'].startswith(row['date'])
        assert row['busiest_hour_trips'] == max(h['predicted_trips'] for h in same_day)
    assert client.get('/forecast/999999/daily').status_code == 404


def test_shifts_for_the_next_hours_only():
    full = client.get('/forecast/132/shifts').json()['shifts']
    body = client.get('/forecast/132/shifts?hours=24').json()
    assert body['shifts'] == full[:6]
    for hours in (0, 6, 170, 'day'):
        assert client.get(f'/forecast/132/shifts?hours={hours}').status_code == 422, hours
