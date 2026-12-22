from types import SimpleNamespace

import numpy as np
import pytest

from src.inference.research import ResearchPredictor
from src.training.compare_mitbih_imbalance import fit_class_weights
from src.training.fit_ptbxl_thresholds import _validation_arrays, fit_thresholds
from src.training.target_metrics import target_metrics


def test_thresholds_fit_each_label_and_fallback_on_small_patient_support():
    patients = np.array([str(i) for i in range(24)])
    targets = np.zeros((24, 2), dtype=int)
    targets[:12, 0] = 1
    targets[:2, 1] = 1
    scores = np.array([[0.4, 0.3]] * 12 + [[0.2, 0.1]] * 12)
    thresholds, support = fit_thresholds(["A", "B"], targets, scores, patients)
    assert thresholds == {"A": 0.4, "B": 0.5}
    assert support["A"]["used_fallback"] is False
    assert support["B"]["used_fallback"] is True


def test_threshold_fitting_rejects_test_evidence_even_when_targets_match():
    example = {"example_id": "ecg", "strat_fold": 9, "target": [1], "eligibility_mask": [True], "patient_id": "p"}
    prepared = SimpleNamespace(rows={"validation": [example]}, recipe={"labels": ["CD"]},
                               lineage={"name": "ptbxl"}, by_id={"ecg": example})
    prediction = {"lineage": {"example_id": "ecg", "partition": "test", "dataset": prepared.lineage},
                  "scores": {"CD": 0.6}, "target": [1]}
    with pytest.raises(ValueError, match="fold-9 split"):
        _validation_arrays([prediction], prepared)


def test_multilabel_metrics_distinguish_exact_match_and_absent_label():
    report = target_metrics(
        ["A", "B", "C"], [[1, 1, 0], [1, 0, 0]], [[0.8, 0.4, 0.2], [0.7, 0.1, 0.1]],
        [[1, 0, 0], [1, 0, 0]], ["patient", "patient"],
    )
    assert report["exact_match_accuracy"] == 0.5
    assert report["labelwise_accuracy"] == pytest.approx(5 / 6)
    assert report["per_label"]["A"]["positive_patients"] == 1
    assert report["per_label"]["B"]["precision"] is None
    assert report["per_label"]["B"]["recall"] == 0
    assert report["per_label"]["C"]["average_precision"] is None
    assert report["macro"]["average_precision_defined_labels"] == 2


def test_mitbih_weighting_has_no_infinite_weight_for_unseen_class():
    counts, weights = fit_class_weights([0, 0, 0, 0, 1], 3)
    assert counts.tolist() == [4, 1, 0]
    assert weights[2] == 0
    assert weights[1] == pytest.approx(2 * weights[0])
    assert np.average(weights, weights=counts) == pytest.approx(1)


def test_development_checkpoint_cannot_enter_general_scoring():
    checkpoint = SimpleNamespace(metadata={"run_config": {"protocol": "mitbih_imbalance_comparison_v1"}})
    with pytest.raises(ValueError, match="restricted"):
        ResearchPredictor(checkpoint)
