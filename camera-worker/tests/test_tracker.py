from worker.tracking.tracker import FaceTracker, iou


def test_iou():
    assert iou((0, 0, 10, 10), (0, 0, 10, 10)) == 1.0
    assert iou((0, 0, 10, 10), (20, 20, 10, 10)) == 0.0
    assert 0 < iou((0, 0, 10, 10), (5, 5, 10, 10)) < 1


def test_confirms_after_n_frames_with_median_and_reports_once():
    t = FaceTracker(confirm_frames=3)
    box = (100, 100, 80, 80)
    assert t.update([(box, "p1", "Asha", 0.7)]) == []
    assert t.update([((102, 101, 80, 80), "p1", "Asha", 0.95)]) == []
    out = t.update([((104, 102, 80, 80), "p1", "Asha", 0.75)])
    assert len(out) == 1 and out[0].person_id == "p1" and out[0].similarity == 0.75  # median, not max
    for _ in range(5):
        assert t.update([(box, "p1", "Asha", 0.7)]) == []


def test_mixed_votes_need_a_clear_majority():
    t = FaceTracker(confirm_frames=3, min_share=0.6)
    box = (0, 0, 80, 80)
    seq = [("p1", 0.6), ("p2", 0.45), ("p1", 0.6), ("p2", 0.5)]
    assert all(t.update([(box, pid, pid.upper(), s)]) == [] for pid, s in seq)  # 2 votes each: undecided
    out = t.update([(box, "p2", "P2", 0.5)])  # p2 now has 3 of 5 votes (60%)
    assert out and out[0].person_id == "p2"


def test_three_votes_without_majority_do_not_confirm():
    t = FaceTracker(confirm_frames=3, min_share=0.6)
    box = (0, 0, 80, 80)
    for pid in ["p1", "p2", "p3", "p1", "p2", "p3", "p1"]:  # p1: 3 of 7 = 43%
        assert t.update([(box, pid, pid, 0.5)]) == []


def test_unknown_face_is_reported_as_none():
    t = FaceTracker(confirm_frames=2)
    box = (0, 0, 80, 80)
    t.update([(box, None, None, 0.0)])
    assert t.update([(box, None, None, 0.0)])[0].person_id is None


def test_two_people_get_separate_tracks():
    t = FaceTracker(confirm_frames=1)
    out = t.update([((0, 0, 80, 80), "p1", "A", 0.7), ((300, 0, 80, 80), "p2", "B", 0.7)])
    assert {e.person_id for e in out} == {"p1", "p2"}


def test_confirmed_track_needs_no_more_embeddings():
    t = FaceTracker(confirm_frames=1)
    tracks = t.associate([(0, 0, 80, 80)])
    assert tracks[0].needs_embedding
    t.observe(tracks[0], "p1", "A", 0.7)
    assert not t.associate([(2, 2, 80, 80)])[0].needs_embedding


def test_track_expires_and_person_can_return():
    t = FaceTracker(confirm_frames=1, max_missing=2)
    box = (0, 0, 80, 80)
    assert len(t.update([(box, "p1", "A", 0.7)])) == 1
    for _ in range(3):
        t.update([])
    assert len(t.update([(box, "p1", "A", 0.7)])) == 1
