from pathlib import Path
from types import SimpleNamespace

import pytest
import torch
import numpy as np
from torch.utils.data import TensorDataset

from src.data.partitions import (
    MITBIH_CATALOG,
    MITBIH_TEST,
    MITBIH_VALIDATION,
    PartitionAudit,
    development_assignments,
    mitbih_partition,
    verify_canonical_mitbih_sources,
    verify_mitbih_subject_metadata,
)
from src.data.prepare import _mitbih_alias_inventory, _mitbih_examples, _mitbih_sources
from src.data.signal_contract import signal_contract
from src.training.train_official_ptbxl import train


def mitbih_window(record, source, partition, center, offset=0):
    return {
        "example_id": f"{record}:{center}", "recording_id": record, "canonical_recording_id": source,
        "partition": partition, "subject_id": "201", "included": True,
        "source_offset_samples": offset, "beat_center": center,
        "window_start": center - 20, "window_end_exclusive": center + 20,
        "source_center": center + offset, "source_start": center - 20 + offset,
        "source_end_exclusive": center + 20 + offset,
    }


def test_mitbih_canonical_release_rejects_renamed_replacement(tmp_path):
    records = sorted(MITBIH_CATALOG)
    (tmp_path / "RECORDS").write_text("\n".join([*records[1:], "999"]))
    with pytest.raises(ValueError, match="allowlist"):
        _mitbih_sources(tmp_path)
    sources = {f"{record}.{ext}": digest for record, files in MITBIH_CATALOG.items() for ext, digest in files.items()}
    sources["100.dat"] = sources["101.dat"]
    with pytest.raises(ValueError, match=r"canonical release mismatch at 100.dat"):
        verify_canonical_mitbih_sources(sources)


def test_derivative_excerpt_is_excluded_and_matches_after_baseline_offset(tmp_path, monkeypatch):
    (tmp_path / "100.hea").write_text("canonical")
    folder = tmp_path / "x_mitdb"
    folder.mkdir()
    (folder / "701.hea").write_text("derivative")
    original = np.asarray([[1, 2], [3, 5], [7, 11]])
    source_header = SimpleNamespace(comments=[], fs=360, sig_len=21603)
    derived_header = SimpleNamespace(comments=["Produced by xform from record 100, beginning at 1:00"],
                                     fs=360, sig_len=3)
    monkeypatch.setattr("src.data.prepare.wfdb.rdheader",
                        lambda path: derived_header if path.endswith("701") else source_header)
    monkeypatch.setattr("src.data.prepare._check_wfdb_files", lambda *args: None)
    coordinates = []

    def record(path, *, physical, sampfrom=None, sampto=None):
        wave = original + 32 if path.endswith("701") else original
        if not path.endswith("701"):
            coordinates.append((sampfrom, sampto))
        return SimpleNamespace(fs=360, sig_name=["MLII", "V1"], d_signal=wave)

    monkeypatch.setattr("src.data.prepare.wfdb.rdrecord", record)
    inventory = _mitbih_alias_inventory(tmp_path, {})
    assert set(inventory) == {"x_mitdb/701.hea"}
    excerpt = inventory["x_mitdb/701.hea"]
    assert excerpt["status"] == "verified_source_excerpt"
    assert excerpt["canonical_recording_id"] == "100"
    assert coordinates == [(21600, 21603)]


def test_annotated_beat_extraction_preserves_center_and_rejects_partial_window(tmp_path, monkeypatch):
    count = 500
    values = np.column_stack((np.arange(count) % 29, np.arange(count) % 31))
    header = SimpleNamespace(
        sig_len=count, fs=360, sig_name=["MLII", "V1"], units=["mV", "mV"], baseline=[0, 0],
        adc_gain=[20, 20], comments=[], fmt=["212", "212"], adc_res=[11, 11],
    )
    annotation = SimpleNamespace(sample=[99, 240, 401], symbol=["N", "V", "N"])
    monkeypatch.setattr("src.data.prepare.wfdb.rdheader", lambda _: header)
    monkeypatch.setattr("src.data.prepare.wfdb.rdrecord",
                        lambda *args, **kwargs: SimpleNamespace(fmt=header.fmt, d_signal=values))
    monkeypatch.setattr("src.data.prepare.wfdb.rdann", lambda *args: annotation)
    monkeypatch.setattr("src.data.prepare._check_wfdb_files", lambda *args: None)
    monkeypatch.setattr("src.data.prepare.verify_mitbih_subject_metadata", lambda *args: None)
    monkeypatch.setattr("src.data.prepare._header_metadata", lambda _: {})
    first, middle, last = list(_mitbih_examples(tmp_path, ["100"], signal_contract("mitbih")))
    assert first[0]["exclusion_reason"] == last[0]["exclusion_reason"] == "incomplete_window"
    assert first[1] is None and last[1] is None
    example, tensor = middle
    assert (example["source_start"], example["source_center"], example["source_end_exclusive"]) == (140, 240, 340)
    assert example["mapped_class"] == "V" and example["exclusion_reason"] is None
    assert tensor.shape == (2, 200) and np.isfinite(tensor).all()


def test_mitbih_frozen_folds_exclude_holdouts_and_group_201_202():
    folds = list(map(set, development_assignments()))
    assert len(folds) == 4
    assert sum(map(len, folds)) == len(set.union(*folds))
    assert set.union(*folds).isdisjoint(MITBIH_TEST | MITBIH_VALIDATION)
    assert mitbih_partition("201") == mitbih_partition("202") == "validation"
    headers = {record: SimpleNamespace(comments=["68 M 1960 2851 x1"]) for record in ("201", "202")}
    verify_mitbih_subject_metadata(headers)
    headers["202"].comments = ["68 M 1961 2851 x1"]
    with pytest.raises(ValueError, match="tape IDs"):
        verify_mitbih_subject_metadata(headers)


def test_mitbih_rejects_subject_overlap_and_repeated_canonical_centers():
    first = mitbih_window("201", "201", "train", 100)
    audit = PartitionAudit("mitbih")
    audit.add(first)
    with pytest.raises(ValueError, match="Patient/subject"):
        audit.add(mitbih_window("202", "202", "test", 100))
    audit = PartitionAudit("mitbih")
    audit.add(first)
    with pytest.raises(ValueError, match="Repeated canonical source-center"):
        audit.add(mitbih_window("202", "201", "train", 50, offset=50))


def test_coordinate_audit_detects_half_open_overlap():
    audit = PartitionAudit("mitbih")
    audit.intervals["201"] = [(80, 120, "train"), (120, 160, "test")]
    audit.finish()
    audit.intervals["201"][1] = (119, 159, "test")
    with pytest.raises(ValueError, match="windows overlap"):
        audit.finish()


def test_ptbxl_fold_ten_cannot_enter_fit():
    audit = PartitionAudit("ptbxl")
    with pytest.raises(ValueError, match="outside its official fold partition"):
        audit.add({"partition": "train", "patient_id": "123", "ecg_id": "10", "strat_fold": 10})
    prepared = SimpleNamespace(lineage={"name": "ptbxl"}, recipe={"official_ptbxl_metadata": False})
    with pytest.raises(ValueError, match="verified release metadata"):
        train(prepared, Path("unused"), epochs=1)


def test_official_trainer_never_opens_test_partition(tmp_path, monkeypatch):
    from src.training import prepared_training as trainer

    opened = []

    class DevelopmentData(TensorDataset):
        shape = (2, 12, 16)

    class GuardedDataset:
        lineage = {"name": "ptbxl"}
        recipe = {"official_ptbxl_metadata": True, "labels": ["CD", "HYP", "MI", "NORM", "STTC"]}

        def partition(self, name):
            assert name in ("train", "validation")
            opened.append(name)
            data = DevelopmentData(torch.ones(self.shape), torch.ones(2, 5), torch.arange(2))
            data.rows = [{"example_id": f"{name}:{i}", "patient_id": f"{name}:{i}"} for i in range(2)]
            return data

        shape = DevelopmentData.shape

    monkeypatch.setattr(trainer, "checkpoint_metadata", lambda *args, **kwargs: kwargs)
    monkeypatch.setattr(trainer, "save_checkpoint", lambda path, model, metadata: metadata)
    monkeypatch.setattr(trainer, "load_checkpoint", lambda *args, **kwargs: None)
    monkeypatch.setattr(trainer, "ResearchPredictor", lambda *args: None)
    monkeypatch.setattr(trainer, "write_evaluation_evidence", lambda *args, **kwargs: None)
    previous_threads = torch.get_num_threads()
    previous_determinism = torch.are_deterministic_algorithms_enabled()
    try:
        result = train(GuardedDataset(), tmp_path / "baseline", epochs=1, threads=1)
    finally:
        torch.set_num_threads(previous_threads)
        torch.use_deterministic_algorithms(previous_determinism)
    assert opened == ["train", "validation"]
    assert result["run_config"]["fit_folds"] == list(range(1, 9))
    assert result["run_config"]["selection_fold"] == 9
    assert result["selection"]["partition"] == "validation"
