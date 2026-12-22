"""Flask routes for the ECG research interface."""

import json
import io
import math
import os
import pickle
from functools import lru_cache
from pathlib import Path
from time import monotonic
from uuid import uuid4

from flask import Flask, Request, g, jsonify, redirect, render_template, request, send_from_directory, url_for
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge, RequestTimeout

from api.policy import MAX_REQUEST_BYTES, authorize_request, check_deadline, response_headers
from api.project_benchmarks import read_benchmark
from api import access, accounts, dashboard, deployment, governance, help as project_help, limits, review_queue, reviews, study
from api.account_db import AccountStoreUnavailable
from api import email_access
from src.study.models import ARCHS, key
from api.waveform_upload import NATIVE_FILE_BYTES
from api.waveform_upload import MAX_FILE_BYTES, MAX_LEADS, MAX_SAMPLES, UploadError, Waveform, read_upload, sampling_rate
from src.data.signal_contract import UNIT_TO_MV
from src.inference.predict import load_predictor
from src.inference.research import QUALITY_FAILURES, UNSUPPORTED_WAVEFORMS, WaveformInputError
from src.utils.provenance import canonical_json


FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
class ResearchApp(Flask):
    def log_exception(self, exc_info):
        self.logger.error("Unhandled error endpoint=%s type=%s", request.endpoint, exc_info[0].__name__)


app = ResearchApp(__name__, static_folder=FRONTEND / "static", template_folder=FRONTEND)
app.register_blueprint(project_help.routes)
app.register_blueprint(review_queue.routes)
app.register_blueprint(reviews.routes)
app.register_blueprint(accounts.routes)
app.register_blueprint(email_access.routes)
app.register_blueprint(governance.routes)
app.register_blueprint(governance.admin)
app.config.update(DEBUG=False, MAX_CONTENT_LENGTH=MAX_REQUEST_BYTES, MAX_FORM_MEMORY_SIZE=64 * 1024,
                  MAX_FORM_PARTS=7, ECG_ALLOWED_ORIGINS=frozenset(), ECG_REQUIRED_MODELS=("ptbxl", "mitbih"))


class UploadBuffer(io.BytesIO):
    def write(self, data):
        if self.tell() + len(data) > g.get("file_limit", MAX_FILE_BYTES):
            g.ecg_file_too_large = True
            raise RequestEntityTooLarge()
        return super().write(data)


class InMemoryRequest(Request):
    def _get_file_stream(self, total_content_length, content_type, filename=None, content_length=None):
        buffer = UploadBuffer()
        g.setdefault("ecg_upload_buffers", []).append(buffer)
        return buffer


app.request_class = InMemoryRequest
app.after_request(response_headers)


@app.teardown_request
def close_upload_buffers(_error):
    for buffer in g.pop("ecg_upload_buffers", []):
        buffer.close()

MODEL_UNAVAILABLE = "A compatible research checkpoint is unavailable."
REQUEST_FIELDS = {"samples", "sample_rate_hz", "channels", "units", "input_mode", "example_id"}
UPLOAD_FIELDS = {"source", "format", "sample_rate_hz", "input_mode", "example_id"}
DATASETS = {"ptbxl": "PTB-XL", "mitbih": "MIT-BIH"}
INPUT_MESSAGES = {
    "invalid_example_id": "Provide an example ID of 1 to 128 characters.",
    "unsupported_input_mode": "Use the input mode listed in the model contract.",
    "unsupported_lead_identity": "Supply only supported ECG lead names from the model contract.",
    "missing_or_duplicate_leads": "Provide each required lead once, using its actual identity.",
    "unsupported_signal_units": "Supply physical voltage units for each lead (V, mV or uV).",
    "unexpected_sample_rate": "Use the native sampling rate listed in the model contract.",
    "unexpected_waveform_shape": "Provide exactly the required sample count and one column per submitted lead.",
    "expected_named_leads": "Provide a list of ECG lead names.",
    "expected_numeric_time_major_matrix": "Provide a numeric matrix with one row per timestamp.",
    "invalid_numeric_waveform": "Use the same number of finite numeric values in each sample row.",
    "nonfinite_signal": "Replace missing or nonfinite samples with a complete waveform export.",
    "implausible_physical_scale": "Verify the signal units and gain. The waveform exceeds the physical scale limit.",
    "flat_or_low_variation_lead": "A required lead has very low variation. Check that the lead was recorded.",
    "sustained_extreme_plateau": "A required lead has a sustained extreme plateau. Check for clipping or saturation.",
}


@lru_cache(maxsize=4)
def _load_predictor(dataset, path):
    return load_predictor(path, dataset=dataset)


def _configured_predictor(dataset):
    if "ecg_predictors" in app.extensions:
        return app.extensions["ecg_predictors"].get(dataset)
    if dataset == "ptbxl" and os.environ.get("ECG_WORKFLOW_DIR"):
        try:
            return study.workflow_predictor(study.workflow.select("transformer",100))
        except UploadError:
            return None
    path = os.environ.get(f"ECG_{dataset.upper()}_CHECKPOINT")
    if not path:
        if dataset == "ptbxl" and os.environ.get("ECG_STUDY_DIR"):
            try:
                return study.resolve("transformer-100-waveform-42")
            except UploadError:
                return None
        return None
    try:
        return _load_predictor(dataset, path)
    except (ValueError, OSError, RuntimeError, pickle.UnpicklingError, EOFError) as exc:
        app.logger.warning("Checkpoint unavailable dataset=%s error_type=%s", dataset, type(exc).__name__)
        return None


@app.get("/")
def serve_landing():
    benchmarks = {dataset: read_benchmark(dataset) for dataset in DATASETS}
    return render_template("landing.html", benchmarks=benchmarks)


@app.get("/media/ECG_monitor_running_heart_rhythm.mp4")
def serve_hero_video():
    return send_from_directory(FRONTEND, "ECG_monitor_running_heart_rhythm.mp4", mimetype="video/mp4")


@app.get("/features")
def serve_features():
    return render_template("features.html")


@app.get("/dashboard")
def serve_index():
    return render_template("index.html")


@app.get("/mitbih.html")
def serve_mitbih():
    return render_template("mitbih.html", dataset="mitbih", title=DATASETS["mitbih"])


@app.get("/ptbxl.html")
def serve_ptbxl_stacked():
    releases = deployment.releases() if g.account["role"]=="researcher" else {}
    return render_template("ptbxl_stacked.html", dataset="ptbxl", title=DATASETS["ptbxl"],releases=releases)


@app.get("/api/health")
def health():
    ptbxl = _configured_predictor("ptbxl") is not None
    mitbih = _configured_predictor("mitbih") is not None
    return jsonify(
        status="available" if ptbxl or mitbih else "unavailable",
        ptbxl_model_loaded=ptbxl,
        mitbih_model_loaded=mitbih,
        message="Configured research checkpoint available." if ptbxl or mitbih else MODEL_UNAVAILABLE,
    ), 200 if ptbxl or mitbih else 503


@app.get("/api/live")
def liveness():
    return jsonify(status="alive")


@app.get("/api/ready")
def readiness():
    models = {dataset: _configured_predictor(dataset) is not None for dataset in DATASETS}
    required = app.config["ECG_REQUIRED_MODELS"]
    missing = [dataset for dataset in required if not models[dataset]]
    status = "ready" if all(models.values()) else "partial" if any(models.values()) else "unavailable"
    return jsonify(status=status, models=models, required_models=required, missing_required_models=missing), 503 if missing else 200


def _model_description(predictor):
    checkpoint = predictor.checkpoint
    metadata = checkpoint.metadata
    return {
        "checkpoint_sha256": checkpoint.checkpoint_sha256,
        "model_sha256": checkpoint.model_sha256,
        "bundle_version": metadata["bundle_version"],
        "architecture": metadata["architecture"],
        "dataset": metadata["dataset"],
        "task_type": metadata["semantics"]["task"],
        "labels": metadata["labels"],
        "score_link": metadata["semantics"]["link"],
        "preprocessing": predictor.contract,
        "calibration": metadata["calibration"],
        "decision_policy": metadata["decision_thresholds"],
    }


def _request_envelope(dataset=None):
    g.ecg_response = {
        "schema_version": "ecg-response-v1",
        "request_id": uuid4().hex,
        "dataset": dataset,
        "example_id": None,
        "model": None,
        "input": None,
        "quality": {"status": "not_checked"},
    }


@app.errorhandler(AccountStoreUnavailable)
def unavailable_account_store(error):
    if request.path.startswith("/api/"):
        return _error(UploadError("account_store_unavailable","Account service temporarily unavailable.","access_denied",503))
    if request.path in ("/register","/signin"):
        return accounts.form_page(request.path == "/register", "Account service temporarily unavailable.", 503)
    return "Account service temporarily unavailable.", 503


@app.before_request
def enforce_access():
    from time import perf_counter
    g.started_at = perf_counter()
    dataset = (request.view_args or {}).get("dataset")
    _request_envelope(dataset if dataset in DATASETS else None)
    if request.endpoint in ("research.feedback", "research.explanation") or (
            dataset == "ptbxl" and ("candidate" in request.args or "release" in request.args or uses_workflow(dataset))):
        request.max_content_length = 3 * MAX_REQUEST_BYTES
        # Werkzeug retains partial boundaries between 64 KiB decoder reads.
        request.max_form_memory_size = 128 * 1024
        request.max_form_parts = 8
        g.file_limit = NATIVE_FILE_BYTES
    try:
        response = authorize_request()
        if response is not None:
            return response
        if request.endpoint in ("static","serve_hero_video","liveness","readiness","health"):
            return
        account = accounts.identify()
        if request.blueprint in ("accounts","email_access","admin","governance","queue"):
            request.max_content_length = 8192
        if request.endpoint=="help.chat":
            request.max_content_length=2048
        if request.method=="POST" and request.content_length is not None and request.content_length>request.max_content_length:
            return _error(UploadError("request_too_large","Request exceeds the size limit.","invalid_input",413))
        blocked = access.enforce(account)
        if blocked is not None:
            return blocked
        retry = limits.exceeded(account)
        if retry:
            response = _error(UploadError("rate_limit","Request limit reached. Try again later.","access_denied",429))
            response.headers["Retry-After"] = str(retry)
            return response
    except UploadError as exc:
        return _error(exc)


def uses_workflow(dataset):
    selectors = {"workflow","architecture","rate","mode"}
    return bool(selectors.intersection(request.args) or
                (dataset == "ptbxl" and os.environ.get("ECG_WORKFLOW_DIR")))


def selected_workflow(dataset):
    if dataset != "ptbxl":
        raise UploadError("invalid_model","This model workflow requires PTB-XL.")
    for field in ("workflow","architecture","rate","mode","candidate"):
        if len(request.args.getlist(field)) > 1:
            raise UploadError("invalid_selection","Supply each model setting once.")
    if request.args.get("workflow","1") != "1":
        raise UploadError("invalid_selection","Unknown workflow.")
    named = request.args.get("candidate")
    matches = {s.name:s for s in study.workflow.selections(optional=True)}
    if named is not None and named not in matches:
        raise UploadError("invalid_candidate","Unsupported checkpoint for this workflow.")
    expected = matches.get(named)
    try:
        spec = study.workflow.select(request.args.get("architecture",expected.architecture if expected else "transformer"),
                                     int(request.args.get("rate",expected.rate if expected else 100)),
                                     request.args.get("mode",expected.mode if expected else None))
    except ValueError as exc:
        raise UploadError("invalid_selection",str(exc)) from exc
    if g.account["role"]=="patient" and spec!=study.workflow.select(spec.architecture,spec.rate):
        raise UploadError("researcher_required","This optional mode requires a verified researcher.",http_status=403)
    if expected is not None and expected != spec:
        raise UploadError("checkpoint_mismatch","Requested settings disagree with the selected checkpoint.")
    if request.is_json:
        body = json_payload()
        data = body.get("context") if isinstance(body,dict) else None
    else:
        try:
            data = json.loads(request.form["context"],object_pairs_hook=_unique_json_fields) if "context" in request.form else None
        except (ValueError,RecursionError) as exc:
            raise UploadError("invalid_context","Supply a JSON context object.") from exc
    return study.workflow_predictor(spec,data)


def _start_response(dataset):
    if dataset not in DATASETS:
        raise UploadError("unknown_dataset", "Select PTB-XL or MIT-BIH.", "unsupported_input", 404)
    if "release" in request.args:
        if dataset!="ptbxl" or g.account["role"]!="researcher":
            raise UploadError("access_denied","Researcher access required.",http_status=403)
        if len(request.args.getlist("release"))!=1 or set(request.args)!={"release"} or "context" in request.form or request.is_json:
            raise UploadError("invalid_release","Use a single released version and a waveform file.")
        predictor = deployment.released_predictor(request.args["release"])
    elif uses_workflow(dataset):
        predictor = selected_workflow(dataset)
    elif "candidate" in request.args:
        if dataset != "ptbxl" or len(request.args.getlist("candidate")) != 1:
            raise UploadError("invalid_candidate", "Select one PTB-XL checkpoint.")
        try:
            data = json.loads(request.form["context"], object_pairs_hook=_unique_json_fields) if "context" in request.form else None
        except (ValueError, RecursionError) as exc:
            raise UploadError("invalid_context", "Supply a valid context object.") from exc
        predictor = study.resolve(request.args["candidate"], data)
    else:
        predictor = _configured_predictor(dataset)
    if predictor is None:
        raise UploadError("checkpoint_unavailable", MODEL_UNAVAILABLE, "model_unavailable", 503)
    if "release" not in request.args:
        predictor = deployment.selected(predictor,dataset)
    g.ecg_response["model"] = _model_description(predictor)
    if hasattr(predictor, "study"):
        g.ecg_response["model"].update(predictor.study)
    return predictor


def _reply(status, http_status=200, **fields):
    data = {**g.ecg_response, "status": status, **fields}
    if request.endpoint == "predict_ecg" and (g.get("account") or {}).get("role") == "patient":
        data = {key:data[key] for key in ("schema_version","request_id","dataset","example_id","status",
                "error","summary","waveform","input","candidate") if key in data}
    if request.endpoint == "model_contract" and (g.get("account") or {}).get("role") == "patient":
        data["model"] = {"preprocessing": (data.get("model") or {}).get("preprocessing")}
    response = app.response_class(canonical_json(data), status=http_status, mimetype="application/json")
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Request-ID"] = data["request_id"]
    return response


def _error(error):
    response = _reply(error.status, error.http_status, error={"code": error.code, "message": str(error)})
    if error.code == "authentication_required":
        response.headers["WWW-Authenticate"] = 'Basic realm="ECG research", charset="UTF-8"'
    if error.code == "processing_busy":
        response.headers["Retry-After"] = "1"
    return response


def _example_id(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 128 or not value.strip() or not value.isprintable():
        raise WaveformInputError("invalid_example_id")
    return value


def _unique_json_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise UploadError("duplicate_json_fields", "Supply each JSON waveform field once.")
    return fields


def _nonfinite_json_constant(value):
    raise WaveformInputError("nonfinite_signal")


def json_payload():
    if "waveform_json" in g:
        return g.waveform_json
    try:
        payload = json.loads(request.get_data(), object_pairs_hook=_unique_json_fields,
                             parse_constant=_nonfinite_json_constant)
    except (UploadError, WaveformInputError):
        raise
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise UploadError("malformed_json", "Supply a valid JSON waveform object.") from exc
    g.waveform_json = payload
    return payload


def _json_waveform():
    payload = json_payload()
    if isinstance(payload,dict) and uses_workflow((request.view_args or {}).get("dataset")):
        payload = {k:v for k,v in payload.items() if k != "context"}
    if not isinstance(payload, dict) or set(payload) != REQUEST_FIELDS:
        raise UploadError("invalid_json_fields", "Provide samples, sample_rate_hz, channels, units, input_mode and example_id.")
    g.ecg_response["example_id"] = _example_id(payload["example_id"])
    samples = payload["samples"]
    if not isinstance(samples, list) or any(not isinstance(row, list) for row in samples):
        raise WaveformInputError("expected_numeric_time_major_matrix")
    if len(samples) > MAX_SAMPLES or any(len(row) > MAX_LEADS for row in samples):
        raise WaveformInputError("unexpected_waveform_shape")
    if any(type(sample) not in (int, float) for row in samples for sample in row):
        raise WaveformInputError("expected_numeric_time_major_matrix")
    rate = payload["sample_rate_hz"]
    if (type(rate) not in (int, float) or not 0 < rate < math.inf
            or not isinstance(payload["input_mode"], str)):
        raise UploadError("invalid_waveform_metadata", "Supply a numeric sample_rate_hz and a string input_mode.")
    for key, code in (("channels", "expected_named_leads"), ("units", "unsupported_signal_units")):
        values = payload[key]
        if not isinstance(values, list) or len(values) > MAX_LEADS or any(
            not isinstance(value, str) or len(value) > 32 or not value.isprintable() for value in values
        ):
            raise WaveformInputError(code)
    return Waveform(samples, payload["channels"], payload["units"], rate, _input_mode(payload["input_mode"]),
                    {"basis": "declared_sample_rate"}), "json", "numeric_matrix"


def _input_mode(mode):
    if not 1 <= len(mode) <= 64 or not mode.isprintable():
        raise WaveformInputError("unsupported_input_mode")
    return mode


def _uploaded_waveform():
    form = request.form
    format_name = form.get("format")
    if format_name is None:
        raise UploadError("missing_file_format", "Supply the format field in the multipart request.")
    if format_name not in ("csv", "xml"):
        raise UploadError("unsupported_file_format", "Select CSV or ECG Research XML.", "unsupported_input", 415)
    fields = UPLOAD_FIELDS | ({"unit"} if format_name == "csv" else set())
    if ("candidate" in request.args or uses_workflow((request.view_args or {}).get("dataset"))) and "context" in form:
        fields.add("context")
    if set(form) != fields or any(len(form.getlist(key)) != 1 for key in fields):
        raise UploadError("invalid_upload_fields", "Supply exactly one value for each required upload field.")
    g.ecg_response["example_id"] = _example_id(form["example_id"])
    if form["source"] != "research_export":
        raise UploadError("unsupported_source", "Select the research waveform export source.", "unsupported_input", 422)
    files = request.files.getlist("waveform")
    if set(request.files) != {"waveform"} or len(files) != 1 or not files[0].filename:
        raise UploadError("missing_or_ambiguous_file", "Attach exactly one waveform file.")
    rate = sampling_rate(form["sample_rate_hz"], "the upload form")
    waveform = read_upload(files[0].stream, format_name=format_name, rate=rate,
                           mode=_input_mode(form["input_mode"]), unit=form.get("unit"))
    if any(not unit.isprintable() or len(unit) > 32 for unit in waveform.units):
        raise WaveformInputError("unsupported_signal_units")
    return waveform, format_name, form["source"]


def _waveform_error(error):
    code = str(error)
    if code in QUALITY_FAILURES:
        g.ecg_response["quality"].update(status="failed", code=code)
        if g.get("uploaded_wave") is not None and g.account["role"] == "researcher":
            g.ecg_response["receipt"] = reviews.receipt(g.ecg_response, g.uploaded_wave, "poor_signal_quality", {})
        return _error(UploadError(code, INPUT_MESSAGES[code], "poor_signal_quality", 422))
    if code in UNSUPPORTED_WAVEFORMS:
        return _error(UploadError(code, INPUT_MESSAGES[code], "unsupported_input", 422))
    return _error(UploadError(code, INPUT_MESSAGES[code]))


def _decision(result, policy):
    # A checkpoint score threshold alone is insufficient evidence of rejection performance.
    if policy == "max_score":
        return "abstention", {"code": "experimental_rejection_policy", "labels": []}
    if result["decision"] is None:
        return "abstention", {"code": "decision_policy_unavailable", "labels": []}
    if not result["decision"]:
        return "abstention", {"code": "no_labels_met_policy", "labels": []}
    return "classification", {"code": "labels_selected", "labels": result["decision"]}


def _preview(waveform, channels):
    positions = {name.upper(): index for index, name in enumerate(waveform.channels)}
    selected = [(positions[name], UNIT_TO_MV[waveform.units[positions[name]]]) for name in channels]
    return {"channels": channels, "unit": "mV",
            "samples": [[row[index] * scale for index, scale in selected] for row in waveform.samples]}


@app.get("/api/models/<dataset>")
def model_contract(dataset):
    try:
        _start_response(dataset)
        return _reply("model_available")
    except UploadError as exc:
        return _error(exc)
    except Exception as exc:
        return _internal_failure(exc)


def _internal_failure(exc):
    app.logger.error("ECG processing failed for request %s (%s)", g.ecg_response["request_id"], type(exc).__name__)
    return _error(UploadError("processing_failed", "Processing failed. Use the request ID to report the issue.",
                              "internal_processing_failure", 500))


def _score(predictor, prepared, identifier, deadline):
    def predict():
        return predictor.predict_prepared_waveform(prepared, example_id=identifier)
    pool = app.extensions.get("ecg_inference")
    result = pool.predict(predict, deadline) if pool else predict()
    status, decision = _decision(result, predictor.checkpoint.metadata["decision_thresholds"]["method"])
    return status, {"decision": decision, "scores": result["scores"], "lineage": result["lineage"]}


def _comparisons(primary, waveform, prepared, deadline):
    others = []
    for arch in ARCHS:
        active = primary.study.get("workflow")
        rate = int(waveform.sample_rate_hz)
        spec = study.workflow.select(arch,rate) if active else None
        name = spec.name if active else key(arch,rate,"waveform",42)
        if name == primary.study["candidate"]:
            continue
        try:
            if active:
                fields = spec.descriptor()["fields"]
                values = primary.study.get("context") or {}
                predictor = study.workflow_predictor(spec,{f:values.get(f) for f in fields} if fields else None)
            else:
                predictor = study.resolve(name)
        except UploadError as error:
            if error.http_status == 503:
                continue
            raise
        predictor = deployment.selected(predictor,"ptbxl")
        if predictor.contract != primary.contract:
            raise UploadError("incompatible_contract", "Comparison preprocessing differs.")
        description = {**_model_description(predictor), **predictor.study}
        envelope = {**g.ecg_response, "model": description, "request_id": uuid4().hex}
        status, fields = _score(predictor, prepared, envelope["example_id"], deadline)
        token = reviews.receipt(envelope, waveform, status, fields)
        others.append({**envelope, **fields, "status": status, "receipt": token})
    return others


@app.post("/api/predict_ecg_<dataset>")
def predict_ecg(dataset):
    try:
        budget = app.config.get("ECG_PROCESSING_TIMEOUT")
        deadline = monotonic() + budget if budget is not None else None
        if request.content_length is not None and request.content_length > request.max_content_length:
            raise RequestEntityTooLarge()
        predictor = _start_response(dataset)
        if request.is_json:
            waveform, format_name, source = _json_waveform()
        elif request.mimetype == "multipart/form-data":
            waveform, format_name, source = _uploaded_waveform()
            g.uploaded_wave = waveform
        else:
            raise UploadError("unsupported_content_type", "Send application/json or multipart/form-data.",
                              "unsupported_input", 415)
        check_deadline(deadline)
        g.ecg_response["input"] = {
            "format": format_name, "source": source, "sample_count": len(waveform.samples),
            "channels": waveform.channels, "units": waveform.units, "sample_rate_hz": waveform.sample_rate_hz,
            "input_mode": waveform.input_mode, "timing": waveform.timing,
        }
        g.ecg_response["quality"].update(policy="experimental_physical_checks", limits=predictor.contract["quality"])
        if uses_workflow(dataset) and waveform.sample_rate_hz != predictor.contract["sample_rate_hz"]:
            required_rate = predictor.contract["sample_rate_hz"]
            raise UploadError("unexpected_sample_rate", f"Received {waveform.sample_rate_hz} Hz. "
                              f"The selected checkpoint requires native {required_rate} Hz.", "unsupported_input", 422)
        prepared = predictor.prepare_waveform(
            waveform.samples, sample_rate_hz=waveform.sample_rate_hz, channels=waveform.channels,
            units=waveform.units, input_mode=waveform.input_mode,
        )
        channels = predictor.contract["channels"]
        g.ecg_response["input"]["model_channels"] = channels
        g.ecg_response["quality"].update(status="passed")
        identifier = g.ecg_response["example_id"]
        status, fields = _score(predictor, prepared, identifier, deadline)
        if g.account["role"] == "patient":
            summary = accounts.patient_summary(dataset, fields["decision"]["labels"])
            preview = {"waveform": _preview(waveform, channels)} if format_name != "json" else {}
            check_deadline(deadline)
            return _reply(status, summary=summary, candidate=getattr(predictor,"study",{}).get("candidate"), **preview)
        if format_name != "json":
            fields["waveform"] = _preview(waveform, channels)
            fields["receipt"] = reviews.receipt(g.ecg_response, waveform, status, fields)
            if request.args.get("compare") == "1" and hasattr(predictor, "study"):
                fields["comparisons"] = _comparisons(predictor, waveform, prepared, deadline)
        response = _reply(status, **fields)
        check_deadline(deadline)
        return response
    except WaveformInputError as exc:
        return _waveform_error(exc)
    except UploadError as exc:
        return _error(exc)
    except RequestEntityTooLarge:
        if g.get("ecg_file_too_large"):
            return _error(UploadError("file_too_large", "The waveform exceeds the upload limit.", http_status=413))
        return _error(UploadError("request_too_large", "Reduce the request body, waveform file, or multipart fields.", http_status=413))
    except RequestTimeout:
        return _error(UploadError("request_timeout", "The request upload timed out.", "processing_timeout", 408))
    except BadRequest:
        return _error(UploadError("malformed_request", "Check the request body and Content-Type header."))
    except Exception as exc:
        return _internal_failure(exc)


if __name__ == "__main__":
    from api.serve import main
    main()
