"""Waveform contracts shared by dataset preparation and checkpoint inference."""

import numpy as np


PTBXL_LEADS = ("I", "II", "III", "AVR", "AVL", "AVF", "V1", "V2", "V3", "V4", "V5", "V6")
MITBIH_LEADS = ("MLII", "V1")
LABELS = {"ptbxl": ("CD", "HYP", "MI", "NORM", "STTC"), "mitbih": ("N", "S", "V", "F", "Q")}
DATASET_VERSIONS = {"ptbxl": "1.0.3", "mitbih": "1.0.0"}
PREPROCESSING_VERSION = "physical-ecg-v2"
NORMALIZATIONS = ("per_channel_zscore", "centered_mv")
UNIT_TO_MV = {"V": 1000.0, "mV": 1.0, "uV": 0.001, "µV": 0.001, "μV": 0.001}
QUALITY = {
    "minimum_std_mv": 0.005, "maximum_abs_mv": 50.0,
    "extreme_plateau_seconds": 0.10, "plateau_tolerance_mv": 1e-9,
}


def digital_to_physical(digital, *, baseline, gain, missing_code):
    gain = np.asarray(gain)
    baseline = np.asarray(baseline)
    if not np.isfinite(gain).all() or (gain <= 0).any() or not np.isfinite(baseline).all():
        raise ValueError("invalid_wfdb_scaling")
    physical = (digital.astype(np.float64) - baseline) / gain
    physical[digital == missing_code] = np.nan
    return physical


def signal_contract(dataset: str, *, window_samples: int = 200, leads=None,
                    normalization="per_channel_zscore") -> dict:
    if normalization not in NORMALIZATIONS:
        raise ValueError("Unsupported ECG normalization.")
    if dataset == "ptbxl":
        supported = PTBXL_LEADS
        channels = tuple(name.upper() for name in leads) if leads is not None else supported
        if not channels or len(set(channels)) != len(channels) or set(channels) - set(supported):
            raise ValueError("Select unique PTB-XL lead names from the supported 12 leads.")
        rate, samples, mode, boundary = 100, 1000, "record", "require_exact_record"
    elif dataset == "mitbih":
        if type(window_samples) is not int or window_samples not in (200, 256):
            raise ValueError("MIT-BIH supports explicit 200- or 256-sample beat windows.")
        supported = channels = MITBIH_LEADS
        if leads is not None and tuple(leads) != channels:
            raise ValueError("MIT-BIH requires MLII and V1 in model channel order.")
        rate, samples, mode, boundary = 360, window_samples, "presegmented_beat", "exclude_incomplete_window"
    else:
        raise ValueError(f"Unknown dataset: {dataset}")
    return {
        "version": PREPROCESSING_VERSION,
        "channels": list(channels),
        "supported_source_leads": list(supported),
        "units": ["mV"] * len(channels),
        "sample_rate_hz": rate,
        "window_samples": samples,
        "duration_seconds": samples / rate,
        "input_mode": mode,
        "boundary_policy": boundary,
        "resampling": "none_native_rate",
        "length_policy": {"crop": False, "pad": False, "padding_mask": False},
        "quality": QUALITY.copy(),
        "normalization": {"method": normalization},
    }


def validate_signal_contract(dataset: str, contract: dict) -> None:
    if not isinstance(contract, dict) or contract.get("version") != PREPROCESSING_VERSION:
        raise ValueError("Unsupported or missing preprocessing version. Retrain for the current ECG contract.")
    normalization = contract.get("normalization")
    if not isinstance(normalization, dict):
        raise ValueError("Unsupported or missing normalization.")
    expected = signal_contract(dataset, window_samples=contract.get("window_samples"), leads=contract.get("channels"),
                               normalization=normalization.get("method"))
    if contract != expected:
        raise ValueError("Preprocessing contract does not match the implemented channel, units, rate, or window policy.")


def numeric_waveform(samples):
    """Require a time-major matrix of real numeric values."""
    try:
        array = np.asarray(samples)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError("invalid_numeric_waveform") from exc
    if array.ndim != 2 or array.dtype.kind not in "iuf":
        raise ValueError("expected_numeric_time_major_matrix")
    return np.asarray(array, dtype="<f8", order="C")


def _has_extreme_plateau(array, samples, tolerance):
    if samples > len(array):
        return False
    for channel in array.T:
        for extreme in (channel.min(), channel.max()):
            at_extreme = np.abs(channel - extreme) <= tolerance
            if np.count_nonzero(at_extreme) >= samples:
                edges = np.flatnonzero(np.diff(at_extreme, prepend=False, append=False))
                if np.any(edges[1::2] - edges[::2] >= samples):
                    return True
    return False


def normalize_waveform(samples, *, channels, units, rate, contract: dict, input_mode: str) -> np.ndarray:
    """Validate physical ECG data and return a model-ordered float32 tensor."""
    if input_mode != contract["input_mode"]:
        raise ValueError("unsupported_input_mode")
    if not isinstance(channels, (list, tuple)) or any(not isinstance(name, str) for name in channels):
        raise ValueError("expected_named_leads")
    names = [name.upper() for name in channels]
    required = contract["channels"]
    if set(names) - set(contract["supported_source_leads"]):
        raise ValueError("unsupported_lead_identity")
    if len(names) != len(set(names)) or not set(required).issubset(names):
        raise ValueError("missing_or_duplicate_leads")
    positions = [names.index(name) for name in required]
    if not isinstance(units, (list, tuple)) or len(units) != len(names) or any(
        not isinstance(unit, str) or unit not in UNIT_TO_MV for unit in units
    ):
        raise ValueError("unsupported_signal_units")
    if isinstance(rate, (bool, np.bool_)) or not isinstance(rate, (int, float, np.integer, np.floating)) or rate != contract["sample_rate_hz"]:
        raise ValueError("unexpected_sample_rate")
    array = numeric_waveform(samples)
    if array.shape != (contract["window_samples"], len(names)):
        raise ValueError("unexpected_waveform_shape")
    if not np.isfinite(array).all():
        raise ValueError("nonfinite_signal")
    quality = contract["quality"]
    scales = np.array([UNIT_TO_MV[unit] for unit in units])
    if (np.abs(array) > quality["maximum_abs_mv"] / scales).any():
        raise ValueError("implausible_physical_scale")
    array = array[:, positions] * scales[positions]
    std = array.std(axis=0)
    if (std < quality["minimum_std_mv"]).any():
        raise ValueError("flat_or_low_variation_lead")
    if _has_extreme_plateau(array, int(np.ceil(quality["extreme_plateau_seconds"] * rate)),
                            quality["plateau_tolerance_mv"]):
        raise ValueError("sustained_extreme_plateau")
    centered = array - array.mean(axis=0)
    if contract["normalization"]["method"] == "per_channel_zscore":
        centered /= std
    result = np.ascontiguousarray(centered.T, dtype=np.float32)
    if not np.isfinite(result).all():
        raise ValueError("nonfinite_tensor")
    return result
