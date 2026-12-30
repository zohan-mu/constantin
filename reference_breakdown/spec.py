"""Turn the breakdown into a draft editing spec."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

from .beats import TOLERANCE
from .breakdown import FIELDS, SAMPLE_BANNER

PLANNED_VIDEOS = 10  # the launch plan asks for 10-15 references
MIN_VIDEOS = 3  # fewer than this is not a pattern
MIN_SHARE = 0.6  # share of videos that must agree
MIN_CUTS = 10  # fewer cuts than this says nothing about music sync
SYNC_MARGIN = 0.25  # how far above chance the on-beat share must be

UNMEASURED_RULES = (
    "Hook in under 2 seconds. Open on the most striking moment, never a setup.",
    "One idea per video.",
    "Cut all dead air, except deliberate pauses in calm pieces.",
    "Captions large, high contrast, kept clear of the app's buttons.",
    "Restraint: no effect without a reason.",
    "Consistent identity: the same fonts, colours and opening style on every video.",
)


def _numbers(videos: list[dict[str, Any]], key: str) -> list[float]:
    return [video[key] for video in videos if video[key] is not None]


def _pooled_sync(videos: list[dict[str, Any]]) -> tuple[int, int, float, float] | None:
    """Videos and cuts compared, share on a beat, and share expected by chance, over all videos."""
    measured = [(len(v["cuts_s"]), v["beat_sync"]) for v in videos if v["beat_sync"]]
    total = sum(count for count, _ in measured)
    if not total:
        return None
    share = sum(count * result["on_beat_share"] for count, result in measured) / total
    chance = sum(count * result["expected_by_chance"] for count, result in measured) / total
    return len(measured), total, share, chance


def _number_rule(label: str, unit: str, values: list[float]) -> str:
    if len(values) < MIN_VIDEOS:
        return f"{label}: no rule yet, only {len(values)} measured."
    low, middle, high = np.percentile(values, [25, 50, 75])
    if high - low > middle:
        return f"{label}: no common pattern. References range from {min(values):.1f} to " \
               f"{max(values):.1f}{unit}."
    return f"{label}: about {middle:.1f}{unit} (middle half of references: " \
           f"{low:.1f} to {high:.1f}{unit})."


def _choice_rule(label: str, counts: Counter[str]) -> str:
    total = sum(counts.values())
    if total < MIN_VIDEOS:
        return f"{label}: no rule yet, only {total} judged."
    value, count = counts.most_common(1)[0]
    if count / total < MIN_SHARE:
        return f"{label}: no common pattern."
    return f"{label}: {value.replace('_', ' ')} ({count} of {total})."


def _sync_rule(pooled: tuple[int, int, float, float] | None) -> str:
    compared, total, share, chance = pooled or (0, 0, 0.0, 0.0)
    if compared < MIN_VIDEOS or total < MIN_CUTS:
        return f"Music sync: no rule yet, only {total} cuts in {compared} videos could be compared."
    numbers = f"{share:.0%} of {total} cuts land on a beat, {chance:.0%} expected by chance"
    if share >= chance + SYNC_MARGIN:
        return f"Music sync: cut on the beat ({numbers})."
    return f"Music sync: references do not clearly cut to the beat ({numbers})."


def write_spec(out: Path, data: dict[str, Any], rows: dict[str, dict[str, str]]) -> Path:
    videos = data["videos"]
    counts = {
        field: Counter(rows[v["id"]][field] for v in videos if rows.get(v["id"], {}).get(field))
        for field in FIELDS
    }
    lengths = _numbers(videos, "length_s")
    paces = _numbers(videos, "cuts_per_10s")
    firsts = _numbers(videos, "time_to_first_cut_s")
    pooled = _pooled_sync(videos)

    text = ["# Editing spec (draft)\n\n"]
    if data["sample"]:
        text.append(SAMPLE_BANNER)
    text.append(f"Based on {len(videos)} reference videos. ")
    if len(videos) < PLANNED_VIDEOS:
        text.append("The launch plan asks for 10 to 15, so treat every pattern here as weak. ")
    text.append("These are patterns in videos you like, not proof that they work for viewers. "
                "Retention data after about 30 posts decides that.\n")

    text.append("\n## Draft rules\n\n")
    rules = [
        _number_rule("Length", " s", lengths),
        _number_rule("Pace", " cuts per 10 seconds", paces),
        _number_rule("First cut", " s", firsts),
        _sync_rule(pooled),
        *(_choice_rule(field.replace("_", " ").capitalize(), counts[field]) for field in FIELDS),
    ]
    text.extend(f"- {rule}\n" for rule in rules)
    text.append(f"\nA judged rule needs at least {MIN_VIDEOS} videos and {MIN_SHARE:.0%} agreement. "
                f"A cut counts as on the beat within {TOLERANCE * 1000:.0f} ms.\n")

    text.append("\n## What was measured\n\n"
                "| | Videos | Lowest | Median | Highest |\n|---|---|---|---|---|\n")
    for label, values in (("Length (s)", lengths), ("Cuts per 10 seconds", paces),
                          ("Time to first cut (s)", firsts)):
        cells = ([f"{min(values):.1f}", f"{np.median(values):.1f}", f"{max(values):.1f}"]
                 if values else ["", "", ""])
        text.append(f"| {label} | {len(values)} | {' | '.join(cells)} |\n")

    text.append("\n## What was judged\n\n| | Answers |\n|---|---|\n")
    for field in FIELDS:
        answers = ", ".join(f"{value.replace('_', ' ')} ({count})"
                            for value, count in counts[field].most_common())
        text.append(f"| {field.replace('_', ' ').capitalize()} | {answers or 'none yet'} |\n")

    text.append("\n## Against the launch plan's rules\n\n")
    in_range = sum(15 <= length <= 45 for length in lengths)
    text.append(f"- 15 to 45 seconds long: {in_range} of {len(lengths)} references.\n")
    styles = counts["caption_style"]
    text.append(f"- Captions always on: {sum(styles.values()) - styles['none']} of "
                f"{sum(styles.values())} judged.\n")
    endings = counts["ending_type"]
    text.append(f"- Never fade to black: {sum(endings.values()) - endings['fade_to_black']} of "
                f"{sum(endings.values())} judged.\n")
    text.append("- Cuts land on beats or spoken emphasis: see music sync above. "
                "Spoken emphasis is not measured.\n")
    text.append("\nCarried over from the plan, not tested by this breakdown:\n\n")
    text.extend(f"- {rule}\n" for rule in UNMEASURED_RULES)

    text.append("\n## Why these videos were chosen\n\n")
    text.extend(f"- {video['file']}: {video['why']}\n" for video in videos)

    gaps = [(video["file"], [field for field in FIELDS if not rows.get(video["id"], {}).get(field)])
            for video in videos]
    gaps = [(name, blank) for name, blank in gaps if blank]
    if gaps or data["failed"]:
        text.append("\n## Still missing\n\n")
        text.extend(f"- {name}: {', '.join(blank).replace('_', ' ')}\n" for name, blank in gaps)
        text.extend(f"- Not measured. {line}\n" for line in data["failed"])

    target = out / "editing_spec.draft.md"
    target.write_text("".join(text), encoding="utf-8")
    return target
