from types import SimpleNamespace

import numpy as np
import pytest

pytestmark = pytest.mark.usefixtures("researcher_session")
import torch

from api.app import app
from src.data.signal_contract import MITBIH_LEADS, PTBXL_LEADS, normalize_waveform, signal_contract
from src.inference.research import QUALITY_FAILURES, UNSUPPORTED_WAVEFORMS, ResearchPredictor


def wave(samples, channels):
    t = np.linspace(0, 2 * np.pi, samples, endpoint=False)
    return np.stack([(1 + index / 12) * np.sin(t + index / 5) for index in range(channels)], axis=1)


@pytest.mark.parametrize("method", ["per_channel_zscore", "centered_mv"])
def test_units_and_named_lead_order_are_equivalent(method):
    contract = signal_contract("ptbxl", normalization=method)
    physical = wave(1000, 12)
    kwargs = {"rate": 100, "contract": contract, "input_mode": "record"}
    actual = normalize_waveform(physical, channels=PTBXL_LEADS, units=["mV"] * 12, **kwargs)
    converted = normalize_waveform(physical[:, ::-1] * 1000, channels=PTBXL_LEADS[::-1], units=["uV"] * 12, **kwargs)
    assert actual.dtype == np.float32
    np.testing.assert_allclose(actual, converted, atol=1e-6, rtol=1e-6)
    if method == "centered_mv":
        np.testing.assert_allclose(actual.std(axis=1), physical.std(axis=0), atol=1e-6, rtol=1e-6)


def test_single_lead_selection_uses_the_name():
    contract = signal_contract("ptbxl", leads=["II"], normalization="centered_mv")
    samples = wave(1000, 12)
    common = {"rate": 100, "contract": contract, "input_mode": "record"}
    complete = normalize_waveform(samples, channels=PTBXL_LEADS, units=["mV"] * 12, **common)
    single = normalize_waveform(samples[:, 1:2], channels=["II"], units=["mV"], **common)
    np.testing.assert_array_equal(complete, single)
    with pytest.raises(ValueError, match="missing_or_duplicate_leads"):
        normalize_waveform(samples[:, :1], channels=["I"], units=["mV"], **common)


def test_rejects_invalid_input_before_model_forward(monkeypatch):
    contract = signal_contract("mitbih")
    model = torch.nn.Linear(1, 1)
    monkeypatch.setattr(model, "forward", lambda *args: pytest.fail("invalid input reached model forward"))
    checkpoint = SimpleNamespace(model=model, model_sha256="1" * 64, checkpoint_sha256="2" * 64, metadata={
        "run_config": {}, "preprocessing": contract, "supported_input_modes": ["presegmented_beat"],
        "bundle_version": 1, "architecture": "cnn",
        "dataset": {}, "semantics": {"task": "multiclass", "link": "softmax"}, "labels": ["N", "S", "V", "F", "Q"],
        "calibration": {"method": "none"}, "decision_thresholds": {"method": "none"},
    })
    predictor = ResearchPredictor(checkpoint)
    monkeypatch.setattr("api.app._configured_predictor", lambda dataset: predictor)
    samples = wave(200, 2)
    plateau = samples.copy()
    plateau[:40, 0] = 3
    invalid = [
        ({"samples": np.full((200, 2), np.nan).tolist()}, "nonfinite_signal"),
        ({"samples": np.full((200, 2), np.inf).tolist()}, "nonfinite_signal"),
        ({"samples": (samples * 1e-6).tolist()}, "flat_or_low_variation_lead"),
        ({"samples": (samples * 100).tolist()}, "implausible_physical_scale"),
        ({"samples": plateau.tolist()}, "sustained_extreme_plateau"),
        ({"samples": samples.T.tolist()}, "unexpected_waveform_shape"),
        ({"samples": samples[:-1].tolist()}, "unexpected_waveform_shape"),
        ({"samples": [[True, 1]] * 200}, "expected_numeric_time_major_matrix"),
        ({"samples": [["1", "2"]] * 200}, "expected_numeric_time_major_matrix"),
        ({"sample_rate_hz": 500}, "unexpected_sample_rate"),
        ({"channels": ["MLII", "mlii"]}, "missing_or_duplicate_leads"),
        ({"channels": ["MLII", "V5"]}, "unsupported_lead_identity"),
        ({"channels": ["MLII"], "samples": samples[:, :1].tolist(), "units": ["mV"]}, "missing_or_duplicate_leads"),
        ({"units": ["counts", "mV"]}, "unsupported_signal_units"),
        ({"input_mode": "continuous_recording"}, "unsupported_input_mode"),
    ]
    client = app.test_client()
    payload = {"samples": samples.tolist(), "sample_rate_hz": 360, "channels": list(MITBIH_LEADS),
               "units": ["mV", "mV"], "input_mode": "presegmented_beat", "example_id": "fixture"}
    for updates, error in invalid:
        response = client.post("/api/predict_ecg_mitbih", json={**payload, **updates})
        if error in QUALITY_FAILURES:
            assert response.status_code == 422
            assert response.json["status"] == "poor_signal_quality"
            assert response.json["quality"]["status"] == "failed"
        elif error in UNSUPPORTED_WAVEFORMS:
            assert response.status_code == 422
            assert response.json["status"] == "unsupported_input"
        else:
            assert response.status_code == 400
            assert response.json["status"] == "invalid_input"
        assert response.json["error"]["code"] == error
        assert "scores" not in response.json


def test_full_ptbxl_checkpoint_rejects_one_lead():
    contract = signal_contract("ptbxl")
    with pytest.raises(ValueError, match="missing_or_duplicate_leads"):
        normalize_waveform(wave(1000, 1), channels=["II"], units=["mV"], rate=100,
                           input_mode="record", contract=contract)


@pytest.mark.parametrize(("rate", "count", "reason"), [
    (500, 1000, "unexpected_sample_rate"), (100, 999, "unexpected_waveform_shape"),
    (100, 1001, "unexpected_waveform_shape"),
])
def test_ptbxl_never_resamples_pads_or_crops(rate, count, reason):
    contract = signal_contract("ptbxl", leads=["II"])
    with pytest.raises(ValueError, match=reason):
        normalize_waveform(wave(count, 1), channels=["II"], units=["mV"], rate=rate,
                           input_mode="record", contract=contract)


def test_mitbih_does_not_run_detector_on_continuous_mode():
    predictor = ResearchPredictor(SimpleNamespace(metadata={
        "run_config": {}, "preprocessing": signal_contract("mitbih"), "supported_input_modes": ["presegmented_beat"],
    }))
    with pytest.raises(ValueError, match="unsupported_input_mode"):
        predictor.predict_waveform(wave(200, 2), sample_rate_hz=360, channels=["MLII", "V1"],
                                   units=["mV", "mV"], input_mode="continuous_recording", example_id="synthetic")


def test_nonfinite_model_output_is_rejected(monkeypatch):
    contract = signal_contract("mitbih")
    model = torch.nn.Linear(1, 1)
    monkeypatch.setattr(model, "forward", lambda x: torch.full((len(x), 5), float("nan")))
    predictor = ResearchPredictor(SimpleNamespace(model=model, metadata={
        "run_config": {}, "preprocessing": contract, "labels": ["N", "S", "V", "F", "Q"],
        "supported_input_modes": ["presegmented_beat"],
    }))
    with pytest.raises(ValueError, match="invalid logits"):
        predictor.predict_waveform(wave(200, 2), sample_rate_hz=360, channels=MITBIH_LEADS,
                                   units=["mV", "mV"], input_mode="presegmented_beat", example_id="fixture")


def test_unusual_finite_waveform_below_scale_limit_is_accepted():
    contract = signal_contract("mitbih", normalization="centered_mv")
    samples = wave(200, 2)
    samples[50, 0] = 18
    samples[100, 1] = -20
    transformed = normalize_waveform(samples, channels=MITBIH_LEADS, units=["mV", "mV"], rate=360,
                                     input_mode="presegmented_beat", contract=contract)
    assert np.isfinite(transformed).all()
    assert np.ptp(transformed, axis=1).min() > 18
