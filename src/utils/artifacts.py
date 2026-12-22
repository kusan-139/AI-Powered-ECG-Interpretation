"""Keep research run output away from the historical artifacts."""

from pathlib import Path


LEGACY_MODELS = Path(__file__).resolve().parents[2] / "models"


def create_run_dir(out_dir: str | Path) -> Path:
    path = Path(out_dir).resolve()
    if path.is_relative_to(LEGACY_MODELS):
        raise ValueError("Choose a run directory outside models/, which holds historical artifacts.")
    path.mkdir(parents=True, exist_ok=False)
    return path


def create_historical_run_dir(out_dir: str | Path) -> Path:
    path = create_run_dir(out_dir)
    path.joinpath("README.md").write_text(
        "# Historical protocol\n\n"
        "This run uses the original, uncorrected training protocol. "
        "Its checkpoint and evaluation artifacts are for historical reproduction.\n",
        encoding="utf-8",
    )
    return path
