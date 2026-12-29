"""wave_scores: what counts as a wave, a call and a hit."""
import numpy as np

from phase2.client_eval import wave_scores


def test_recall_and_precision_count_waves_at_or_above_the_threshold():
    row = wave_scores(np.array([10., 100., 100., 10.]), np.array([100., 100., 10., 10.]), np.full(4, 100.))
    assert (row['wave_hours'], row['called'], row['hits']) == (2, 2, 1)
    assert row['recall'] == 0.5 and row['precision'] == 0.5


def test_ratios_without_a_denominator_are_none():
    row = wave_scores(np.zeros(3), np.zeros(3), np.ones(3))
    assert row['wape'] is None and row['recall'] is None and row['precision'] is None
