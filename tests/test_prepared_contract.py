import copy
import csv
import json
from pathlib import Path

import numpy as np
import pytest
import torch
import wfdb

from src.data.prepare import PARTITIONS, prepare_dataset, verify_prepared
from src.data.prepared import PreparedDataset
from src.data.signal_contract import PTBXL_LEADS
from src.inference.evidence import write_evaluation_evidence
from src.inference.research import ResearchPredictor
from src.models.checkpoint import checkpoint_metadata, load_checkpoint, model_digest, save_checkpoint
from src.models.ptbxl_model import build_ptbxl_model
from src.utils.provenance import digest_file


@pytest.fixture
def ptbxl_source(tmp_path):
    root = tmp_path / "raw"
    (root / "records100").mkdir(parents=True)
    from src.data.prepare import PTBXL_FIELDS

    header = ["ecg_id", "patient_id", "strat_fold", "filename_lr", "scp_codes", *PTBXL_FIELDS]
    with (root / "ptbxl_database.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=header)
        writer.writeheader()
        for i, fold in enumerate((1, 9, 10, 10), start=1):
            writer.writerow({
                "ecg_id": i, "patient_id": i, "strat_fold": fold, "filename_lr": f"records100/{i}",
                "scp_codes": "{'A': 0, 'B': 100, 'C': 80, 'D': 75, 'E': 10}" if i < 4 else "{'X': 100}",
                "validated_by_human": "True",
            })
            rng = np.random.default_rng(i)
            wfdb.wrsamp(
                str(i), fs=100, units=["mV"] * 12, sig_name=list(PTBXL_LEADS),
                p_signal=rng.normal(size=(1000, 12)), fmt=["16"] * 12, write_dir=str(root / "records100"),
            )
    with (root / "scp_statements.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["", "diagnostic", "diagnostic_class"])
        writer.writerows((code, 1, label) for code, label in zip("ABCDE", ("CD", "HYP", "MI", "NORM", "STTC")))
    return root


def test_official_folds_source_mutation_and_content_verified_cache(ptbxl_source, tmp_path):
    cache = tmp_path / "cache"
    initial = prepare_dataset("ptbxl", ptbxl_source, cache)
    assert prepare_dataset("ptbxl", ptbxl_source, cache) == initial
    prepared = PreparedDataset(initial, raw_dir=ptbxl_source)
    for name, ecg in zip(PARTITIONS, ("1", "2", "3")):
        x, target, identifier = prepared.partition(name)[0]
        assert x.shape == (12, 1000) and target.tolist() == [1] * 5
        assert identifier == f"ptbxl:{ecg}"
    assert prepared.by_id["ptbxl:1"]["scp_codes"]["A"] == 0
    assert prepared.by_id["ptbxl:4"]["exclusion_reason"] == "no_mapped_diagnostic_superclass"
    assert prepared.by_id["ptbxl:4"]["eligibility_mask"] == [False] * 5
    assert prepared.by_id["ptbxl:2"]["metadata"]["validated_by_human"] is True

    single_lead = prepare_dataset("ptbxl", ptbxl_source, cache, leads=["II"])
    assert single_lead != initial
    assert PreparedDataset(single_lead, raw_dir=ptbxl_source).partition("train")[0][0].shape == (1, 1000)

    source = ptbxl_source / "records100/1.dat"
    original = bytearray(source.read_bytes())
    original[70] ^= 1
    source.write_bytes(original)
    changed = prepare_dataset("ptbxl", ptbxl_source, cache)
    assert changed != initial
    assert verify_prepared(initial)[0]["dataset_id"] == initial.name
    with pytest.raises(ValueError, match="source waveform changed"):
        prepared.partition("train")[0]
    header = ptbxl_source / "records100/2.hea"
    header.write_bytes(header.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="source header changed"):
        prepared.partition("validation")[0]

    (changed / "examples.jsonl").write_bytes(b"invalid")
    with pytest.raises(ValueError, match="integrity"):
        verify_prepared(changed)
    with pytest.raises(ValueError, match="versioned"):
        PreparedDataset(Path("data/mitbih"))


def test_ptbxl_patient_conflict_is_rejected(ptbxl_source, tmp_path):
    source = ptbxl_source / "ptbxl_database.csv"
    text = source.read_text(encoding="utf-8")
    source.write_text(text.replace("\n2,2,", "\n2,1,"), encoding="utf-8")
    cache = tmp_path / "cache"
    with pytest.raises(ValueError, match="appears in more than one partition"):
        prepare_dataset("ptbxl", ptbxl_source, cache)
    assert list(cache.iterdir()) == []


def _metadata(prepared):
    unfitted = {"method": "none", "parameters": {}, "fit": None}
    return checkpoint_metadata(
        prepared, architecture="baseline", seeds=dict.fromkeys(("python", "numpy", "torch", "loader"), 42),
        run_config={"purpose": "contract-test"},
        imbalance={"method": "none", "partition": "train", "parameters": {}},
        selection={"epoch": 1, "criterion": "synthetic_fixture", "partition": "validation"},
        calibration=unfitted, decision_thresholds=unfitted, evaluation_reports=[],
    )


def test_bundle_roundtrip_and_evaluation_trace(ptbxl_source, tmp_path):
    prepared = PreparedDataset(prepare_dataset("ptbxl", ptbxl_source, tmp_path / "cache"), raw_dir=ptbxl_source)
    model = build_ptbxl_model("baseline", 12, 5)
    metadata = _metadata(prepared)
    path = save_checkpoint(tmp_path / "fixture.pth", model, metadata)
    with pytest.raises(FileExistsError):
        save_checkpoint(path, model, metadata)
    predictor = ResearchPredictor(load_checkpoint(
        path, expected_dataset=prepared.lineage, expected_preprocessing=prepared.recipe["preprocessing"],
    ))
    prediction, = predictor.predict_manifest_batch(prepared, "validation", [0])
    assert prediction["lineage"]["example_id"] == "ptbxl:2"
    assert prediction["status"] == "scores_only"
    assert prediction["decision"] is None
    assert prediction["lineage"]["checkpoint_sha256"] == digest_file(path)

    base = ptbxl_source / "records100/2"
    raw = wfdb.rdrecord(str(base))
    request = dict(sample_rate_hz=100, channels=PTBXL_LEADS, units=["mV"] * 12, input_mode="record", example_id="upload")
    external = predictor.predict_waveform(raw.p_signal, **request)
    assert external["lineage"]["input_sha256"] == prediction["lineage"]["input_sha256"]
    assert len(external["lineage"]["raw_input_sha256"]) == 64
    assert external["scores"] == prediction["scores"]
    with pytest.raises(ValueError, match="sample_rate"):
        predictor.predict_waveform(raw.p_signal, **{**request, "sample_rate_hz": 500})
    with pytest.raises(ValueError, match="shape"):
        predictor.predict_waveform(raw.p_signal.T, **request)
    reordered = predictor.predict_waveform(raw.p_signal[:, ::-1], **{**request, "channels": PTBXL_LEADS[::-1]})
    assert reordered["lineage"]["input_sha256"] == external["lineage"]["input_sha256"]
    with pytest.raises(ValueError, match="duplicate_leads"):
        predictor.predict_waveform(raw.p_signal, **{**request, "channels": ["I"] * 12})
    with pytest.raises(ValueError, match="nonfinite"):
        predictor.predict_waveform(np.full_like(raw.p_signal, np.nan), **request)

    out = tmp_path / "validation"
    report = write_evaluation_evidence(
        predictor, prepared, "validation", out, lambda rows: {"scored_examples": len(rows)},
    )
    evidence = json.loads((out / "report.json").read_bytes())
    assert evidence["metrics"] == {"scored_examples": 1}
    assert evidence["provenance"]["predictions_sha256"] == digest_file(out / "predictions.jsonl")
    assert json.loads((out / "predictions.jsonl").read_bytes())["lineage"]["example_id"] == "ptbxl:2"
    assert report["report_sha256"] == digest_file(out / "report.json")
    with pytest.raises(FileExistsError):
        write_evaluation_evidence(predictor, prepared, "validation", out, lambda _: {})
    final = save_checkpoint(tmp_path / "reported.pth", model, {**metadata, "evaluation_reports": [report]})
    assert load_checkpoint(final).model_sha256 == predictor.checkpoint.model_sha256


def test_checkpoint_rejects_legacy_wrong_metadata_and_incompatible_weights(ptbxl_source, tmp_path):
    prepared = PreparedDataset(prepare_dataset("ptbxl", ptbxl_source, tmp_path / "cache"), raw_dir=ptbxl_source)
    metadata = _metadata(prepared)
    legacy = tmp_path / "renamed_archive.pth"
    torch.save({"model_state_dict": {}}, legacy)
    with pytest.raises(ValueError, match="checkpoint fields"):
        load_checkpoint(legacy)
    model = build_ptbxl_model("baseline", 12, 5)
    for key, value, error in (
        ("labels", metadata["labels"][::-1], "ordered class map"),
        ("architecture_code_sha256", "0" * 64, "architecture implementation"),
        ("preprocessing", {**metadata["preprocessing"], "version": "unknown"}, "preprocessing version"),
        ("selection", {**metadata["selection"], "partition": "test"}, "validation criterion"),
    ):
        with pytest.raises(ValueError, match=error):
            save_checkpoint(tmp_path / "bad.pth", model, {**metadata, key: value})
    with pytest.raises(ValueError, match="validation prediction provenance"):
        save_checkpoint(tmp_path / "bad.pth", model, {
            **metadata, "calibration": {
                "method": "temperature", "parameters": {"temperature": 1.1}, "fit": {
                    "partition": "test", "split_sha256": prepared.lineage["split_sha256"],
                    "predictions_sha256": "1" * 64, "objective": "log loss",
                },
            },
        })
    wrong = build_ptbxl_model("baseline", 1, 5).state_dict()
    invalid = tmp_path / "wrong_shape.pth"
    torch.save({"metadata": metadata, "model_state_dict": wrong, "model_sha256": model_digest(metadata, wrong)}, invalid)
    with pytest.raises(ValueError, match="architecture, inputs, or class map"):
        load_checkpoint(invalid)
    valid = save_checkpoint(tmp_path / "valid.pth", model, metadata)
    expected = copy.deepcopy(prepared.lineage)
    expected["split_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="dataset or split"):
        load_checkpoint(valid, expected_dataset=expected)
