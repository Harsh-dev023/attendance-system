"""Follows faces between frames so one person in view gives one attendance event.

Each track collects per-frame recognition votes. It is confirmed as a person only
after `confirm_frames` votes for that person, and only if that person has most of
the votes, which filters out the occasional single-frame mismatch. The reported
similarity is the median of the winning votes, so one lucky frame can't carry a match.
Once a track is confirmed it no longer needs embedding, which saves CPU.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from statistics import median

UNKNOWN = "__unknown__"
Box = tuple[int, int, int, int]


def iou(a: Box, b: Box) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x1, y1 = max(ax, bx), max(ay, by)
    x2, y2 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


@dataclass
class Track:
    track_id: int
    box: Box
    last_frame: int
    votes: Counter = field(default_factory=Counter)
    sims: dict[str, list[float]] = field(default_factory=dict)
    names: dict[str, str] = field(default_factory=dict)
    identity: str | None = None  # person_id once confirmed, or UNKNOWN
    reported: bool = False

    @property
    def label(self) -> str:
        if self.identity is None:
            return "..."
        if self.identity == UNKNOWN:
            return "Unknown"
        return self.names.get(self.identity, self.identity)

    @property
    def needs_embedding(self) -> bool:
        return not self.reported


@dataclass
class Confirmed:
    track_id: int
    person_id: str | None  # None means an unknown face
    name: str | None
    similarity: float
    box: Box


class FaceTracker:
    def __init__(self, confirm_frames: int = 3, iou_threshold: float = 0.3, max_missing: int = 15,
                 min_share: float = 0.6):
        self.confirm_frames = max(1, confirm_frames)
        self.iou_threshold = iou_threshold
        self.max_missing = max_missing
        self.min_share = min_share
        self.tracks: dict[int, Track] = {}
        self._next_id = 1
        self.frame_no = 0

    def associate(self, boxes: list[Box]) -> list[Track]:
        """Starts a new frame: matches each box to an existing track (greedy IoU) or opens one."""
        self.frame_no += 1
        unmatched = set(self.tracks)
        out = []
        for box in boxes:
            best_id, best_iou = None, self.iou_threshold
            for tid in unmatched:
                score = iou(self.tracks[tid].box, box)
                if score >= best_iou:
                    best_id, best_iou = tid, score
            if best_id is None:
                track = Track(track_id=self._next_id, box=box, last_frame=self.frame_no)
                self.tracks[track.track_id] = track
                self._next_id += 1
            else:
                track = self.tracks[best_id]
                unmatched.discard(best_id)
                track.box, track.last_frame = box, self.frame_no
            out.append(track)
        for tid in list(self.tracks):
            if self.frame_no - self.tracks[tid].last_frame > self.max_missing:
                del self.tracks[tid]
        return out

    def observe(self, track: Track, person_id: str | None, name: str | None, sim: float) -> Confirmed | None:
        """Adds one recognition vote. Returns a Confirmed the first time the track is decided."""
        if track.reported:
            return None
        key = person_id or UNKNOWN
        track.votes[key] += 1
        track.sims.setdefault(key, []).append(sim)
        if person_id and name:
            track.names[person_id] = name
        winner, count = track.votes.most_common(1)[0]
        total = sum(track.votes.values())
        if count < self.confirm_frames or count / total < self.min_share:
            return None
        track.identity, track.reported = winner, True
        return Confirmed(
            track_id=track.track_id,
            person_id=None if winner == UNKNOWN else winner,
            name=None if winner == UNKNOWN else track.names.get(winner),
            similarity=float(median(track.sims[winner])),
            box=track.box,
        )

    def update(self, detections: list[tuple[Box, str | None, str | None, float]]) -> list[Confirmed]:
        """Convenience: associate + observe for detections that are all already recognised."""
        tracks = self.associate([d[0] for d in detections])
        out = []
        for track, (_, pid, name, sim) in zip(tracks, detections):
            c = self.observe(track, pid, name, sim)
            if c:
                out.append(c)
        return out

    def active(self) -> list[Track]:
        return [t for t in self.tracks.values() if t.last_frame == self.frame_no]
