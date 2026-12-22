"""Inference and prediction lineage for versioned research checkpoints."""

import hashlib

import numpy as np
import torch

from src.data.signal_contract import normalize_waveform, numeric_waveform
from src.models.temporal import RR_FEATURES
from src.utils.provenance import canonical_json


QUALITY_FAILURES = frozenset({
    "implausible_physical_scale", "flat_or_low_variation_lead", "sustained_extreme_plateau",
})
UNSUPPORTED_WAVEFORMS = frozenset({
    "unsupported_input_mode", "unsupported_lead_identity", "missing_or_duplicate_leads",
    "unsupported_signal_units", "unexpected_sample_rate",
})
WAVEFORM_ERRORS = QUALITY_FAILURES | UNSUPPORTED_WAVEFORMS | {
    "expected_named_leads", "invalid_numeric_waveform", "expected_numeric_time_major_matrix",
    "unexpected_waveform_shape", "nonfinite_signal",
}


class WaveformInputError(ValueError):
    """A known contract or quality failure before model execution."""


def _input_digest(waveform):
    array = np.asarray(waveform, dtype="<f4", order="C")
    return hashlib.sha256(canonical_json(list(array.shape)) + array.tobytes()).hexdigest()


class ResearchPredictor:
    def __init__(self, checkpoint):
        run_config = checkpoint.metadata["run_config"]
        if run_config.get("protocol") == "mitbih_imbalance_comparison_v1":
            raise ValueError("MIT-BIH cross-validation checkpoints are restricted to their saved development predictions.")
        self.checkpoint = checkpoint
        self.contract = checkpoint.metadata["preprocessing"]

    def _scores(self, waveforms, *, auxiliary=None):
        array = np.asarray(waveforms, dtype=np.float32)
        shape = (len(self.contract["channels"]), self.contract["window_samples"])
        if array.ndim != 3 or array.shape[1:] != shape or not np.isfinite(array).all():
            raise ValueError(f"Expected a batch of finite, preprocessed waveforms shaped {shape}.")
        if len(array) == 0:
            raise ValueError("Cannot predict an empty waveform batch.")
        model = self.checkpoint.model
        device = next(model.parameters()).device
        with torch.inference_mode():
            inputs = [torch.from_numpy(np.ascontiguousarray(array)).to(device)]
            if auxiliary is not None:
                context = np.asarray(auxiliary, dtype=np.float32)
                if context.shape != (len(array), len(RR_FEATURES)) or not np.isfinite(context).all():
                    raise ValueError("Expected finite prior RR features in checkpoint order.")
                inputs.append(torch.from_numpy(np.ascontiguousarray(context)).to(device))
            logits = model(*inputs)
            if logits.shape != (len(array), len(self.checkpoint.metadata["labels"])) or not torch.isfinite(logits).all():
                raise ValueError("Checkpoint produced invalid logits.")
            policy = self.checkpoint.metadata["calibration"]
            scaled = logits.to(torch.float64) / policy["parameters"].get("temperature", 1.0)
            if self.checkpoint.metadata["semantics"]["link"] == "sigmoid":
                scores = torch.sigmoid(scaled)
            else:
                scores = torch.softmax(scaled, dim=1)
            if not torch.isfinite(scores).all():
                raise ValueError("Checkpoint produced nonfinite scores.")
            return logits.cpu().numpy(), scores.cpu().numpy()

    def _result(self, waveform, logits, scores, example_id, partition):
        metadata = self.checkpoint.metadata
        labels = metadata["labels"]
        thresholds = metadata["decision_thresholds"]
        decision = None
        if thresholds["method"] == "per_label":
            decision = [label for label, score in zip(labels, scores) if score >= thresholds["parameters"][label]]
        elif thresholds["method"] == "argmax":
            decision = [labels[scores.argmax()]]
        elif thresholds["method"] == "max_score":
            index = scores.argmax()
            decision = [labels[index]] if scores[index] >= thresholds["parameters"]["minimum"] else []
        return {
            "lineage": self.checkpoint.prediction_lineage(
                example_id=example_id, partition=partition, input_sha256=_input_digest(waveform),
            ),
            "logits": dict(zip(labels, logits.tolist())),
            "scores": dict(zip(labels, scores.tolist())),
            "calibration_method": metadata["calibration"]["method"],
            "decision": decision,
            "status": "scores_only" if decision is None else "prediction" if decision else "no_label_selected",
        }

    def predict_manifest_batch(self, prepared, partition, indices):
        if self.checkpoint.metadata["dataset"] != prepared.lineage or self.contract != prepared.recipe["preprocessing"]:
            raise ValueError("Checkpoint and prepared examples have different lineage or preprocessing.")
        if partition == "test" and self.checkpoint.metadata["run_config"].get("purpose") in (
            "smoke", "architecture_ablation",
        ):
            raise ValueError("Smoke and architecture-ablation checkpoints are restricted to development.")
        dataset = prepared.partition(partition)
        items = [dataset[i] for i in indices]
        if not items:
            raise ValueError("Select at least one manifest example.")
        inputs, targets, identifiers = zip(*items)
        waveforms = np.stack(inputs)
        logits, scores = self._scores(waveforms)
        return [
            {**self._result(x, z, p, example_id, partition), "target": target.tolist()}
            for x, z, p, example_id, target in zip(waveforms, logits, scores, identifiers, targets)
        ]

    def prepare_waveform(self, waveform, *, sample_rate_hz, channels, units, input_mode):
        if input_mode not in self.checkpoint.metadata["supported_input_modes"]:
            raise WaveformInputError("unsupported_input_mode")
        try:
            raw = numeric_waveform(waveform)
            x = normalize_waveform(raw, channels=channels, units=units, rate=sample_rate_hz,
                                   contract=self.contract, input_mode=input_mode)
        except ValueError as exc:
            if str(exc) in WAVEFORM_ERRORS:
                raise WaveformInputError(str(exc)) from exc
            raise
        raw_contract = {
            "shape": list(raw.shape), "channels": list(channels), "units": list(units),
            "sample_rate_hz": float(sample_rate_hz), "input_mode": input_mode,
        }
        raw_sha256 = hashlib.sha256(canonical_json(raw_contract) + raw.tobytes()).hexdigest()
        return x, raw_sha256

    def predict_prepared_waveform(self, prepared, *, example_id):
        x, raw_sha256 = prepared
        logits, scores = self._scores(x[None, ...])
        result = self._result(x, logits[0], scores[0], example_id, "external")
        result["lineage"]["raw_input_sha256"] = raw_sha256
        return result

    def predict_waveform(self, waveform, *, sample_rate_hz, channels, units, input_mode, example_id):
        if not isinstance(example_id, str) or not example_id.strip():
            raise WaveformInputError("invalid_example_id")
        prepared = self.prepare_waveform(waveform, sample_rate_hz=sample_rate_hz, channels=channels,
                                         units=units, input_mode=input_mode)
        return self.predict_prepared_waveform(prepared, example_id=example_id)
