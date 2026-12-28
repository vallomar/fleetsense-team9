"""model_errors and run_metrics: scoring rows and what goes to MLflow."""
import pandas as pd
import pytest

pytest.importorskip('duckdb')
from phase2.backtest import MODELS, model_errors, run_metrics  # noqa: E402


def scored(actual):
    hours = pd.date_range('2025-03-03', periods=len(actual), freq='h')
    frame = pd.DataFrame({'hour': hours, 'borough': 'Queens', 'actual': actual})
    for model in MODELS:
        frame[model] = 1.0
    return frame


def test_wape_is_none_without_demand_and_left_out_of_mlflow():
    rows = model_errors(scored([0.0, 0.0, 0.0]))
    overall = [r for r in rows if r['group'] == 'overall']
    assert [r['model'] for r in overall] == list(MODELS)
    assert all(r['wape'] is None for r in overall)
    assert run_metrics(overall[0]) == {'mae': 1.0, 'scored_rows': 3}


def test_run_metrics_keeps_every_value_when_there_is_demand():
    row = next(r for r in model_errors(scored([2.0, 4.0])) if r['group'] == 'overall')
    assert run_metrics(row) == {'mae': 2.0, 'wape': pytest.approx(4 / 6), 'scored_rows': 2}
