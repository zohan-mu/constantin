"""Measure each reference video and keep the results, stills and judgement sheet together."""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .beats import find_beats, sync
from .cuts import find_cuts
from .media import Frames, MediaError, read_audio, read_frames, save_still

SAMPLE_BANNER = (
    "> **SAMPLE DATA.** Made from generated test clips to show the format. "
    "None of this describes a real video or a real preference.\n\n"
)

# What a person fills in after looking at the stills. "other: ..." is always allowed.
FIELDS: dict[str, tuple[str, ...]] = {
    "hook_type": ("action_moment", "result_first", "question", "bold_statement",
                  "text_on_screen", "person_to_camera", "calm_atmosphere"),
    "caption_style": ("none", "full_sentences", "short_phrases", "word_by_word",
                      "highlighted_words", "title_only"),
    "caption_position": ("none", "top", "centre", "lower_third", "bottom", "varies"),
    "ending_type": ("payoff", "loop", "call_to_action", "end_card", "abrupt_stop",
                    "fade_to_black"),
}
COLUMNS = ["video", *FIELDS, "filled_by", "notes"]


class InputError(Exception):
    """Something in a file the user wrote needs fixing."""


@dataclass
class Reference:
    id: str
    path: Path
    why: str


def read_references(list_file: Path) -> list[Reference]:
    """Read `video file | why I like it` lines. Paths are relative to the list."""
    references: list[Reference] = []
    seen: dict[str, str] = {}
    try:
        text = list_file.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise InputError(f"{list_file} does not exist") from None
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, _, why = (part.strip() for part in line.partition("|"))
        if not name or not why:
            raise InputError(f"{list_file.name} line {number}: write it as "
                             "`video.mp4 | why I like it`")
        video_id = re.sub(r"[^\w-]+", "-", Path(name).stem).strip("-").lower() or f"video-{number}"
        if video_id in seen:
            raise InputError(f"{list_file.name} line {number}: {name} and {seen[video_id]} would "
                             "share a name in the results, so rename one")
        seen[video_id] = name
        references.append(Reference(video_id, list_file.parent / name, why))
    if not references:
        raise InputError(f"{list_file.name} lists no videos")
    return references


def _save_stills(path: Path, frames: Frames, folder: Path) -> dict[str, list[str]]:
    """Save the moments needed to judge the hook, the captions and the ending."""
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.jpg"):
        old.unlink()
    length = frames.duration
    last = float(frames.times[-1]) - frames.start
    moments = {
        "hook": [t for t in (0.0, 0.5, 1.0, 1.5, 2.0) if t <= last],
        "middle": [length * share for share in (0.2, 0.32, 0.44, 0.56, 0.68, 0.8)],
        "ending": [t for t in (last - 2, last - 1, last) if t >= 0],
    }
    saved: dict[str, list[str]] = {}
    for part, times in moments.items():
        saved[part] = []
        for time in times:
            target = folder / f"{part}-{time:06.2f}s.jpg"
            # Aim just before the frame so rounding can't skip past it.
            save_still(path, frames.start + time - 0.002, target)
            saved[part].append(f"stills/{folder.name}/{target.name}")
    return saved


def measure(reference: Reference, out: Path) -> dict[str, Any]:
    if not reference.path.is_file():
        raise MediaError(f"{reference.path.name}: file not found")
    frames = read_frames(reference.path)
    cuts = find_cuts(frames)
    audio = read_audio(reference.path)
    beats, clarity = find_beats(audio)
    beat_sync = sync(cuts, beats)
    if audio is None:
        music = "no audio track"
    elif clarity is None:
        music = "audio silent or under 4 seconds"
    elif not beats:
        music = "no steady beat found"
    elif beat_sync is None:
        music = "no cuts to compare"
    else:
        music = "measured"
    relative = [round(cut - frames.start, 3) for cut in cuts]
    return {
        "id": reference.id,
        "file": reference.path.name,
        "why": reference.why,
        "length_s": round(frames.duration, 2),
        "cuts_s": relative,
        "cuts_per_10s": round(len(cuts) / frames.duration * 10, 2),
        "time_to_first_cut_s": relative[0] if relative else None,
        "music": music,
        "beat_clarity": None if clarity is None else round(clarity, 2),
        "beats_per_minute": round(60 / float(np.median(np.diff(beats)))) if len(beats) > 1 else None,
        "beat_sync": beat_sync,
        "stills": _save_stills(reference.path, frames, out / "stills" / reference.id),
    }


def measure_all(references: list[Reference], out: Path, sample: bool = False) -> dict[str, Any]:
    """Measure every video. One unreadable file is reported and does not stop the rest."""
    out.mkdir(parents=True, exist_ok=True)
    videos, failed = [], []
    for reference in references:
        print(f"Measuring {reference.path.name}")
        try:
            videos.append(measure(reference, out))
        except MediaError as error:
            print(f"  Skipped. {error}")
            failed.append(str(error))
    data = {"sample": sample, "videos": videos, "failed": failed}
    (out / "breakdown.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                                        encoding="utf-8")
    return data


def load_breakdown(out: Path) -> dict[str, Any]:
    try:
        return json.loads((out / "breakdown.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise InputError(f"no breakdown.json in {out}, so run `measure` first") from None


def read_judgements(out: Path) -> dict[str, dict[str, str]]:
    """Read the judgement sheet, checking every value against the allowed ones."""
    sheet = out / "judgements.csv"
    if not sheet.exists():
        return {}
    rows: dict[str, dict[str, str]] = {}
    with sheet.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        missing = set(COLUMNS) - set(reader.fieldnames or [])
        if missing:
            raise InputError(f"judgements.csv is missing columns: {', '.join(sorted(missing))}")
        for number, raw in enumerate(reader, 2):
            row = {column: (raw[column] or "").strip() for column in COLUMNS}
            for field, allowed in FIELDS.items():
                value = row[field]
                if value and value not in allowed and not re.match(r"other: *\S", value):
                    raise InputError(f"judgements.csv row {number}: {field} is `{value}`. Use "
                                     f"one of {', '.join(allowed)}, or `other: ...`")
            rows[row["video"]] = row
    return rows


def write_judgements(out: Path, rows: dict[str, dict[str, str]]) -> None:
    with (out / "judgements.csv").open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows.values())


def add_blank_judgements(out: Path, videos: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    """Add an empty row for each new video. Rows already there are never changed."""
    rows = read_judgements(out)
    for video in videos:
        rows.setdefault(video["id"], dict.fromkeys(COLUMNS, "") | {"video": video["id"]})
    write_judgements(out, rows)
    return rows


def _sync_text(video: dict[str, Any]) -> str:
    result = video["beat_sync"]
    if result is None:
        return video["music"]
    return (f"{result['on_beat_share']:.0%} of cuts on a beat "
            f"({result['expected_by_chance']:.0%} expected by chance), "
            f"typically {result['median_offset_ms']} ms away, "
            f"at {video['beats_per_minute']} bpm")


def write_breakdown(out: Path, data: dict[str, Any], rows: dict[str, dict[str, str]]) -> Path:
    """The readable version: measurements, stills and judgements for each video."""
    text = ["# Reference breakdown\n\n"]
    if data["sample"]:
        text.append(SAMPLE_BANNER)
    text.append("Measured values come from the video file. Judged values are what a person wrote in "
                "`judgements.csv` after looking at the stills. Cuts are hard cuts only.\n")
    if data["failed"]:
        text.append("\n**Not measured:**\n\n" + "".join(f"- {line}\n" for line in data["failed"]))
    for video in data["videos"]:
        first = video["time_to_first_cut_s"]
        row = rows.get(video["id"], {})
        text.append(f"\n## {video['file']}\n\nWhy it was chosen: {video['why']}\n\n"
                    "| Measured | |\n|---|---|\n"
                    f"| Length | {video['length_s']:.1f} s |\n"
                    f"| Cuts | {len(video['cuts_s'])} |\n"
                    f"| Cuts per 10 seconds | {video['cuts_per_10s']:.1f} |\n"
                    f"| Time to first cut | {'no cuts' if first is None else f'{first:.2f} s'} |\n"
                    f"| Music sync | {_sync_text(video)} |\n\n"
                    "| Judged | |\n|---|---|\n")
        for field in FIELDS:
            text.append(f"| {field.replace('_', ' ').capitalize()} | "
                        f"{row.get(field) or '_not filled in_'} |\n")
        text.append(f"| Filled in by | {row.get('filled_by') or '_nobody yet_'} |\n")
        if row.get("notes"):
            text.append(f"| Notes | {row['notes']} |\n")
        for part, stills in video["stills"].items():
            images = " ".join(f'<img src="{still}" width="110" alt="{Path(still).stem}">'
                              for still in stills)
            text.append(f"\n{part.capitalize()}: {images}\n")
    target = out / "breakdown.md"
    target.write_text("".join(text), encoding="utf-8")
    return target
