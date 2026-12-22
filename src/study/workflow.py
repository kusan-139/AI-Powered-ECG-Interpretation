"""Input contracts and checkpoint loading for the selected native-rate PTB-XL workflow."""
from dataclasses import dataclass
from pathlib import Path
import math

import torch
from torch import nn

from src.study import context, models
from src.study.paired import LABELS5, contract

ROOT = Path("runs/ptbxl/workflow-v1")
DEFAULTS = {
    ("transformer", 100): "weight", ("transformer", 500): "waveform",
    ("bilstm", 100): "waveform", ("bilstm", 500): "waveform",
    ("resnet1d", 100): "waveform", ("resnet1d", 500): "both",
}
OPTIONAL = {("bilstm", 500): "weight"}
FIELDS = {"waveform": (), "weight": ("age", "sex", "weight"), "both": ("age", "sex", "height", "weight")}
ENCODING = "age_z,90+,age_unknown,male,female,sex_unknown,height_z,height_missing,height_estimated,weight_z,weight_missing,weight_estimated"


@dataclass(frozen=True)
class Selection:
    architecture: str
    rate: int
    mode: str

    @property
    def config(self):
        return self.architecture, self.rate, self.mode

    @property
    def name(self):
        return models.key(*self.config, 42)

    def descriptor(self):
        return dict(version=1, architecture=self.architecture, rate=self.rate, mode=self.mode,
                    fields=list(FIELDS[self.mode]), missing="encoded_unknown" if FIELDS[self.mode] else "none",
                    encoded_fields=ENCODING.split(",") if FIELDS[self.mode] else [])


def select(architecture, rate, mode=None):
    pair = (architecture, rate)
    if pair not in DEFAULTS:
        raise ValueError("Choose transformer, bilstm or resnet1d at native 100 or 500 Hz.")
    if mode is None:
        mode = DEFAULTS[pair]
    if mode != DEFAULTS[pair] and mode != OPTIONAL.get(pair):
        raise ValueError(f"Unsupported metadata mode {mode} for {architecture} at {rate} Hz.")
    return Selection(architecture, rate, mode)


def selections(optional=False):
    result = [select(*pair) for pair in DEFAULTS]
    if optional:
        result.extend(select(*pair,mode) for pair,mode in OPTIONAL.items())
    return result


def build_model(selection):
    arch, rate, mode = selection.config
    if selection.config in models.CONFIGS:
        return models.Classifier(arch, rate, mode)
    # The frozen research implementation restricts constructor combinations.
    # Keep its native backbone and forward path, adding its trained fusion head layout.
    model = models.Classifier(arch, rate, "waveform")
    width = model.head.in_features
    model.mode = mode
    model.context = nn.Sequential(nn.Linear(12,12), nn.GELU(), nn.Linear(12,8), nn.GELU())
    model.head = nn.Linear(width+8, len(LABELS5))
    return model


def validate(meta, expected=None):
    selection = select(*meta["config"])
    if expected is not None and expected != selection:
        raise ValueError("Requested architecture, native rate or metadata mode differs from checkpoint.")
    if (meta.get("workflow") != selection.descriptor() or meta["seed"] != 42
            or meta["preprocessing"] != contract(selection.rate) or meta["labels"] != LABELS5
            or not math.isfinite(meta["temperature"]) or meta["temperature"] <= 0
            or set(meta["thresholds"]) != set(LABELS5)
            or not all(0 <= t <= 1 for t in meta["thresholds"].values())):
        raise ValueError("Incompatible workflow checkpoint or label policy.")
    schema = meta["metadata_schema"]
    if selection.mode == "waveform":
        if schema is not None:
            raise ValueError("Unexpected metadata preprocessing in ECG-only checkpoint.")
    else:
        if (not isinstance(schema,dict) or schema.get("encoding") != ENCODING
                or schema.get("age_90plus") != 300 or schema.get("units") != context.UNITS):
            raise ValueError("Unsupported metadata encoding or missing-value policy.")
        for field in ("age","height","weight"):
            mean, scale = schema["stats"][field]
            if not (math.isfinite(mean) and math.isfinite(scale) and scale > 0):
                raise ValueError("Invalid fitted metadata scaling.")
    return selection


def load_checkpoint(path, expected=None):
    data = torch.load(path, map_location="cpu", weights_only=True)
    meta = data["metadata"]
    selection = validate(meta, expected)
    model = build_model(selection)
    model.load_state_dict(data["weights"], strict=True)
    return model.eval(), meta


def encode(meta, data):
    fields = meta["workflow"]["fields"]
    if not fields:
        if data is not None:
            raise ValueError("This ECG-only checkpoint accepts no patient context.")
        return None,None
    if data is None:
        data = {}
    if not isinstance(data,dict) or set(data)-set(fields):
        raise ValueError("Allowed patient context fields are " + ", ".join(fields) + ".")
    values = context.supplied(data)
    ordered = {f:values[f] for f in fields}
    tensor = context.encode(values, meta["metadata_schema"],meta["workflow"]["mode"])
    return ordered, torch.from_numpy(tensor)[None]
