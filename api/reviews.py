"""A short-lived signed receipt binds a review or explanation to exact source bytes."""
import hashlib
import io
import json
import os
from time import monotonic

import numpy as np
import torch
from flask import Blueprint, current_app, g, jsonify, request
from itsdangerous import BadSignature, URLSafeTimedSerializer

from api import study
from api.waveform_upload import NATIVE_FILE_BYTES, UploadError, read_upload
from src.data.signal_contract import UNIT_TO_MV
from src.study.attribution import POLICY, explain
from src.study.context import UNITS
from api.review_queue import submit
from src.study.paired import physical_hash

routes = Blueprint("research", __name__)
def signer():
    key = os.environ.get("ECG_RECEIPT_SECRET","")
    if len(key) < 32 or key in (os.environ.get("ECG_TRAINING_SECRET"), os.environ.get("ECG_CURATOR_KEY")):
        raise UploadError("receipt_unavailable","The receipt signing service is unavailable.",http_status=503)
    return URLSafeTimedSerializer(key,salt="ecg-account-receipt-v2")


def receipt(response, waveform, status, fields):
    model = response["model"]
    info = response["input"]
    raw = request.files["waveform"].stream.getvalue()
    names = [c.upper() for c in waveform.channels]
    order = [names.index(c) for c in model["preprocessing"]["channels"]]
    physical = np.array(waveform.samples) * [UNIT_TO_MV[u] for u in waveform.units]
    context = model.get("context") or {}
    payload = dict(request_id=response["request_id"], dataset=response["dataset"], task=model["task_type"],
                   model=model, input=info, quality=response["quality"], status=status, scores=fields.get("scores"),
                   decision=fields.get("decision"), sha=hashlib.sha256(raw).hexdigest(),
                   normalized_sha256=fields.get("lineage", {}).get("input_sha256"),
                   physical_sha256=physical_hash(physical[:, order]),
                   scaling_to_mv=[UNIT_TO_MV[u] for u in waveform.units],
                   context={field: dict(value=context.get(field), unit=unit,
                            provenance="researcher-supplied" if context.get(field) is not None else "missing")
                            for field, unit in UNITS.items()})
    response["content_sha256"] = payload["sha"]
    payload["author"] = g.account["id"]
    return signer().dumps(payload)


def original():
    try:
        payload = signer().loads(request.form["receipt"], max_age=3600)
        if payload.get("author") != g.account["id"]:
            raise UploadError("receipt_owner","This receipt belongs to another account.",http_status=403)
        raw = request.files["waveform"].stream.read(NATIVE_FILE_BYTES + 1)
    except (BadSignature, KeyError) as exc:
        raise UploadError("invalid_receipt", "Analyze the ECG again to renew the signed receipt.") from exc
    if hashlib.sha256(raw).hexdigest() != payload["sha"]:
        raise UploadError("source_mismatch", "The file differs from the reviewed prediction.")
    return payload, raw


@routes.errorhandler(UploadError)
def failure(error):
    return jsonify(error=dict(code=error.code, message=str(error)), status=error.status), error.http_status


@routes.post("/api/feedback")
def feedback():
    payload, raw = original()
    try:
        review = json.loads(request.form["review"])
        if not isinstance(review, dict):
            raise ValueError("Expected review fields")
        result = submit(raw, payload, review)
    except (ValueError, KeyError, TypeError, RecursionError) as exc:
        raise UploadError("invalid_review", "Check retention permission, subject key, verdict and reviewed labels.") from exc
    return jsonify(result)


@routes.post("/api/explain")
def explanation():
    payload, raw = original()
    info = payload["input"]
    description = payload["model"]
    if "workflow" in description:
        policy = description["workflow"]
        spec = study.workflow.select(policy["architecture"],policy["rate"],policy["mode"])
        predictor = study.workflow_predictor(spec,description.get("context"))
    else:
        predictor = study.resolve(description.get("candidate"), description.get("context"))
    method, label = request.form.get("method"), request.form.get("label")
    if (description["checkpoint_sha256"] != predictor.checkpoint.checkpoint_sha256
            or method not in predictor.study["methods"] or label not in description["labels"]
            or payload["status"] not in ("classification", "abstention")):
        raise UploadError("attribution_unavailable", "This explanation has no verified development check.", http_status=422)
    def compute():
        wave = read_upload(io.BytesIO(raw), format_name=info["format"], rate=info["sample_rate_hz"],
                           mode=info["input_mode"], unit=info["units"][0])
        x, _ = predictor.prepare_waveform(wave.samples, sample_rate_hz=wave.sample_rate_hz,
                                           channels=wave.channels, units=wave.units, input_mode=wave.input_mode)
        wrapper = predictor.checkpoint.model
        values, error = explain(wrapper.base, torch.from_numpy(x)[None], wrapper.fixed, label, method)
        if error is not None and error > POLICY["max_residual"]:
            raise UploadError("numerical_check", "The attribution completeness check failed.", http_status=422)
        return dict(request_id=payload["request_id"], checkpoint=description["checkpoint_sha256"], label=label,
                    method=method, values=values.tolist(), residual=error, across_leads=method=="cam",
                    fixed_context=wrapper.fixed is not None, scale=float(np.percentile(values.abs().numpy(), 99)))
    pool = current_app.extensions.get("ecg_inference")
    return jsonify(pool.predict(compute, monotonic() + 12) if pool else compute())


@routes.get("/api/study")
def listing():
    return jsonify([dict(name=name, architecture=config[0], rate=config[1], mode=config[2], seed=seed,
                         available=study.available(name) is not None) for name,(config,seed) in study.CONFIGS.items()])


@routes.get("/api/workflow")
def workflow_catalog():
    items = []
    for spec in study.workflow.selections(optional=True):
        try:
            study.workflow_predictor(spec)
            ready = True
        except UploadError:
            ready = False
        items.append(dict(**spec.descriptor(),name=spec.name,available=ready,
                          default=spec==study.workflow.select(spec.architecture,spec.rate)))
    return jsonify(items)


@routes.get("/api/workflow/<name>")
def workflow_evidence(name):
    for spec in study.workflow.selections(optional=True):
        if spec.name == name:
            try:
                return jsonify(study.workflow_report(spec))
            except (OSError,KeyError,ValueError,TypeError):
                break
    raise UploadError("evidence_unavailable","Workflow report unavailable.",http_status=404)


@routes.get("/api/study/<name>")
def report(name):
    result = study.available(name)
    if result is None:
        raise UploadError("evidence_unavailable", "Missing or mismatched checkpoint evidence.", http_status=404)
    return jsonify(result)
