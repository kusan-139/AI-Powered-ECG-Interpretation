from types import SimpleNamespace

import pytest
import torch

from src.models.mitbih_model import MITBIHBeatModel
from src.models.temporal import RRContextMITBIHModel, TerminalStatePTBXLModel, bidirectional_terminal_states
from src.inference.research import ResearchPredictor
from src.training.compare_architectures import prior_rr_context


def test_terminal_bilstm_head_uses_last_forward_and_first_reverse():
    torch.manual_seed(12)
    model = TerminalStatePTBXLModel(2, 5, lstm_hidden=8, lstm_layers=2).eval()
    traces = {}

    def capture_lstm(module, inputs, output):
        traces["sequence"], (traces["hidden"], _) = output

    def capture_head(module, inputs):
        traces["head"] = inputs[0]

    model.lstm.register_forward_hook(capture_lstm)
    model.fc.register_forward_pre_hook(capture_head)
    with torch.no_grad():
        model(torch.randn(3, 2, 100))
    output, hidden, head = traces["sequence"], traces["hidden"], traces["head"]
    torch.testing.assert_close(head, bidirectional_terminal_states(hidden))
    torch.testing.assert_close(head[:, :8], output[:, -1, :8])
    torch.testing.assert_close(head[:, 8:], output[:, 0, 8:])
    assert not torch.allclose(head[:, 8:], output[:, -1, 8:])


def test_rr_arm_preserves_beat_initialization_and_can_use_context():
    torch.manual_seed(2)
    baseline = MITBIHBeatModel(5).eval()
    torch.manual_seed(2)
    context = RRContextMITBIHModel(5).eval()
    waveform = torch.randn(3, 2, 200)
    rr = torch.tensor([[0.0, 0.0, 0, 0], [0.7, 0.0, 1, 0], [0.7, 0.9, 1, 1]])
    torch.testing.assert_close(context(waveform, rr), baseline(waveform))
    context(waveform, rr).sum().backward()
    assert (context.fc.weight.grad[:, -4:].abs() > 0).all()


def test_rr_context_uses_only_prior_centers_in_the_same_record_and_partition():
    def beat(identifier, partition, recording, center, label="N"):
        return {"example_id": identifier, "partition": partition, "recording_id": recording,
                "source_center": center, "mapped_class": label}

    first, middle, later, future, mark, other = (
        beat("a", "train", "100", 0), beat("b", "train", "100", 180),
        beat("c", "train", "100", 540), beat("d", "train", "100", 720),
        beat("noise", "train", "100", 360, None), beat("e", "validation", "101", 180),
    )
    prepared = SimpleNamespace(recipe={"preprocessing": {"sample_rate_hz": 360}}, by_id={
        row["example_id"]: row for row in (later, future, first, other, mark, middle)
    })
    rows = {"train": [first, later], "validation": [other]}
    assert prior_rr_context(prepared, rows) == {
        "a": [0, 0, 0, 0], "c": [1, 0.5, 1, 1], "e": [0, 0, 0, 0],
    }
    future["source_center"] = 900
    assert prior_rr_context(prepared, rows)["c"] == [1, 0.5, 1, 1]
    other["recording_id"] = "100"
    with pytest.raises(ValueError, match="disjoint"):
        prior_rr_context(prepared, rows)


@pytest.mark.parametrize("purpose", ["smoke", "architecture_ablation"])
def test_development_checkpoints_cannot_score_final_test_partition(purpose):
    prepared = SimpleNamespace(lineage={"name": "mitbih"}, recipe={"preprocessing": {}})
    predictor = ResearchPredictor(SimpleNamespace(metadata={
        "dataset": prepared.lineage, "preprocessing": {}, "run_config": {"purpose": purpose},
    }))
    with pytest.raises(ValueError, match="restricted to development"):
        predictor.predict_manifest_batch(prepared, "test", [0])
