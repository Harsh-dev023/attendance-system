"""Downloads the two small ONNX models from the official OpenCV model zoo."""
from __future__ import annotations

import logging
import shutil
import ssl
import urllib.request
from pathlib import Path

log = logging.getLogger(__name__)

DETECTOR_FILE = "face_detection_yunet_2023mar.onnx"
RECOGNIZER_FILE = "face_recognition_sface_2021dec.onnx"

_BASES = [
    "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models",
    "https://github.com/opencv/opencv_zoo/raw/main/models",
]
_PATHS = {
    DETECTOR_FILE: f"face_detection_yunet/{DETECTOR_FILE}",
    RECOGNIZER_FILE: f"face_recognition_sface/{RECOGNIZER_FILE}",
}


def _ssl_context() -> ssl.SSLContext:
    # python.org builds on macOS ship without root certificates; certifi fixes that.
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _fetch(url: str, dest: Path) -> None:
    with urllib.request.urlopen(url, context=_ssl_context(), timeout=60) as r, dest.open("wb") as f:
        shutil.copyfileobj(r, f)


def ensure_models(models_dir: Path) -> tuple[Path, Path]:
    models_dir.mkdir(parents=True, exist_ok=True)
    for name, rel in _PATHS.items():
        dest = models_dir / name
        if dest.exists() and dest.stat().st_size > 100_000:
            continue
        last_err: Exception | None = None
        for base in _BASES:
            url = f"{base}/{rel}"
            try:
                log.info("Downloading %s", url)
                tmp = dest.with_suffix(".part")
                _fetch(url, tmp)
                if tmp.stat().st_size < 100_000:  # got a Git LFS pointer, not the model
                    tmp.unlink()
                    raise ValueError("downloaded file is too small")
                tmp.rename(dest)
                break
            except Exception as e:  # try the next mirror
                last_err = e
        else:
            raise RuntimeError(f"Could not download {name}: {last_err}")
    return models_dir / DETECTOR_FILE, models_dir / RECOGNIZER_FILE
