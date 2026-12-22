"""Load the current versioned ECG inference contract."""

from src.inference.research import ResearchPredictor
from src.models.checkpoint import load_checkpoint


def load_predictor(checkpoint_path, *, device="cpu", dataset=None):
    checkpoint = load_checkpoint(checkpoint_path, device=device)
    if dataset is not None and checkpoint.metadata["dataset"]["name"] != dataset:
        raise ValueError("Checkpoint dataset does not match the requested model.")
    if (checkpoint.metadata["run_config"].get("purpose") in ("smoke", "architecture_ablation", "site_holdout_development_only")
            or checkpoint.metadata["architecture"] == "cnn_rr"):
        raise ValueError("Smoke and development-experiment checkpoints are restricted to development.")
    return ResearchPredictor(checkpoint)
