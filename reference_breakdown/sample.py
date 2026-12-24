"""Build the sample output from generated clips."""

from __future__ import annotations

import tempfile
from pathlib import Path

from . import breakdown
from .spec import write_spec
from .testclips import Clip, write_clip

_NOTE = "Placeholder value to show the format"


def _on_beats(clip: Clip, every: int) -> Clip:
    clip.cuts = [round(beat * clip.fps) / clip.fps for beat in clip.beats[every::every]]
    return clip


def _captions(duration: float, step: float) -> list[tuple[float, float, str]]:
    return [(i * step, (i + 1) * step, f"SAMPLE {i + 1}") for i in range(int(duration / step))]


CLIPS: dict[str, tuple[Clip, dict[str, str]]] = {
    "sample-on-beat-fast": (
        _on_beats(Clip(16, [], bpm=120, seed=11, captions=_captions(16, 2)), 4),
        {"hook_type": "action_moment", "caption_style": "short_phrases",
         "caption_position": "lower_third", "ending_type": "abrupt_stop"}),
    "sample-on-beat-slow": (
        _on_beats(Clip(20, [], bpm=90, seed=12, captions=_captions(20, 4)), 4),
        {"hook_type": "action_moment", "caption_style": "short_phrases",
         "caption_position": "lower_third", "ending_type": "abrupt_stop"}),
    "sample-off-beat": (
        Clip(18, [2.9, 6.4, 9.1, 13.4], bpm=100, seed=13, captions=_captions(18, 3)),
        {"hook_type": "text_on_screen", "caption_style": "short_phrases",
         "caption_position": "lower_third", "ending_type": "fade_to_black"}),
    "sample-no-music": (
        Clip(12, [5.0], seed=14),
        {"caption_style": "none", "caption_position": "none", "ending_type": "abrupt_stop"}),
}
CLIPS["sample-off-beat"][0].fade_out = 1.0


def build_sample(out: Path) -> None:
    with tempfile.TemporaryDirectory() as folder:
        clips = Path(folder)
        for name, (clip, _) in CLIPS.items():
            write_clip(clip, clips / f"{name}.mp4")
        listing = clips / "references.txt"
        listing.write_text("".join(
            f"{name}.mp4 | SAMPLE: your one line on why you like this video goes here\n"
            for name in CLIPS), encoding="utf-8")
        data = breakdown.measure_all(breakdown.read_references(listing), out, sample=True)
    rows = {name: dict.fromkeys(breakdown.COLUMNS, "") | answers
            | {"video": name, "filled_by": "sample generator", "notes": _NOTE}
            for name, (_, answers) in CLIPS.items()}
    breakdown.write_judgements(out, rows)
    breakdown.write_breakdown(out, data, rows)
    write_spec(out, data, rows)
