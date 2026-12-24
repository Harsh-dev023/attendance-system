"""Downloads two sample photos from OpenCV's own sample data for the real-model tests.

  python scripts/fetch_test_faces.py

They go to backend/tests/fixtures/faces and camera-worker/tests/fixtures/faces
(git-ignored). Tests that need them are skipped when they're missing.
Never use photos of real students or staff for tests without their consent.
"""
import shutil
import ssl
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = ["lena.jpg", "messi5.jpg"]
BASE = "https://raw.githubusercontent.com/opencv/opencv/4.x/samples/data/"


def ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def main():
    first = ROOT / "backend/tests/fixtures/faces"
    first.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        dest = first / name
        if not dest.exists():
            with urllib.request.urlopen(BASE + name, context=ctx(), timeout=60) as r:
                dest.write_bytes(r.read())
            print("downloaded", name)
    other = ROOT / "camera-worker/tests/fixtures/faces"
    other.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        shutil.copy(first / name, other / name)
    print("Test faces ready")


if __name__ == "__main__":
    main()
