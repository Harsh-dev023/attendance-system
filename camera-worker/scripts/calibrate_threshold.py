"""Measures how well faces separate on YOUR photos, and suggests MATCH_THRESHOLD.

  python scripts/calibrate_threshold.py path/to/photos

The folder has one sub-folder per person (at least 2 photos each, ideally 5+):
  photos/asha/1.jpg, photos/asha/2.jpg, photos/ravi/1.jpg, ...

It embeds every photo, compares every pair, and prints:
  - genuine pairs (same person) and impostor pairs (different people)
  - for each threshold: false accepts (wrong person matched) and false rejects
    (right person missed)
  - the lowest threshold whose false-accept rate is at or below --target-far
Use photos taken in the real conditions (same camera, same light) for a useful answer.
"""
from __future__ import annotations

import argparse
import itertools
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from worker.camera.source import read_image  # noqa: E402
from worker.config import Settings  # noqa: E402
from worker.recognition.engine import FaceEngine  # noqa: E402

EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    ap.add_argument("--target-far", type=float, default=0.001, help="acceptable false-accept rate (0.001 = 0.1%%)")
    args = ap.parse_args()
    s = Settings()
    engine = FaceEngine(s.models_dir, preprocess=s.preprocess)

    people: dict[str, list[np.ndarray]] = {}
    for d in sorted(p for p in args.folder.iterdir() if p.is_dir()):
        vecs = []
        for img_path in sorted(f for f in d.iterdir() if f.suffix.lower() in EXT):
            try:
                vecs.append(engine.enrol_image(read_image(img_path))[0])
            except ValueError as e:
                print(f"skip {d.name}/{img_path.name}: {e}")
        if len(vecs) >= 2:
            people[d.name] = vecs
    if len(people) < 2:
        sys.exit("Need at least 2 people with 2+ usable photos each")

    genuine = [float(a @ b) for vs in people.values() for a, b in itertools.combinations(vs, 2)]
    impostor = [float(a @ b) for (_, va), (_, vb) in itertools.combinations(people.items(), 2) for a in va for b in vb]
    g, im = np.array(genuine), np.array(impostor)
    print(f"\n{len(people)} people, {len(g)} genuine pairs, {len(im)} impostor pairs")
    print(f"genuine similarity:  min {g.min():.3f}  median {np.median(g):.3f}")
    print(f"impostor similarity: max {im.max():.3f}  median {np.median(im):.3f}\n")
    print("threshold  false-accept  false-reject")
    suggestion = None
    for t in np.arange(0.20, 0.71, 0.025):
        far, frr = float((im >= t).mean()), float((g < t).mean())
        print(f"  {t:.3f}     {far:7.3%}      {frr:7.3%}")
        if suggestion is None and far <= args.target_far:
            suggestion = (t, far, frr)
    if suggestion:
        t, far, frr = suggestion
        print(f"\nSuggested MATCH_THRESHOLD={t:.3f} (false accepts {far:.3%}, false rejects {frr:.3%} on these photos)")
    if len(im) < 1000:
        print("Note: fewer than 1000 impostor pairs. Add more people for a reliable false-accept estimate.")


if __name__ == "__main__":
    main()
