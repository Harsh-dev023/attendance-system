"""Command line for the camera worker.

  python -m worker download-models
  python -m worker cameras                                  # list webcams
  python -m worker cameras --test "rtsp://user:pass@192.168.1.64:554/Streaming/Channels/101"
  python -m worker enroll --name "Asha Rao" --id EMP001 --consent-by "Parent: R. Rao" --images photos/asha/
  python -m worker enroll --name "Asha Rao" --id EMP001 --consent-by self --capture
  python -m worker run --source 0 --display
  python -m worker run --preset hikvision --host 192.168.1.64 --user admin --password ... --channel 1
  python -m worker people
"""
from __future__ import annotations

import argparse
import getpass
import json
import logging
import os
import sys
from pathlib import Path

import cv2

from .camera.presets import PRESETS, build_url
from .camera.source import describe_source, probe_stream, probe_webcams, read_image, redact
from .config import Settings
from .recognition.models import ensure_models
from .sinks import ApiSink, LocalSink

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def make_sink(s: Settings):
    if s.mode == "api":
        return ApiSink(s.api_url, s.api_key, s.camera_name, redact(describe_source(s.source)), s.data_dir)
    if s.mode == "local":
        return LocalSink(s.data_dir, s.camera_name, s.cooldown_minutes)
    sys.exit(f"Unknown mode '{s.mode}': use 'local' or 'api'")


def collect_images(path: Path) -> list[Path]:
    if not path.exists():
        sys.exit(f"Not found: {path}")
    if path.is_file():
        return [path]
    return sorted(p for p in path.iterdir() if p.suffix.lower() in IMAGE_EXT)


def cmd_cameras(s: Settings, args) -> None:
    if args.test:
        print(f"Testing {redact(args.test)} ...")
        print(json.dumps(probe_stream(args.test), indent=2))
        return
    found = probe_webcams()
    if not found:
        print("No webcams found. On macOS, allow camera access for your terminal in System Settings > Privacy.")
    for c in found:
        print(f"  --source {c['index']}   {c['resolution']}" + (f" @ {c['fps']} fps" if c["fps"] else ""))
    print("\nIP cameras: python -m worker cameras --test <rtsp url>, or use --preset (see --help).")


def cmd_enroll(s: Settings, args) -> None:
    from .recognition.engine import FaceEngine
    from .runner import capture_samples

    if not args.consent_by:
        sys.exit("Record who gave consent with --consent-by (\"self\", or the parent/guardian's name).")
    if args.capture:
        samples = capture_samples(s, count=args.samples, display=not args.no_display)
        if not samples:
            sys.exit("No samples captured")
        embeddings = [e for e, _ in samples]
        frames = [(f"capture_{i}.jpg", cv2.imencode(".jpg", f)[1].tobytes()) for i, (_, f) in enumerate(samples)]
    else:
        if not args.images:
            sys.exit("Give --images <file or folder> or --capture")
        paths = collect_images(Path(args.images))
        if not paths:
            sys.exit(f"No images found in {args.images}")
        frames = [(p.name, p.read_bytes()) for p in paths]
        embeddings = []
        if s.mode == "local":
            engine = FaceEngine(s.models_dir, preprocess=s.preprocess)
            for p in paths:
                try:
                    embeddings.append(engine.enrol_image(read_image(p))[0])
                except ValueError as e:
                    print(f"  skipped {p.name}: {e}")
            if not embeddings:
                sys.exit("None of the photos passed the quality checks")

    if s.mode == "api":
        sink = make_sink(s)
        try:
            result = sink.enroll(args.name, args.id, frames, args.department, args.consent_by)
        finally:
            sink.close()
        print(f"Enrolled {result['name']} in the backend with {result['faces_added']} photo(s)")
        for msg in result.get("errors", []) + result.get("warnings", []):
            print(f"  {msg}")
        return

    sink: LocalSink = make_sink(s)
    gallery = sink.load_gallery()
    for emb in embeddings:
        other = gallery.best(emb, exclude=args.id)
        if other and other.similarity >= s.match_threshold:
            print(f"  warning: this face looks like {other.name} ({other.similarity:.2f})")
        gallery.add(args.id, args.name, emb)
    gallery.save(sink.gallery_path)
    consent_log = s.data_dir / "consent.csv"
    new = not consent_log.exists()
    with consent_log.open("a") as f:
        if new:
            f.write("person_id,name,consent_by\n")
        f.write(f"{args.id},{args.name},{args.consent_by}\n")
    print(f"Enrolled {args.name} ({args.id}) with {len(embeddings)} face sample(s) -> {sink.gallery_path}")


def cmd_run(s: Settings, args) -> None:
    from .runner import run

    sink = make_sink(s)
    try:
        stats = run(s, sink, display=args.display, max_frames=args.max_frames)
    except FileNotFoundError as e:  # missing video file or models: a message, not a traceback
        sys.exit(str(e))
    finally:
        pending = sink.pending()
        sink.close()
    t = stats["timings"]
    print(f"\nProcessed {stats['processed']} of {stats['frames']} frames: {stats['checked_in']} attendance event(s), "
          f"{stats['unknown']} unknown face(s)")
    print(f"Detection {t['detect_ms']} ms/frame, embedding {t['embed_ms']} ms/face, {t['processed_fps']} frames/s")
    if s.mode == "local":
        print(f"Attendance log: {s.data_dir / 'attendance.csv'}")
    elif pending:
        print(f"{pending} event(s) are still queued on disk and will be sent on the next run")


def main(argv: list[str] | None = None) -> None:
    # Shared flags work both before and after the command (worker --source 0 run / worker run --source 0).
    common = argparse.ArgumentParser(add_help=False, argument_default=argparse.SUPPRESS)
    common.add_argument("--mode", choices=["local", "api"], help="local (CSV) or api (send to backend)")
    common.add_argument("--source", help="webcam index, RTSP/HTTP URL, or video file")
    common.add_argument("--camera-name")
    common.add_argument("--api-url")
    common.add_argument("--preset", choices=sorted(PRESETS), help="build an RTSP URL for a camera brand")
    common.add_argument("--host", help="camera or NVR IP address (with --preset)")
    common.add_argument("--user", help="camera user name (with --preset)")
    common.add_argument("--password", help="camera password (with --preset); asked for if omitted")
    common.add_argument("--channel", type=int, help="camera/NVR channel (with --preset, default 1)")
    common.add_argument("--stream", choices=["main", "sub"], help="main or sub stream (with --preset)")
    common.add_argument("-v", "--verbose", action="store_true")

    p = argparse.ArgumentParser(prog="worker", description="Face-recognition attendance camera worker",
                                parents=[common])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("download-models", parents=[common], help="fetch the face detection/recognition models")
    c = sub.add_parser("cameras", parents=[common], help="list webcams, or test an RTSP/HTTP address")
    c.add_argument("--test", help="a stream URL to test")

    e = sub.add_parser("enroll", parents=[common], help="register a person's face")
    e.add_argument("--name", required=True)
    e.add_argument("--id", required=True, help="employee or student ID")
    e.add_argument("--department")
    e.add_argument("--consent-by", help='who gave consent: "self", or the parent/guardian\'s name')
    e.add_argument("--images", help="a photo, or a folder of photos of this one person")
    e.add_argument("--capture", action="store_true", help="guided capture from the camera")
    e.add_argument("--samples", type=int, default=5)
    e.add_argument("--no-display", action="store_true")

    r = sub.add_parser("run", parents=[common], help="start taking attendance")
    r.add_argument("--display", action="store_true", help="show a preview window with labels")
    r.add_argument("--max-frames", type=int, help="stop after N frames (for testing)")

    sub.add_parser("people", parents=[common], help="list people enrolled locally")
    rm = sub.add_parser("remove", parents=[common], help="remove a person enrolled locally")
    rm.add_argument("--id", required=True)

    args = p.parse_args(argv)
    for name in ("mode", "source", "camera_name", "api_url", "verbose", "preset", "host", "user", "password",
                 "channel", "stream"):
        if not hasattr(args, name):
            setattr(args, name, None)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    s = Settings()
    for attr in ("mode", "source", "camera_name", "api_url"):
        if getattr(args, attr):
            setattr(s, attr, getattr(args, attr))
    if args.preset:
        if not args.host:
            sys.exit("--preset needs --host")
        password = args.password
        if args.user and password is None:
            password = os.environ.get("CAMERA_PASSWORD") or getpass.getpass("Camera password: ")
        s.source = build_url(args.preset, args.host, args.user, password, args.channel or 1, args.stream or "main")
        print(f"Camera address: {redact(s.source)}")

    if args.cmd == "download-models":
        det, rec = ensure_models(s.models_dir)
        print(f"Models ready:\n  {det}\n  {rec}")
    elif args.cmd == "cameras":
        if args.preset and not args.test:
            args.test = s.source
        cmd_cameras(s, args)
    elif args.cmd == "enroll":
        cmd_enroll(s, args)
    elif args.cmd == "run":
        cmd_run(s, args)
    elif args.cmd in ("people", "remove"):
        if s.mode != "local":
            sys.exit("In api mode, manage people in the dashboard")
        sink = LocalSink(s.data_dir, s.camera_name, 0)
        g = sink.load_gallery()
        if args.cmd == "remove":
            n = g.remove(args.id)
            g.save(sink.gallery_path)
            print(f"Removed {n} face sample(s) for {args.id}" if n else f"No one with ID {args.id}")
            return
        if not g.people:
            print("No one enrolled yet")
        for pid, name in sorted(g.people.items()):
            print(f"{pid}\t{name}")


if __name__ == "__main__":
    main()
