import csv
import json

import numpy as np
import pytest

from reference_breakdown import breakdown
from reference_breakdown.beats import find_beats, sync
from reference_breakdown.cli import main
from reference_breakdown.cuts import find_cuts
from reference_breakdown.media import AUDIO_RATE, read_audio, read_frames
from reference_breakdown.spec import write_spec
from reference_breakdown.testclips import Clip, write_clip

CUTS = [1.5, 3.2, 4.0, 4.4, 7.1]
WORDS = [(i / 2, i / 2 + 0.5, word) for i, word in enumerate(
    ["BREATHE", "RESET", "ONE", "POINT AT", "A TIME", "SLOW DOWN", "LISTEN", "AGAIN"])]


@pytest.mark.parametrize(("clip", "options"), [
    pytest.param(Clip(9, CUTS), None, id="slow movement"),
    pytest.param(Clip(9, CUTS, movement=0), None, id="still shots"),
    pytest.param(Clip(9, CUTS, movement=250), None, id="fast pans"),
    pytest.param(Clip(6, [], movement=250), None, id="fast pan without cuts"),
    pytest.param(Clip(6, [4.0], flash_at=2.0), None, id="white flash"),
    pytest.param(Clip(6, [3.0], fade_out=1.0), None, id="fade to black"),
    pytest.param(Clip(9, CUTS, letterbox=True), None, id="landscape clip with black bars"),
    pytest.param(Clip(9, CUTS, movement=5, captions=WORDS), None, id="captions popping on"),
    pytest.param(Clip(9, CUTS, fps=60, movement=200), None, id="60 fps"),
    pytest.param(Clip(9, [1.5, 3.25, 4.0, 7.125], fps=24, movement=200), ["-r", "60"],
                 id="24 fps saved as 60 fps"),
])
def test_cuts_match_known_times(tmp_path, clip, options):
    frames = read_frames(write_clip(clip, tmp_path / "clip.mp4", options))
    found = find_cuts(frames)
    assert len(found) == len(clip.cuts), found
    # 1.5 frames at 30 fps allows for the re-timed clip, whose frames fall between cuts.
    assert found == pytest.approx(clip.cuts, abs=0.05)
    assert frames.duration == pytest.approx(clip.duration, abs=0.05)


def test_variable_frame_rate_keeps_real_times(tmp_path):
    # Drop every other frame of the first half, as phones and downloads do.
    clip = write_clip(Clip(8, [3.0, 6.0]), tmp_path / "clip.mp4",
                      ["-vf", "select='gt(t,4)+not(mod(n,2))'", "-fps_mode", "vfr"])
    assert find_cuts(read_frames(clip)) == pytest.approx([3.0, 6.0], abs=0.05)


@pytest.mark.parametrize("bpm", [90, 120, 140])
def test_beats_match_known_times(tmp_path, bpm):
    clip = Clip(12, [], bpm=bpm)
    beats, clarity = find_beats(read_audio(write_clip(clip, tmp_path / "clip.mp4")))
    offsets = [min(abs(beat - known) for known in clip.beats) for beat in beats]
    assert len(beats) >= len(clip.beats) - 3
    assert np.median(offsets) < 0.02
    assert clarity > 0.5


def test_no_beats_reported_without_a_pulse():
    rng = np.random.default_rng(0)
    noise = 0.2 * rng.standard_normal(AUDIO_RATE * 12)
    assert find_beats(noise)[0] == []
    assert find_beats(np.zeros(AUDIO_RATE * 12)) == ([], None)
    assert find_beats(None) == ([], None)


def test_sync_reports_offset_and_chance():
    beats = [0.0, 0.5, 1.0, 1.5, 2.0]
    assert sync([0.5, 1.01, 1.75], beats) == {
        "median_offset_ms": 10, "on_beat_share": 0.667, "expected_by_chance": 0.28}
    assert sync([], beats) is None
    assert sync([1.0], []) is None


@pytest.fixture
def references(tmp_path):
    write_clip(Clip(6, [2.0, 4.0], bpm=120, first_beat=0.0), tmp_path / "one.mp4")
    write_clip(Clip(5, []), tmp_path / "two.mp4")
    listing = tmp_path / "references.txt"
    listing.write_text("# my list\none.mp4 | Calm, then fast\n\ntwo.mp4 | One long shot\n")
    return listing


def test_measure_then_judge_then_spec(references, tmp_path, capsys):
    out = tmp_path / "work"
    assert main(["measure", str(references), "--out", str(out)]) == 0
    one, two = json.loads((out / "breakdown.json").read_text())["videos"]
    assert one["cuts_s"] == pytest.approx([2.0, 4.0], abs=0.02)
    assert one["time_to_first_cut_s"] == pytest.approx(2.0, abs=0.02)
    assert one["cuts_per_10s"] == pytest.approx(3.33, abs=0.02)
    assert one["beat_sync"]["on_beat_share"] == 1.0
    assert two["time_to_first_cut_s"] is None
    assert two["music"] == "no audio track"
    for video in (one, two):
        for part in ("hook", "middle", "ending"):
            assert video["stills"][part]
            assert all((out / still).stat().st_size for still in video["stills"][part])

    sheet = out / "judgements.csv"
    rows = list(csv.DictReader(sheet.open()))
    assert [row["video"] for row in rows] == ["one", "two"]
    assert not any(row[field] for row in rows for field in breakdown.FIELDS)

    sheet.write_text(sheet.read_text().replace("one,,", "one,question,"))
    assert main(["measure", str(references), "--out", str(out)]) == 0
    assert "one,question," in sheet.read_text(), "measuring again must keep answers"

    assert main(["spec", "--out", str(out)]) == 0
    spec = (out / "editing_spec.draft.md").read_text()
    assert "Calm, then fast" in spec
    assert "Hook type: no rule yet, only 1 judged." in spec
    assert "two.mp4: hook type, caption style, caption position, ending type" in spec
    assert "Music sync: no rule yet, only 2 cuts in 1 videos could be compared." in spec
    assert "SAMPLE" not in spec

    sheet.write_text(sheet.read_text().replace("question", "quesion"))
    assert main(["spec", "--out", str(out)]) == 2
    assert "hook_type is `quesion`" in capsys.readouterr().err


def test_unreadable_video_does_not_stop_the_rest(references, tmp_path):
    (tmp_path / "broken.mp4").write_text("not a video")
    references.write_text("broken.mp4 | x\nmissing.mp4 | y\none.mp4 | z\n")
    out = tmp_path / "work"
    assert main(["measure", str(references), "--out", str(out)]) == 1
    data = json.loads((out / "breakdown.json").read_text())
    assert [video["id"] for video in data["videos"]] == ["one"]
    assert len(data["failed"]) == 2


def _video(name, length, on_beat):
    return {"id": name, "file": f"{name}.mp4", "why": "x", "length_s": length,
            "cuts_s": [1.0] * 5, "cuts_per_10s": 2.0, "time_to_first_cut_s": 1.0,
            "beat_sync": {"on_beat_share": on_beat, "expected_by_chance": 0.28}}


@pytest.mark.parametrize(("on_beat", "expected"), [
    (0.8, "Music sync: cut on the beat (80% of 20 cuts"),
    (0.4, "Music sync: references do not clearly cut to the beat (40% of 20 cuts"),
])
def test_spec_only_states_patterns_the_videos_share(tmp_path, on_beat, expected):
    videos = [_video(name, length, on_beat) for name, length in zip("abcd", (5, 20, 22, 90))]
    hooks = ["question", "question", "question", "bold_statement"]
    endings = ["loop", "loop", "payoff", "abrupt_stop"]
    rows = {video["id"]: {"hook_type": hook, "ending_type": ending}
            for video, hook, ending in zip(videos, hooks, endings)}
    text = write_spec(tmp_path, {"sample": False, "videos": videos, "failed": []}, rows).read_text()
    assert expected in text
    assert "Length: no common pattern. References range from 5.0 to 90.0 s." in text
    assert "Hook type: question (3 of 4)." in text
    assert "Ending type: no common pattern." in text
    assert "15 to 45 seconds long: 2 of 4 references." in text


@pytest.mark.parametrize(("text", "message"), [
    ("clip.mp4\n", "line 1"),
    ("a/clip.mp4 | x\nb/clip.mp4 | y\n", "rename one"),
    ("# nothing\n", "lists no videos"),
])
def test_bad_list_is_explained(tmp_path, text, message):
    listing = tmp_path / "references.txt"
    listing.write_text(text)
    with pytest.raises(breakdown.InputError, match=message):
        breakdown.read_references(listing)


def test_sample_is_marked_as_sample():
    folder = breakdown.Path(breakdown.__file__).parent / "sample"
    for name in ("breakdown.md", "editing_spec.draft.md"):
        assert "SAMPLE DATA" in (folder / name).read_text()
    assert json.loads((folder / "breakdown.json").read_text())["sample"] is True
