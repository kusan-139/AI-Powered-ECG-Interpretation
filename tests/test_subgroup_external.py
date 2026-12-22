import json
import gzip
from types import SimpleNamespace

import numpy as np
import pytest

from src.training.external_evaluation import COHORT_FIELDS, evaluate, read_manifest
from src.training.site_holdout import split_indices
from src.training.subgroup_evaluation import slice_values, summarize_slice
from src.utils.provenance import canonical_json, digest_file


def test_slices_keep_recorded_codes_and_masked_age():
    result = slice_values({"metadata": {"age": "300.0", "sex": "1", "device": "CS-12   E", "burst_noise": "V1"}}, True)
    assert result["age"] == "masked_90_plus"
    assert result["recorded_sex"] == "source_code_1"
    assert result["device"] == "CS-12   E"
    assert result["quality"] == result["burst_noise"] == "flag_recorded"
    assert result["baseline_drift"] == "no_flag_recorded"


def test_slice_ratios_resample_patients_and_keep_exclusion_denominator():
    scope = [{"example_id": str(i), "subject_id": patient, "target": target}
             for i, (patient, target) in enumerate([("a", 0), ("a", 0), ("a", 0), ("b", 1)])]
    predictions = {
        str(i): {"patient_id": "a", "target": 0, "eligibility_mask": [True, True],
                 "logits": {"N": 0, "V": 0}, "scores": {"N": 0.5, "V": 0.5}, "decision": ["N"]}
        for i in range(3)
    }
    result = summarize_slice(scope, predictions, ["N", "V"], 1, False)
    assert result["eligible_patients"] == 1 and result["labeled_patients"] == 2
    assert result["classwise"]["V"]["prevalence_labeled"]["value"] == 0.25
    assert result["classwise"]["V"]["prevalence_labeled"]["percentile_95"] == [0.0, 1.0]
    assert result["classwise"]["V"]["sensitivity"]["value"] is None
    assert result["estimates"]["coverage_of_labeled"]["value"] == 0.75
    assert result["estimates"]["coverage_of_eligible"]["undefined_replicates"] > 0


def test_site_selection_excludes_all_records_of_held_site_patient():
    def row(patient, site, part):
        return {"patient_id": patient, "metadata": {"site": site}, "partition": part}
    train = [row("x", "A", "train"), row("x", "B", "train"), row("y", "B", "train")]
    validation = [row("z", "A", "validation"), row("w", "C", "validation")]
    ineligible = row("also-A", "A", "train")
    prepared = SimpleNamespace(rows={"train": train, "validation": validation},
                               by_id=dict(enumerate(train + validation + [ineligible])))
    site, indices = split_indices(prepared)
    assert site == "A"
    assert indices == {"train": [2], "validation": [1], "shift_train": [0], "shift_validation": [0]}


def test_external_contract_rejects_lead_alias_and_internal_source(tmp_path):
    waveform = tmp_path / "waveform.npy"
    np.save(waveform, np.zeros((200, 2)), allow_pickle=False)
    cohort = dict.fromkeys(COHORT_FIELDS, "documented")
    cohort.update(partition="untouched_evaluation", annotation_scope="reference_centered_beat_classification")
    contract = {"channels": ["MLII", "V1"], "sample_rate_hz": 360, "input_mode": "presegmented_beat"}
    row = {"example_id": "b", "patient_id": "p", "source_id": "s", "source_sha256": "a"*64,
           "path": waveform.name, "sha256": digest_file(waveform), "target": "N",
           "eligibility_mask": [True, True], "sample_rate_hz": 360, "channels": ["MLII", "V1"],
           "units": ["mV", "mV"], "input_mode": "presegmented_beat", "source_center": 100}
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text(json.dumps(row))
    assert read_manifest(manifest, tmp_path.resolve(), cohort, ["N", "V"], contract, False, set()) == [row]
    with pytest.raises(ValueError, match="matches an internal release"):
        read_manifest(manifest, tmp_path.resolve(), cohort, ["N", "V"], contract, False, {"a"*64})
    manifest.write_text(json.dumps({**row, "channels": ["II", "V1"]}))
    with pytest.raises(ValueError, match="named leads"):
        read_manifest(manifest, tmp_path.resolve(), cohort, ["N", "V"], contract, False, set())


def test_external_evaluation_exports_quality_exclusions_and_frozen_metrics(tmp_path, monkeypatch):
    benchmark = tmp_path / "benchmark"
    test = benchmark / "test" / "seed-42"
    test.mkdir(parents=True)
    known = test / "predictions.jsonl.gz"
    with gzip.open(known, "wb") as stream:
        stream.write(canonical_json({"input_sha256": "internal_example"}) + b"\n")
    protocol = {"benchmark_lock_sha256": "lock", "checkpoint_sha256": "checkpoint"}
    (test / "report.json").write_bytes(canonical_json({
        "frozen_lock_sha256": "lock", "checkpoint_sha256": "checkpoint", "predictions_sha256": digest_file(known),
    }))
    output = tmp_path / "out"
    output.mkdir()
    (output / "protocol.json").write_bytes(canonical_json(protocol))
    labels = ["N", "V"]
    checkpoint = SimpleNamespace(metadata={
        "labels": labels, "semantics": {"task": "multiclass"}, "calibration": {"parameters": {"temperature": 1}},
    })
    from src.inference.research import WaveformInputError

    def predict(x, *, example_id, **kwargs):
        if x[0] == 0:
            raise WaveformInputError("flat_or_low_variation_lead")
        return {"lineage": {"input_sha256": f"external_{example_id}"}, "scores": {"N": 0.5, "V": 0.5},
                "logits": {"N": 0.0, "V": 0.0}, "decision": ["N"], "status": "prediction"}

    monkeypatch.setattr("src.training.external_evaluation.ResearchPredictor",
                        lambda _: SimpleNamespace(predict_waveform=predict))
    rows = []
    for i in range(3):
        path = tmp_path / f"{i}.npy"
        np.save(path, [i], allow_pickle=False)
        rows.append({"example_id": str(i), "patient_id": str(i), "source_sha256": str(i), "source_center": 100,
                     "path": path.name, "sha256": digest_file(path), "target": labels[i % 2],
                     "eligibility_mask": [True, True], "sample_rate_hz": 360, "input_mode": "presegmented_beat",
                     "channels": ["MLII", "V1"], "units": ["mV", "mV"]})
    evaluate(checkpoint, protocol, rows, tmp_path.resolve(), benchmark, output)
    report = json.loads((output / "evaluation" / "report.json").read_bytes())
    assert report["coverage_of_manifest"] == pytest.approx(2 / 3)
    assert report["quality_exclusions"] == {"flat_or_low_variation_lead": 1}
    assert report["metrics"]["classification"]["confusion_matrix"]["counts"] == [[1, 0], [1, 0]]
