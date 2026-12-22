"""Read-only serving of explicitly selected, frozen study artifacts."""
import os
from functools import lru_cache
from pathlib import Path

import torch
from torch import nn

from api.waveform_upload import UploadError
from src.inference.research import ResearchPredictor
from src.models.checkpoint import LoadedCheckpoint, SEMANTICS
from src.study import attribution, context, models, workflow
from src.study.evaluate import candidates, load_bundle, read
from src.study.paired import LABELS5
from src.utils.provenance import digest_file, digest_json

CONFIGS = {name: (config, seed) for name, config, seed in candidates()}


def evidence(root, name):
    if name not in CONFIGS:
        raise ValueError("Unknown candidate")
    index = read(root / "reports.json")
    lock = read(root / "lock.json")
    report = read(root / name / "report.json")
    config, seed = CONFIGS[name]
    sha = lock["checkpoints"][name]
    if (digest_json(lock) != index["lock"] or index["lock"] != report["lock"]
            or digest_file(root / "protocol.json") != lock["plan"]
            or report["version"] != 1 or report["config"] != list(config) or report["seed"] != seed
            or digest_json(report) != index["reports"][name] or sha != report["checkpoint"]
            or digest_file(root / name / "checkpoint.pth") != sha
            or digest_file(root / name / "test.jsonl.gz") != report["predictions"]
            or digest_file(Path(models.__file__)) != lock["model_code"]
            or digest_file(Path(context.__file__)) != lock["context_code"]):
        raise ValueError("Report and checkpoint identity mismatch")
    return report


def available(name):
    directory = os.environ.get("ECG_STUDY_DIR")
    if not directory:
        return None
    root = Path(directory)
    try:
        return evidence(root, name)
    except (OSError, KeyError, ValueError, TypeError):
        return None


def methods(root, name, report):
    try:
        checks = read(root / "attribution.json")
        record = checks["results"][name]
        if (checks["lock"] == report["lock"] and checks["code"] == digest_file(Path(attribution.__file__))
                and checks["policy"] == attribution.POLICY and record["checkpoint"] == report["checkpoint"]):
            return [method for method in ("ig", "cam") if record[method]["passed"] is True]
    except (KeyError, ValueError, OSError, TypeError):
        pass
    return []


@lru_cache(maxsize=12)
def cached(root, name, sha):
    return load_bundle(root, name, sha)


class FixedContext(nn.Module):
    def __init__(self, model, metadata):
        super().__init__()
        self.base = model
        self.fixed = metadata

    def forward(self, x):
        return self.base(x, self.fixed)


def resolve(name, data=None):
    report = available(name)
    if not report or report["seed"] != 42 or report["config"][2] in ("metadata", "estimated"):
        raise UploadError("checkpoint_unavailable", "This combination has no verified serving checkpoint.",
                          "model_unavailable", 503)
    root = Path(os.environ["ECG_STUDY_DIR"])
    sha = report["checkpoint"]
    model, meta = cached(root, name, sha)
    schema = meta["metadata_schema"]
    if data is not None and not schema:
        raise UploadError("unexpected_context", "Select a verified fusion configuration.")
    fixed = None
    patient = None
    if schema:
        try:
            patient = context.supplied({} if data is None else data)
        except ValueError as exc:
            raise UploadError("invalid_context", str(exc)) from exc
        fixed = torch.from_numpy(context.encode(patient, schema, meta["config"][2]))[None]
    predictor = make_predictor(model, meta, sha, fixed)
    predictor.study = dict(candidate=name, input_mode=meta["config"][2], schema=schema, context=patient,
                           methods=methods(root, name, report), report_sha256=digest_json(report))
    return predictor


def make_predictor(model, meta, sha, fixed):
    metadata = dict(bundle_version=2, architecture=meta["config"][0], run_config={},
                    dataset=dict(name="ptbxl", version="1.0.3", dataset_id=meta["dataset_id"]),
                    semantics=SEMANTICS["ptbxl"], labels=LABELS5, preprocessing=meta["preprocessing"],
                    supported_input_modes=["record"], calibration=dict(method="temperature",
                    parameters=dict(temperature=meta["temperature"])),
                    decision_thresholds=dict(method="per_label", parameters=meta["thresholds"]))
    return ResearchPredictor(LoadedCheckpoint(FixedContext(model, fixed), metadata, sha, sha))


def workflow_directory():
    return Path(os.environ.get("ECG_WORKFLOW_DIR", workflow.ROOT))


def workflow_report(spec):
    folder = workflow_directory()/spec.name
    release = read(folder/"release.json")
    report = read(folder/"report.json")
    protocol = read(folder/"protocol.json")
    lock = folder.parent/"lock-with-optional.json"
    if not lock.exists():
        lock = folder.parent/"lock-defaults.json"
    if (release != dict(checkpoint=digest_file(folder/"checkpoint.pth"),report=digest_json(report))
            or read(lock).get(spec.name) != release["checkpoint"]
            or protocol["policy"] != digest_file(Path(workflow.__file__))
            or report["workflow"] != spec.descriptor() or report["checkpoint"] != release["checkpoint"]
            or report["predictions"] != digest_file(folder/"test.jsonl.gz")
            or report["protocol"] != digest_file(folder/"protocol.json")):
        raise ValueError("Workflow checkpoint and evidence disagree")
    return report


@lru_cache(maxsize=7)
def workflow_bundle(folder, spec, sha):
    if digest_file(folder/"checkpoint.pth") != sha:
        raise ValueError("Workflow checkpoint changed")
    return workflow.load_checkpoint(folder/"checkpoint.pth",spec)


def workflow_predictor(spec, data=None):
    try:
        report = workflow_report(spec)
        sha = report["checkpoint"]
        model, meta = workflow_bundle(workflow_directory()/spec.name,spec,sha)
        if meta["plan"] != report["protocol"] or meta["dataset_id"] != report["dataset_id"]:
            raise ValueError("Checkpoint training identity mismatch")
    except (ValueError, OSError, KeyError, TypeError, RuntimeError) as exc:
        raise UploadError("checkpoint_unavailable","Missing or incompatible workflow checkpoint or report.",
                          "model_unavailable",503) from exc
    try:
        patient, fixed = workflow.encode(meta,data)
    except ValueError as exc:
        raise UploadError("invalid_context",str(exc)) from exc
    predictor = make_predictor(model, meta, sha, fixed)
    checked = report["attribution_code"] == digest_file(Path(attribution.__file__))
    predictor.study = dict(candidate=spec.name,input_mode=spec.mode,workflow=meta["workflow"],
                           schema=meta["metadata_schema"],context=patient,report_sha256=digest_json(report),
                           methods=[k for k,v in report["attribution"].items() if checked and v["passed"]])
    return predictor
