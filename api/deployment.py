"""Load a reviewed candidate only for the baseline it was evaluated against."""
import copy
import io
import hashlib
import json
import os
from pathlib import Path
import torch
from api import accounts
from api.waveform_upload import UploadError
from src.models.checkpoint import LoadedCheckpoint
from src.inference.research import ResearchPredictor
from src.utils.provenance import digest_json, is_digest
from api.batches import CONFIGS, baseline_hash
from src.data.signal_contract import LABELS

# New unresolved reviews of a contributing waveform pause a release even if
# the original approval version itself has not changed.
LIVE_INPUTS = """ AND NOT EXISTS (
 SELECT FROM jsonb_each_text(j.inputs) i
 LEFT JOIN ecg_accounts.approved a ON a.id=i.key AND a.seq::text=i.value
 WHERE a.id IS NULL) """


def releases():
    if not os.getenv("ECG_CANDIDATE_DIR") or not os.getenv("ECG_STUDY_DIR"):
        return {}
    with accounts.database() as db:
        rows = db.execute("SELECT j.config,j.id FROM ecg_accounts.jobs j JOIN "
                          "(SELECT DISTINCT ON(config) config,job FROM ecg_accounts.releases ORDER BY config,seq DESC) r "
                          "ON j.id=r.job AND j.config=r.config WHERE j.state='ready' AND NOT j.invalidated "
                          "AND j.config<>'mitbih-360'"+LIVE_INPUTS).fetchall()
    return {r["config"]:r["id"] for r in rows}


def released_predictor(identity):
    from api import study
    for config,job in releases().items():
        if job==identity:
            predictor = selected(study.resolve(config+"-waveform-42"),"ptbxl")
            if predictor.study.get("feedback_version")==identity:
                return predictor
    raise UploadError("unavailable_release","The release changed. Reload the prediction page.",http_status=409)


def verified_artifact(job):
    if not is_digest(job["id"]) or not is_digest(job["snapshot"]) or not is_digest(job["artifact"]):
        raise ValueError("Invalid candidate identity")
    path = Path(os.environ["ECG_CANDIDATE_DIR"])/job["id"]/str(job["attempts"])/"evaluation/candidate.pth"
    report = job["report"]
    if (report.get("promotion")!="requires_review" or set(report["results"])!={"candidate","original"}
            or json.loads(path.with_name("report.json").read_bytes())!=report
            or json.loads(path.with_name("lock.json").read_bytes())!=report["lock"]
            or report["lock"]["reference"]!=job["baseline_hash"] or baseline_hash(job["config"])!=job["baseline_hash"]):
        raise ValueError("Evaluation or baseline mismatch")
    raw = path.read_bytes()
    lock = job["report"]["lock"]
    if hashlib.sha256(raw).hexdigest()!=job["artifact"] or lock["candidate"]!=job["artifact"]:
        raise ValueError("Artifact mismatch")
    value = torch.load(io.BytesIO(raw),map_location="cpu",weights_only=True)
    plan = value["plan"]
    if (plan!=report["protocol"] or plan!=json.loads(path.with_name("protocol.json").read_bytes())
            or value["labels"]!=list(LABELS[CONFIGS[job["config"]][0]])
            or plan["snapshot"]!=job["snapshot"] or plan["baseline"]!=lock["reference"]
            or digest_json(plan)!=lock["protocol"]):
        raise ValueError("Protocol mismatch")
    return value


def selected(predictor,dataset):
    if not os.environ.get("ECG_CANDIDATE_DIR"):
        return predictor
    previous = predictor.checkpoint
    if dataset=="ptbxl":
        study = getattr(predictor,"study",{})
        if study.get("input_mode")!="waveform":
            return predictor
        config = study["candidate"].removesuffix("-waveform-42")
    else:
        config = "mitbih-360"
    with accounts.database() as db:
        job = db.execute("SELECT j.* FROM ecg_accounts.jobs j WHERE j.id=(SELECT job FROM ecg_accounts.releases "
                         "WHERE config=%s ORDER BY seq DESC LIMIT 1) AND j.config=%s AND NOT invalidated "
                         "AND j.state='ready'"+LIVE_INPUTS,(config,config)).fetchone()
    if not job or job["report"]["lock"]["reference"]!=previous.checkpoint_sha256:
        return predictor
    try:
        value = verified_artifact(job)
        metadata = copy.deepcopy(previous.metadata)
        if list(metadata["labels"])!=value["labels"]:
            raise ValueError("Label order changed")
        model = copy.deepcopy(previous.model)
        base = model.base if dataset=="ptbxl" else model
        base.load_state_dict(value["weights"],strict=True)
        model.eval()
        metadata["calibration"] = dict(method="temperature",parameters={"temperature":value["temperature"]})
        metadata["decision_thresholds"] = dict(method="per_label" if dataset=="ptbxl" else "argmax",
                                               parameters=value["thresholds"])
        result = ResearchPredictor(LoadedCheckpoint(model,metadata,job["artifact"],job["artifact"]))
        if dataset=="ptbxl":
            result.study = dict(study,methods=[],feedback_version=job["id"],report_sha256=digest_json(job["report"]))
        return result
    except (KeyError,OSError,RuntimeError,ValueError,TypeError) as exc:
        raise UploadError("candidate_unavailable","Candidate integrity check failed.",http_status=503) from exc
