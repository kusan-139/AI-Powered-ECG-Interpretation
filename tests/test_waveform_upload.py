import io
from uuid import UUID

import numpy as np
import pytest

pytestmark = pytest.mark.usefixtures("researcher_session")
import torch

from api.app import app
from api.waveform_upload import MAX_FILE_BYTES, XML_NAMESPACE
from src.data.signal_contract import LABELS, signal_contract
from src.inference.research import ResearchPredictor
from src.models.checkpoint import LoadedCheckpoint, SEMANTICS


@pytest.fixture
def predictors(monkeypatch):
    class FixedLogits(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.logits = torch.nn.Parameter(torch.tensor([0.0, -2.0, 2.0, -2.0, 2.0]))

        def forward(self, x):
            return self.logits.expand(len(x), -1)

    models = {}
    for dataset in ("mitbih", "ptbxl"):
        contract = signal_contract(dataset, leads=["II"] if dataset == "ptbxl" else None)
        policy = {"method": "none", "parameters": {}, "fit": None}
        if dataset == "ptbxl":
            policy = {"method": "per_label", "parameters": dict.fromkeys(LABELS[dataset], 0.6),
                      "fit": {"partition": "validation"}}
        metadata = {
            "bundle_version": 1, "architecture": "baseline" if dataset == "ptbxl" else "cnn",
            "run_config": {}, "preprocessing": contract, "dataset": {"name": dataset},
            "semantics": SEMANTICS[dataset], "labels": list(LABELS[dataset]),
            "calibration": {"method": "none", "parameters": {}, "fit": None}, "decision_thresholds": policy,
            "supported_input_modes": [contract["input_mode"]],
        }
        models[dataset] = ResearchPredictor(LoadedCheckpoint(FixedLogits(), metadata, "1" * 64, "2" * 64))
    monkeypatch.setattr("api.app._configured_predictor", models.get)
    return models


def waveform(count=200):
    t = np.arange(count)
    return np.column_stack((0.1 * np.cos(t / 13), 0.2 * np.sin(t / 8)))


def upload(client, content, *, dataset="mitbih", format_name="csv", **changes):
    fields = {
        "source": "research_export", "format": format_name, "sample_rate_hz": "360",
        "input_mode": "presegmented_beat", "example_id": "fixture",
    }
    if format_name == "csv":
        fields["unit"] = "mV"
    return client.post(f"/api/predict_ecg_{dataset}", data={
        **fields, **changes, "waveform": (io.BytesIO(content.encode("utf-8")), "fixture.upload"),
    })


def xml_fixture(samples, *, sample_rate=360):
    rows = "".join(f"<e:sample>{v1:.12g} {mlii * 1000:.12g}</e:sample>" for mlii, v1 in samples)
    return (
        f'<e:ecg xmlns:e="{XML_NAMESPACE}" sample_rate_hz="{sample_rate}" input_mode="presegmented_beat">'
        '<e:leads><e:lead name="V1" unit="mV"/><e:lead name="MLII" unit="uV"/></e:leads>'
        f"<e:samples>{rows}</e:samples></e:ecg>"
    )


def envelope(response):
    body = response.json
    assert body["schema_version"] == "ecg-response-v1"
    assert UUID(body["request_id"]).hex == response.headers["X-Request-ID"]
    assert response.headers["Cache-Control"] == "no-store"
    return body


def assert_failure(response, http_status, status, code):
    assert response.status_code == http_status
    body = envelope(response)
    assert body["status"] == status
    assert body["error"]["code"] == code
    assert body["error"]["message"]
    assert not {"scores", "logits", "decision", "waveform"} & body.keys()
    return body


def test_csv_xml_and_json_match_model_inputs_and_report_timing(predictors, monkeypatch):
    client = app.test_client()
    samples = waveform()
    tensors = []
    score = predictors["mitbih"]._scores

    def record_tensor(array):
        tensors.append(array.copy())
        return score(array)

    monkeypatch.setattr(predictors["mitbih"], "_scores", record_tensor)
    csv_text = "time_ms,V1,MLII\n" + "\n".join(
        f"{120 + i * 1000 / 360:.10f},{v1:.12g},{mlii:.12g}" for i, (mlii, v1) in enumerate(samples)
    )
    responses = [
        upload(client, csv_text),
        upload(client, xml_fixture(samples), format_name="xml"),
        client.post("/api/predict_ecg_mitbih", json={
            "samples": samples.tolist(), "channels": ["MLII", "V1"], "units": ["mV", "mV"], "sample_rate_hz": 360,
            "input_mode": "presegmented_beat", "example_id": "fixture",
        }),
    ]
    results = [envelope(response) for response in responses]
    for response, body in zip(responses, results):
        assert response.status_code == 200
        assert body["status"] == "abstention"
        assert body["decision"]["code"] == "decision_policy_unavailable"
        assert body["quality"]["status"] == "passed"
        assert body["quality"]["policy"] == "experimental_physical_checks"
        assert body["model"]["task_type"] == "multiclass"
        assert set(body["scores"]) == set(LABELS["mitbih"])
        assert body["lineage"]["example_id"] == "fixture"
        assert body["input"]["model_channels"] == ["MLII", "V1"]
    assert results[0]["input"]["timing"] == {
        "basis": "validated_time_column", "column": "time_ms", "origin_seconds": 0.12,
    }
    assert results[1]["input"]["timing"]["basis"] == "embedded_sample_rate"
    for result in results[:2]:
        np.testing.assert_allclose(result["waveform"]["samples"], samples, atol=1e-9)
    assert results[0]["scores"] == results[1]["scores"] == results[2]["scores"]
    assert len(tensors) == 3
    for tensor in tensors[:2]:
        np.testing.assert_allclose(tensor, tensors[2], rtol=1e-6, atol=1e-6)


@pytest.mark.parametrize(("text", "status", "code"), [
    ("1,2\n3,4", 400, "invalid_lead_columns"),
    ("MLII,mlii\n1,2", 400, "duplicate_leads"),
    ("MLII,V1\n1,2\n\n3,4", 400, "inconsistent_sample_width"),
    ("MLII,V1\n1,2,3", 400, "inconsistent_sample_width"),
    ("MLII,V1\n1,", 400, "invalid_numeric_cell"),
    ("MLII,V1\n1,text", 400, "invalid_numeric_cell"),
    ("MLII,V1\n1,NaN", 400, "invalid_numeric_cell"),
    ("MLII,V1\n1,1e999", 400, "nonfinite_signal"),
    ('MLII,V1\n1,"2', 400, "malformed_csv"),
    ("time_s,MLII,V1\n0,1,2\n0.003,1,2", 400, "inconsistent_csv_timing"),
    ("time_ms,MLII,V1\n1000,1,2\n1000,1,2", 400, "inconsistent_csv_timing"),
    ("MLII,V1\n", 400, "missing_samples"),
    ("MLII,V1\n1,2", 400, "unexpected_waveform_shape"),
    ("MLII,V1\n" + "1,2\n" * 1001, 413, "too_many_samples"),
    (" " * (MAX_FILE_BYTES + 1), 413, "file_too_large"),
])
def test_csv_rejects_bad_files(predictors, text, status, code):
    assert_failure(upload(app.test_client(), text), status, "invalid_input", code)


@pytest.mark.parametrize(("text", "status", "code"), [
    ("<record><value>3</value></record>", 422, "unsupported_xml_schema"),
    (f'<ecg xmlns="{XML_NAMESPACE}"><value>3</value></ecg>', 400, "invalid_xml_structure"),
    (f'<!DOCTYPE ecg SYSTEM "file:///secret"><ecg xmlns="{XML_NAMESPACE}"/>', 400, "unsafe_xml_construct"),
    ('<!DOCTYPE ecg [<!ENTITY loop "1000">]><ecg>&loop;</ecg>', 400, "unsafe_xml_construct"),
    (f'<?load x?><ecg xmlns="{XML_NAMESPACE}"/>', 400, "unsafe_xml_construct"),
    (f'<ecg xmlns="{XML_NAMESPACE}"><a><b><c/></b></a></ecg>', 400, "xml_resource_limit"),
    (f'<ecg xmlns="{XML_NAMESPACE}">', 400, "malformed_xml"),
    (xml_fixture([[1, 2]], sample_rate=100), 400, "xml_metadata_mismatch"),
    (xml_fixture([[1, 2]]).replace("e:sample>", "e:value>"), 422, "unsupported_xml_schema"),
    (xml_fixture([]), 400, "invalid_sample_count"),
])
def test_xml_schema_timing_and_entity_guards(predictors, text, status, code):
    assert_failure(upload(app.test_client(), text, format_name="xml"), status,
                   "unsupported_input" if status == 422 else "invalid_input", code)


def test_contract_quality_and_model_states(predictors):
    client = app.test_client()
    text = "MLII,V1\n" + "\n".join(f"{a},{b}" for a, b in waveform())
    assert_failure(upload(client, text, source="wearable"), 422, "unsupported_input", "unsupported_source")
    assert_failure(upload(client, text, sample_rate_hz="100"), 422, "unsupported_input", "unexpected_sample_rate")
    assert_failure(upload(client, text, input_mode="continuous_recording"), 422,
                   "unsupported_input", "unsupported_input_mode")
    assert_failure(upload(client, text.replace("V1", "V5")), 422, "unsupported_input", "unsupported_lead_identity")
    flat = upload(client, "MLII,V1\n" + "0,0\n" * 200)
    body = assert_failure(flat, 422, "poor_signal_quality", "flat_or_low_variation_lead")
    assert body["quality"]["status"] == "failed"
    assert body["input"]["sample_count"] == 200
    predictors["mitbih"].checkpoint.model.logits.data.fill_(float("nan"))
    body = assert_failure(upload(client, text), 500, "internal_processing_failure", "processing_failed")
    assert body["quality"]["status"] == "passed"
    predictors.pop("mitbih")
    assert_failure(upload(client, text), 503, "model_unavailable", "checkpoint_unavailable")


def test_multilabel_policy_and_low_scores(predictors):
    client = app.test_client()
    description = envelope(client.get("/api/models/ptbxl"))
    assert description["model"]["architecture"] == "baseline"
    assert description["model"]["bundle_version"] == 1
    assert description["model"]["preprocessing"]["channels"] == ["II"]
    assert description["model"]["labels"] == list(LABELS["ptbxl"])
    csv_text = "II\n" + "\n".join(str(row[0]) for row in waveform(1000))
    metadata = {"dataset": "ptbxl", "sample_rate_hz": "100", "input_mode": "record"}
    result = envelope(upload(client, csv_text, **metadata))
    assert result["status"] == "classification"
    assert result["decision"]["labels"] == ["MI", "STTC"]
    predictors["ptbxl"].checkpoint.model.logits.data.fill_(-10)
    result = envelope(upload(client, csv_text, **metadata))
    assert result["status"] == "abstention"
    assert result["decision"]["code"] == "no_labels_met_policy"
    assert result["scores"]


def test_max_score_rule_stays_experimental(predictors):
    predictors["mitbih"].checkpoint.metadata["decision_thresholds"] = {
        "method": "max_score", "parameters": {"minimum": 0.1}, "fit": {"partition": "validation"},
    }
    result = envelope(upload(app.test_client(), xml_fixture(waveform()), format_name="xml"))
    assert result["status"] == "abstention"
    assert result["decision"] == {"code": "experimental_rejection_policy", "labels": []}
    assert result["scores"]


def test_json_and_multipart_resource_limits_and_malformed_envelopes(predictors):
    client = app.test_client()
    endpoint = "/api/predict_ecg_mitbih"
    assert_failure(client.post(endpoint, data=b" " * (1024 * 1024 + 1), content_type="application/json"),
                   413, "invalid_input", "request_too_large")
    assert_failure(client.post(endpoint, data='{"samples": 1, "samples": 2}', content_type="application/json"),
                   400, "invalid_input", "duplicate_json_fields")
    assert_failure(client.post(endpoint, data=b'{"samples":[', content_type="application/json"),
                   400, "invalid_input", "malformed_json")
    assert_failure(client.post(endpoint, data={"x": "value"}), 415, "unsupported_input", "unsupported_content_type")
    assert_failure(client.post(endpoint, data={}, content_type="multipart/form-data"),
                   400, "invalid_input", "missing_file_format")
    assert_failure(upload(client, xml_fixture(waveform()), format_name="xml", unit="mV"),
                   400, "invalid_input", "invalid_upload_fields")
    assert_failure(upload(client, "MLII,V1\n1,2", format="xlsx"), 415, "unsupported_input", "unsupported_file_format")
    response = client.post(endpoint, data={
        "format": "csv", "source": ["research_export", "other"], "sample_rate_hz": "360",
        "input_mode": "presegmented_beat", "example_id": "fixture", "unit": "mV",
        "waveform": (io.BytesIO(b"MLII,V1\n1,2"), "fixture.csv"),
    })
    assert_failure(response, 413, "invalid_input", "request_too_large")
