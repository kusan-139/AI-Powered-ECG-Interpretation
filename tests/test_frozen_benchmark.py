import numpy as np
import pytest
from sklearn.metrics import average_precision_score

from src.training.benchmark_metrics import (
    bootstrap_intervals, discrimination, fit_temperature, observation_log_loss, probabilities, reliability,
)
from src.training.benchmark_protocol import development_roles
from src.training.evaluate_benchmark import population_coverage


def test_development_roles_allocate_whole_patients_independently_of_targets():
    rows = [{"patient_id": str(i % 9), "target": i % 3} for i in range(36)]
    roles, patients = development_roles(rows, "patient_id")
    assert len(patients) == 9 and all(len(index) == 12 for index in roles.values())
    for role, indices in roles.items():
        assert all(patients[rows[i]["patient_id"]] == role for i in indices)
    flip = [{**row, "target": 99} for row in rows]
    assert development_roles(flip, "patient_id") == (roles, patients)


@pytest.mark.parametrize("multilabel", [True, False])
def test_temperature_preserves_task_semantics_and_improves_fitting_objective(multilabel):
    logits = np.array([[8, -7], [-8, 7], [8, -7], [7, 9]], dtype=float)
    y = np.array([[1, 0], [1, 0], [1, 0], [0, 1]])
    mask = np.ones_like(y, dtype=bool)
    temperature, result = fit_temperature(logits, y, mask, multilabel)
    assert temperature > 1
    assert result["after_log_loss"] < result["before_log_loss"]
    scores = probabilities(logits, temperature, multilabel)
    if multilabel:
        assert (scores[-1] > 0.5).all() and scores[-1].sum() > 1
    else:
        np.testing.assert_allclose(scores.sum(axis=1), 1)
        np.testing.assert_array_equal(scores.argmax(axis=1), logits.argmax(axis=1))
    loss, denom = observation_log_loss(logits / temperature, y, mask, multilabel)
    assert loss.sum() / denom.sum() == pytest.approx(result["after_log_loss"])


def test_reliability_boundaries_and_missing_discrimination_support():
    curve = reliability(np.array([0, 0.5, 1]), np.array([0, 0, 1]), 2)
    assert [entry["count"] for entry in curve["bins"]] == [1, 2]
    assert curve["ece"] == pytest.approx(1 / 6)
    y = np.array([[1, 0], [1, 0]])
    report = discrimination(["A", "B"], y, y.astype(float), y.astype(bool), np.array(["x", "y"]), False)
    assert report["confusion_matrix"]["counts"] == [[2, 0], [0, 0]]
    assert report["per_label"]["B"]["average_precision"] is None
    assert report["per_label"]["B"]["roc_auc"] is None
    assert report["per_label"]["A"]["false_positive_rate"] is None


def test_patient_bootstrap_matches_explicit_repeated_patient_rows_with_ties():
    y = np.array([[1], [0], [0], [0]])
    p = np.array([[0.6], [0.6], [0.3], [0.9]])
    patients = np.array(["a", "a", "b", "c"])
    los = np.array([1.2, 0.5, 0.7, 0.6])
    args = (["A"], y, p, los, np.ones(4), patients, np.ones(4, dtype=bool), np.ones(4, dtype=bool))
    result = bootstrap_intervals(*args, replicates=75, seed=4, decisions=(p >= 0.5))["intervals"]
    ap = []
    rng = np.random.default_rng(4)
    for _ in range(75):
        idx = np.concatenate([np.flatnonzero(patients == ["a", "b", "c"][j]) for j in rng.integers(3, size=3)])
        if y[idx].any():
            ap.append(average_precision_score(y[idx, 0], p[idx, 0]))
    assert result["macro_average_precision"]["defined_replicates"] == len(ap) < 75
    assert result["recall:A"]["defined_replicates"] == len(ap)
    assert result["recall:A"]["percentile_95"] == [1.0, 1.0]
    np.testing.assert_allclose(result["ap:A"]["percentile_95"], np.percentile(ap, [2.5, 97.5]))


def test_coverage_counts_quality_exclusion_before_prediction():
    scope = [
        {"example_id": "a", "subject_id": "x", "included": True, "exclusion_reason": None,
         "acquisition": {"analog_header_demographics": "75 F 123"}},
        {"example_id": "b", "subject_id": "y", "included": False, "exclusion_reason": "flatline",
         "acquisition": {"analog_header_demographics": "70 F 124"}},
    ]
    report = population_coverage(scope, {"a"}, False)
    assert report["coverage_of_labeled"] == 0.5
    assert report["exclusions_by_reason"] == {"flatline": 1}
    older = report["subgroups"]["age"]["70_plus"]
    assert older["patients"] == 2 and older["coverage_given_eligible"] == 1


def test_lock_rejects_changed_fitting_input_before_test_access(tmp_path, monkeypatch):
    from src.training import evaluate_benchmark as evaluator
    from src.utils.provenance import canonical_json, digest_file

    monkeypatch.setattr(evaluator, "read_protocol", lambda *_: ({}, "protocol"))
    monkeypatch.setattr(evaluator, "code_digest", lambda: "code")
    monkeypatch.setattr(evaluator, "environment", lambda: {})
    frozen = tmp_path / "fitted"
    evidence = {}
    for seed in evaluator.SEEDS:
        directory = frozen / f"seed-{seed}"
        directory.mkdir(parents=True)
        path = directory / "calibration.jsonl.gz"
        path.write_bytes(b"before")
        evidence[str(seed)] = {path.name: digest_file(path)}
        path.write_bytes(b"after")
    (frozen / "lock.json").write_bytes(canonical_json({
        "protocol_sha256": "protocol", "evaluation_code_sha256": "code", "evaluation_dependencies": {},
        "artifacts": evidence,
    }))
    with pytest.raises(ValueError, match="artifacts have changed"):
        evaluator.evaluate(object(), tmp_path)
    assert not (tmp_path / "test").exists()
