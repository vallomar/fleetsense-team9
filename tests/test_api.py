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
