"""Versioned checkpoint bundles for prepared ECG datasets."""

import hashlib
import math
import platform
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import torch

from src.data.signal_contract import DATASET_VERSIONS, LABELS, validate_signal_contract
from src.models.mitbih_model import MITBIHBeatModel
from src.models.ptbxl_model import build_ptbxl_model
from src.models.temporal import RRContextMITBIHModel, TerminalStatePTBXLModel
from src.utils.artifacts import LEGACY_MODELS
from src.utils.provenance import PROJECT, canonical_json, code_revision, dependency_versions, is_digest, source_tree_digest


BUNDLE_VERSION = 1
ARCHITECTURES = {"ptbxl": {"baseline", "advanced", "advanced_terminal"}, "mitbih": {"cnn", "cnn_rr"}}
SEMANTICS = {
    "ptbxl": {"task": "multilabel", "output": "independent_logits", "link": "sigmoid"},
    "mitbih": {"task": "multiclass", "output": "exclusive_logits", "link": "softmax"},
}


def _architecture_digest(dataset, architecture):
    paths = [PROJECT / "src/models/ptbxl_model.py"]
    if dataset == "mitbih":
        paths.append(PROJECT / "src/models/mitbih_model.py")
    if architecture in ("advanced_terminal", "cnn_rr"):
        paths.append(PROJECT / "src/models/temporal.py")
        if dataset == "ptbxl":
            paths.append(PROJECT / "src/models/mitbih_model.py")
    return source_tree_digest(paths)


def checkpoint_metadata(
    prepared, *, architecture, seeds, run_config, imbalance, selection, calibration,
    decision_thresholds, evaluation_reports,
):
    """Capture the actual run configuration and verified dataset lineage."""
    dataset = prepared.lineage["name"]
    contract = prepared.recipe["preprocessing"]
    metadata = {
        "bundle_version": BUNDLE_VERSION,
        "architecture": architecture,
        "architecture_code_sha256": _architecture_digest(dataset, architecture),
        "semantics": SEMANTICS[dataset],
        "labels": prepared.recipe["labels"],
        "preprocessing": contract,
        "dataset": prepared.lineage,
        "seeds": seeds,
        "dependencies": {"python": platform.python_version(), **dependency_versions("torch", "numpy", "wfdb")},
        "code_revision": code_revision(),
        "run_config": run_config,
        "imbalance": imbalance,
        "selection": selection,
        "calibration": calibration,
        "decision_thresholds": decision_thresholds,
        "supported_input_modes": ["annotated_manifest_with_prior_rr"] if architecture == "cnn_rr" else [
            contract["input_mode"],
        ],
        "evaluation_reports": evaluation_reports,
    }
    validate_metadata(metadata)
    return metadata


def _fields(value, names, field):
    if not isinstance(value, dict) or set(value) != set(names.split()):
        raise ValueError(f"Missing or unsupported checkpoint fields in {field}. Expected: {names}.")


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _validate_fit(item, lineage, name, methods):
    _fields(item, "method parameters fit", name)
    method = item["method"]
    params = item["parameters"]
    if method == "none":
        if params != {} or item["fit"] is not None:
            raise ValueError(f"Unfitted {name} must have empty parameters and null fitting provenance.")
        return
    if not isinstance(method, str) or method not in methods:
        raise ValueError(f"Unsupported {name} method: {method}")
    fit = item["fit"]
    _fields(fit, "partition split_sha256 predictions_sha256 objective", f"{name}.fit")
    if (
        fit["partition"] != "validation"
        or fit["split_sha256"] != lineage["split_sha256"]
        or not is_digest(fit["predictions_sha256"])
        or not isinstance(fit["objective"], str)
        or not fit["objective"].strip()
    ):
        raise ValueError(f"{name} requires validation prediction provenance from the same split.")


def _validate_policy(metadata, lineage):
    calibration = metadata["calibration"]
    _validate_fit(calibration, lineage, "calibration", {"temperature"})
    if calibration["method"] == "temperature":
        params = calibration["parameters"]
        _fields(params, "temperature", "calibration.parameters")
        temperature = params["temperature"]
        if not _number(temperature) or temperature <= 0:
            raise ValueError("Calibration temperature must be finite and positive.")
    thresholds = metadata["decision_thresholds"]
    if thresholds["method"] == "argmax" and lineage["name"] == "mitbih":
        _fields(thresholds, "method parameters fit", "decision thresholds")
        if thresholds["parameters"] != {} or thresholds["fit"] is not None:
            raise ValueError("Fixed argmax has no fitted parameters or fitting provenance.")
        return
    method = "per_label" if lineage["name"] == "ptbxl" else "max_score"
    _validate_fit(thresholds, lineage, "decision thresholds", {method})
    if thresholds["method"] != "none":
        params = thresholds["parameters"]
        fields = LABELS[lineage["name"]] if method == "per_label" else ("minimum",)
        _fields(params, " ".join(fields), "decision_thresholds.parameters")
        if any(not _number(value) or not 0 <= value <= 1 for value in params.values()):
            raise ValueError("Decision thresholds must be finite values in [0, 1].")


def validate_metadata(metadata):
    _fields(
        metadata, "bundle_version architecture architecture_code_sha256 semantics labels preprocessing dataset seeds dependencies "
        "code_revision run_config imbalance selection calibration decision_thresholds supported_input_modes "
        "evaluation_reports", "metadata",
    )
    canonical_json(metadata)
    if type(metadata["bundle_version"]) is not int or metadata["bundle_version"] != BUNDLE_VERSION:
        raise ValueError("Unsupported checkpoint bundle version.")
    lineage = metadata["dataset"]
    _fields(lineage, "name version dataset_id split_sha256 examples_sha256 source_sha256", "dataset")
    dataset = lineage["name"]
    if not isinstance(dataset, str) or dataset not in DATASET_VERSIONS or lineage["version"] != DATASET_VERSIONS[dataset]:
        raise ValueError("Unknown or incompatible checkpoint dataset version.")
    if any(not is_digest(lineage[key]) for key in ("dataset_id", "split_sha256", "examples_sha256", "source_sha256")):
        raise ValueError("Dataset lineage requires SHA-256 identities for the dataset, split, examples, and sources.")
    if not isinstance(metadata["architecture"], str) or metadata["architecture"] not in ARCHITECTURES[dataset] or metadata["semantics"] != SEMANTICS[dataset]:
        raise ValueError("Incompatible checkpoint architecture or task/output semantics.")
    if metadata["architecture_code_sha256"] != _architecture_digest(dataset, metadata["architecture"]):
        raise ValueError("Checkpoint architecture implementation differs from the installed model code.")
    if metadata["labels"] != list(LABELS[dataset]):
        raise ValueError("Incompatible ordered class map.")
    validate_signal_contract(dataset, metadata["preprocessing"])
    supported = ["annotated_manifest_with_prior_rr"] if metadata["architecture"] == "cnn_rr" else [
        metadata["preprocessing"]["input_mode"],
    ]
    if metadata["supported_input_modes"] != supported:
        raise ValueError("Checkpoint input modes do not match its preprocessing contract.")

    revision = metadata["code_revision"]
    _fields(revision, "git_commit source_sha256", "code_revision")
    commit = revision["git_commit"]
    if not is_digest(revision["source_sha256"]) or (
        commit is not None and (not isinstance(commit, str) or len(commit) != 40 or any(c not in "0123456789abcdef" for c in commit))
    ):
        raise ValueError("Checkpoint requires a code tree digest and a Git revision when available.")
    seeds = metadata["seeds"]
    if not isinstance(seeds, dict) or not {"python", "numpy", "torch", "loader"} <= set(seeds) or any(
        type(seed) is not int or seed < 0 for seed in seeds.values()
    ):
        raise ValueError("Checkpoint requires explicit Python, NumPy, Torch, and loader seeds.")
    deps = metadata["dependencies"]
    if not isinstance(deps, dict) or not {"python", "torch", "numpy", "wfdb"} <= set(deps) or any(
        not isinstance(value, str) or not value.strip() for value in deps.values()
    ):
        raise ValueError("Checkpoint requires Python, Torch, NumPy, and WFDB dependency versions.")
    if not isinstance(metadata["run_config"], dict) or not metadata["run_config"]:
        raise ValueError("Checkpoint requires the training run configuration.")
    if metadata["architecture"] == "cnn_rr":
        context = metadata["run_config"].get("context")
        if (metadata["run_config"].get("purpose") != "architecture_ablation"
                or not isinstance(context, dict) or context.get("version") != "prior_annotation_rr_v1"
                or not is_digest(context.get("development_context_sha256"))):
            raise ValueError("The RR model requires a development context contract and manifest digest.")
    imbalance = metadata["imbalance"]
    _fields(imbalance, "method partition parameters", "imbalance")
    if not isinstance(imbalance["method"], str) or not imbalance["method"].strip() or (
        imbalance["partition"] != "train" or not isinstance(imbalance["parameters"], dict)
    ):
        raise ValueError("Checkpoint weighting and sampling provenance must refer to training data.")
    selection = metadata["selection"]
    _fields(selection, "epoch criterion partition", "selection")
    if (
        type(selection["epoch"]) is not int or selection["epoch"] < 1 or selection["partition"] != "validation"
        or not isinstance(selection["criterion"], str) or not selection["criterion"].strip()
    ):
        raise ValueError("Checkpoint selection requires a positive epoch and a validation criterion.")
    _validate_policy(metadata, lineage)
    reports = metadata["evaluation_reports"]
    if not isinstance(reports, list):
        raise ValueError("Evaluation reports must be an explicit list, empty until evaluated.")
    for report in reports:
        _fields(report, "partition split_sha256 report_sha256 predictions_sha256 model_sha256", "evaluation report")
        if (
            report["partition"] not in ("validation", "test")
            or report["split_sha256"] != lineage["split_sha256"]
            or any(not is_digest(report[key]) for key in ("report_sha256", "predictions_sha256", "model_sha256"))
        ):
            raise ValueError("Evaluation report does not identify predictions and a report from the checkpoint split.")


def _weights_digest(state):
    if not isinstance(state, Mapping) or not state or any(
        not isinstance(key, str) or not isinstance(tensor, torch.Tensor) for key, tensor in state.items()
    ):
        raise ValueError("Checkpoint model_state_dict must contain named tensors.")
    digest = hashlib.sha256()
    for key, tensor in sorted(state.items()):
        if tensor.layout != torch.strided or (tensor.is_floating_point() and not torch.isfinite(tensor).all()):
            raise ValueError(f"Unsupported or nonfinite checkpoint tensor: {key}")
        digest.update(canonical_json([key, str(tensor.dtype), list(tensor.shape)]))
        digest.update(tensor.detach().cpu().contiguous().reshape(-1).view(torch.uint8).numpy().tobytes())
    return digest.hexdigest()


def model_digest(metadata, state) -> str:
    """Identity for weights and inference semantics, excluding reports derived from them."""
    digest = hashlib.sha256()
    digest.update(canonical_json({key: value for key, value in metadata.items() if key != "evaluation_reports"}))
    digest.update(bytes.fromhex(_weights_digest(state)))
    return digest.hexdigest()


def build_model(dataset, architecture, channels, outputs):
    if architecture not in ARCHITECTURES[dataset]:
        raise ValueError(f"Unsupported {dataset} model architecture: {architecture}")
    if dataset == "ptbxl":
        if architecture == "advanced_terminal":
            return TerminalStatePTBXLModel(channels, outputs)
        return build_ptbxl_model(architecture, channels, outputs)
    if architecture == "cnn_rr":
        return RRContextMITBIHModel(outputs)
    return MITBIHBeatModel(outputs)


def _build_model(metadata, state):
    with torch.random.fork_rng(devices=[]):
        model = build_model(metadata["dataset"]["name"], metadata["architecture"],
                            len(metadata["preprocessing"]["channels"]), len(metadata["labels"]))
    expected = model.state_dict()
    if any(key in expected and tensor.dtype != expected[key].dtype for key, tensor in state.items()):
        raise ValueError("Checkpoint tensor types do not match its declared architecture.")
    try:
        model.load_state_dict(state, strict=True)
    except RuntimeError as exc:
        raise ValueError(f"Checkpoint weights do not match its declared architecture, inputs, or class map: {exc}") from exc
    return model.eval()


def _validate_bundle(bundle):
    _fields(bundle, "metadata model_state_dict model_sha256", "bundle")
    metadata = bundle["metadata"]
    validate_metadata(metadata)
    model_sha256 = model_digest(metadata, bundle["model_state_dict"])
    if bundle["model_sha256"] != model_sha256 or any(
        report["model_sha256"] != model_sha256 for report in metadata["evaluation_reports"]
    ):
        raise ValueError("Checkpoint model identity does not match its weights, metadata, or report references.")


def save_checkpoint(path, model, metadata):
    """Validate a bundle and publish once. Use a new path when adding evaluation reports."""
    path = Path(path).resolve()
    if path.is_relative_to(LEGACY_MODELS):
        raise ValueError("Checkpoint bundles belong outside the historical models archive.")
    validate_metadata(metadata)
    state = model.state_dict()
    bundle = {"metadata": metadata, "model_state_dict": state, "model_sha256": model_digest(metadata, state)}
    _validate_bundle(bundle)
    _build_model(metadata, state)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        try:
            torch.save(bundle, stream)
            stream.flush()
        except BaseException:
            stream.close()
            path.unlink()
            raise
    return path


@dataclass(frozen=True)
class LoadedCheckpoint:
    model: torch.nn.Module
    metadata: dict
    model_sha256: str
    checkpoint_sha256: str

    def prediction_lineage(self, *, example_id, partition, input_sha256):
        if not isinstance(example_id, str) or not example_id.strip() or not is_digest(input_sha256):
            raise ValueError("Prediction provenance requires an example ID and SHA-256 input identity.")
        if partition not in ("train", "validation", "test", "external"):
            raise ValueError("Prediction provenance requires an explicit partition.")
        return {
            "example_id": example_id, "partition": partition, "input_sha256": input_sha256,
            "model_sha256": self.model_sha256, "checkpoint_sha256": self.checkpoint_sha256,
            "dataset": self.metadata["dataset"], "preprocessing": self.metadata["preprocessing"],
        }


def load_checkpoint(path, *, device="cpu", expected_dataset=None, expected_preprocessing=None):
    """Load weights-only data and reject archives, missing metadata, and incompatible state."""
    path = Path(path).resolve(strict=True)
    if path.is_relative_to(LEGACY_MODELS):
        raise ValueError("Historical model artifacts cannot be loaded as checkpoint bundles.")
    with path.open("rb") as stream:
        checkpoint_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
        stream.seek(0)
        bundle = torch.load(stream, map_location="cpu", weights_only=True)
    _validate_bundle(bundle)
    metadata = bundle["metadata"]
    if expected_dataset is not None and metadata["dataset"] != expected_dataset:
        raise ValueError("Checkpoint dataset or split does not match the requested prepared dataset.")
    if expected_preprocessing is not None and metadata["preprocessing"] != expected_preprocessing:
        raise ValueError("Checkpoint preprocessing does not match the requested pipeline.")
    model = _build_model(metadata, bundle["model_state_dict"]).to(device)
    return LoadedCheckpoint(model, metadata, bundle["model_sha256"], checkpoint_sha256)
