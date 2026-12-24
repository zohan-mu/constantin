#!/usr/bin/env python3
"""Weekly report for the tennis and mindfulness channel.

Reads a folder of log files and writes a one-page Markdown report that applies
the launch plan's day-30 table. See docs/log-format.md for the files.
"""

import argparse
import csv
import json
import math
import sys
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

CONTINUE = "Continue"
CHANGE = "Change format"
STOP = "Stop or pause"

PILOT_DAYS = 30
TREND_WEEKS = 4

# The plan's table says "flat", "near zero" and "near cap" without numbers.
# These are working definitions; settings.json can override them.
DEFAULT_THRESHOLDS = {
    "watch_flat_points": 1.0,  # percentage points a week
    "followers_flat_share": 0.1,  # share of the average, a week
    "followers_near_zero": 0.5,  # followers per post, last two weeks
    "near_cap_share": 0.8,  # share of the monthly cap
}


class LogError(Exception):
    """A log file or setting that cannot be trusted as written."""


@dataclass
class Post:
    date: date
    video_id: str
    platform: str
    views: float | None
    watch: float | None
    followers: float | None


@dataclass
class Spend:
    date: date
    amount: float
    tool: str
    note: str


@dataclass
class Hours:
    date: date
    hours: float


@dataclass
class Enquiry:
    date: date
    count: int
    source: str


@dataclass
class Logs:
    start: date
    cap: float
    unit: str
    thresholds: dict
    posts: list
    spend: list
    hours: list
    enquiries: list


@dataclass
class Week:
    """Seven days. None means not logged, which is not the same as zero."""

    start: date
    end: date
    posts: int
    watch: float | None
    followers: float | None
    hours: float | None
    spend: float | None
    videos: int
    enquiries: int | None


@dataclass
class Signal:
    name: str
    reading: str
    verdict: str | None


@dataclass
class Report:
    logs: Logs
    as_of: date
    day: int
    weeks: list
    signals: dict
    verdict: str | None
    headline: str
    reason: str
    spend: float
    videos: int
    cost_per_video: float | None
    week_spend: list
    gaps: list


# --- Reading the logs ---


def load_logs(folder):
    folder = Path(folder)
    start, cap, unit, thresholds = _load_settings(folder / "settings.json")
    return Logs(
        start, cap, unit, thresholds,
        posts=_load_posts(folder / "posts.csv"),
        spend=[
            Spend(day, _number(row, "amount", where), row["tool"], row.get("note", ""))
            for where, day, row in _rows(folder / "spend.csv", ("date", "amount", "tool"))
        ],
        hours=[
            Hours(day, _number(row, "hours", where))
            for where, day, row in _rows(folder / "hours.csv", ("date", "hours"))
        ],
        enquiries=[
            Enquiry(day, _whole_number(row, "count", where), row["source"])
            for where, day, row in _rows(folder / "enquiries.csv", ("date", "count", "source"))
        ],
    )


def _load_settings(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise LogError(f"{path} not found. It must set start_date, monthly_cap and cap_unit.") from None
    except ValueError as error:
        raise LogError(f"{path} is not valid JSON: {error}") from None
    if not isinstance(data, dict):
        raise LogError(f"{path} must hold a JSON object")

    try:
        start = date.fromisoformat(data.get("start_date"))
    except (TypeError, ValueError):
        raise LogError(f"{path}: start_date is required, as YYYY-MM-DD") from None
    cap = data.get("monthly_cap")
    if not _is_amount(cap):
        raise LogError(f"{path}: monthly_cap is required, as a number of 0 or more. There is no default.")
    unit = data.get("cap_unit")
    if not isinstance(unit, str) or not unit.strip():
        raise LogError(f'{path}: cap_unit is required, such as "GBP". Spend must be logged in the same unit.')

    overrides = data.get("thresholds", {})
    if not isinstance(overrides, dict):
        raise LogError(f"{path}: thresholds must be a JSON object")
    for key, value in overrides.items():
        if key not in DEFAULT_THRESHOLDS:
            raise LogError(f"{path}: unknown threshold {key}. Known: {', '.join(DEFAULT_THRESHOLDS)}")
        if not _is_amount(value):
            raise LogError(f"{path}: threshold {key} must be a number of 0 or more")
    return start, cap, unit.strip(), DEFAULT_THRESHOLDS | overrides


def _is_amount(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def _load_posts(path):
    columns = ("date", "video_id", "platform", "views", "watch_through_pct", "followers_gained")
    posts, seen = [], set()
    for where, day, row in _rows(path, columns):
        for column in ("video_id", "platform"):
            if not row[column]:
                raise LogError(f"{where}: {column} is empty")
        key = (row["video_id"], row["platform"].lower())
        if key in seen:
            raise LogError(
                f"{where}: {key[0]} on {row['platform']} is already in the file. "
                "Update the existing row instead of adding a second one."
            )
        seen.add(key)
        row["watch_through_pct"] = row["watch_through_pct"].removesuffix("%").strip()
        watch = _number(row, "watch_through_pct", where, optional=True)
        if watch is not None and 0 < watch <= 1:
            raise LogError(f"{where}: watch_through_pct looks like a fraction. Write 45 for 45%.")
        posts.append(Post(
            day, row["video_id"], row["platform"],
            views=_number(row, "views", where, optional=True),
            watch=watch,
            followers=_number(row, "followers_gained", where, optional=True, negative=True),
        ))
    return posts


def _rows(path, columns):
    """Yield (location, date, row) for each filled row. No file means no data."""
    if not path.exists():
        return
    try:
        with open(path, newline="", encoding="utf-8-sig") as file:
            reader = csv.reader(file)
            header = [name.strip().lower() for name in next(reader, [])]
            absent = [name for name in columns if name not in header]
            if absent:
                raise LogError(f"{path}: missing column {', '.join(absent)}")
            for values in reader:
                values = [value.strip() for value in values]
                if not any(values):
                    continue
                where = f"{path} line {reader.line_num}"
                if len(values) > len(header):
                    raise LogError(f"{where}: more values than columns. Put quotes around text that holds a comma.")
                row = dict(zip(header, values + [""] * (len(header) - len(values))))
                try:
                    day = date.fromisoformat(row["date"])
                except ValueError:
                    raise LogError(f"{where}: date {row['date']!r} must be YYYY-MM-DD") from None
                yield where, day, row
    except UnicodeDecodeError:
        raise LogError(f"{path} is not UTF-8. Export it as 'CSV UTF-8'.") from None


def _number(row, column, where, optional=False, negative=False):
    text = row[column].replace(",", "")
    if not text and optional:
        return None
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or (value < 0 and not negative):
        kind = "a number" if negative else "a number of 0 or more"
        raise LogError(f"{where}: {column} {row[column]!r} must be {kind}")
    return value


def _whole_number(row, column, where):
    value = _number(row, column, where)
    if value != int(value):
        raise LogError(f"{where}: {column} {row[column]!r} must be a whole number")
    return int(value)


# --- Measuring ---


def analyse(logs, as_of):
    day = (as_of - logs.start).days + 1
    if day < 1:
        raise LogError(f"No report for {as_of}: the pilot starts on {logs.start}")

    # Weeks count back from the report date, so the latest one is always complete.
    count = min(TREND_WEEKS, day // 7)
    ends = [as_of - timedelta(days=7 * back) for back in reversed(range(count))]
    weeks = [_measure_week(logs, end - timedelta(days=6), end) for end in ends]

    window_start = max(logs.start, as_of - timedelta(days=PILOT_DAYS - 1))
    spend = sum(row.amount for row in _between(logs.spend, window_start, as_of))
    videos = _videos_first_posted(logs, window_start, as_of)

    signals = {
        "watch": _watch_signal(weeks, logs.thresholds),
        "followers": _followers_signal(weeks, logs.thresholds),
        "hours": _hours_signal(weeks),
        "cost": _cost_signal(weeks, spend, videos, logs),
    }
    verdict, headline, reason = _decide(signals, day)
    return Report(
        logs, as_of, day, weeks, signals, verdict, headline, reason,
        spend=spend,
        videos=videos,
        cost_per_video=spend / videos if videos else None,
        week_spend=_between(logs.spend, max(logs.start, as_of - timedelta(days=6)), as_of),
        gaps=_find_gaps(logs, weeks),
    )


def _between(rows, start, end):
    return [row for row in rows if start <= row.date <= end]


def _videos_first_posted(logs, start, end):
    first = {}
    for post in logs.posts:
        first[post.video_id] = min(post.date, first.get(post.video_id, post.date))
    return sum(start <= day <= end for day in first.values())


def _measure_week(logs, start, end):
    posts = _between(logs.posts, start, end)

    def total(rows, field):
        rows = _between(rows, start, end)
        return sum(getattr(row, field) for row in rows) if rows else None

    return Week(
        start, end, len(posts),
        watch=_average([post.watch for post in posts]),
        followers=_average([post.followers for post in posts]),
        hours=total(logs.hours, "hours"),
        spend=total(logs.spend, "amount"),
        videos=_videos_first_posted(logs, start, end),
        enquiries=total(logs.enquiries, "count"),
    )


def _average(values):
    """Average of the measured values, or None when under half were measured."""
    measured = [value for value in values if value is not None]
    if not measured or len(measured) * 2 < len(values):
        return None
    return sum(measured) / len(measured)


def _slope(values):
    """Average change per week, by least squares, so one odd week cannot decide it."""
    middle = (len(values) - 1) / 2
    mean = sum(values) / len(values)
    top = sum((x - middle) * (y - mean) for x, y in enumerate(values))
    return round(top / sum((x - middle) ** 2 for x in range(len(values))), 9)


# --- The day-30 table ---


def _missing_reading(weeks, field):
    if len(weeks) < 2:
        return "Needs at least two full weeks"
    absent = [_span(week) for week in weeks if getattr(week, field) is None]
    return f"Missing for {', '.join(absent)}" if absent else None


def _watch_signal(weeks, thresholds):
    name = "Average watch-through"
    if missing := _missing_reading(weeks, "watch"):
        return Signal(name, missing, None)
    slope = _slope([week.watch for week in weeks])
    band = thresholds["watch_flat_points"]
    change = f"{slope:+.1f} points a week"
    if abs(slope) < band or slope == 0:
        return Signal(name, f"Flat ({change})", CHANGE)
    if slope > 0:
        return Signal(name, f"Rising ({change})", CONTINUE)
    return Signal(name, f"Falling ({change})", STOP)


def _followers_signal(weeks, thresholds):
    name = "Followers per post"
    if missing := _missing_reading(weeks, "followers"):
        return Signal(name, missing, None)
    values = [week.followers for week in weeks]
    recent = sum(values[-2:]) / 2
    if recent < thresholds["followers_near_zero"]:
        return Signal(name, f"Near zero ({recent:.1f} over the last two weeks)", STOP)
    slope = _slope(values)
    band = abs(sum(values) / len(values)) * thresholds["followers_flat_share"]
    change = f"{slope:+.1f} a week"
    if slope == 0 or abs(slope) < round(band, 9):
        return Signal(name, f"Flat ({change})", CHANGE)
    if slope > 0:
        return Signal(name, f"Growing ({change})", CONTINUE)
    return Signal(name, f"Falling ({change}); the plan's table has no entry for this, so it counts as flat", CHANGE)


def _hours_signal(weeks):
    name = "Your time per week"
    if missing := _missing_reading(weeks, "hours"):
        return Signal(name, missing, None)
    average = round(sum(week.hours for week in weeks) / len(weeks), 9)
    reading = f"{_amount(average)} hours on average"
    if average < 4:
        return Signal(name, reading, CONTINUE)
    return Signal(name, reading, CHANGE if average <= 6 else STOP)


def _cost_signal(weeks, spend, videos, logs):
    """Compare cost per video with the cap's share per video published.

    Both sides divide by the same number of videos, so this is the same test as
    spend against cap, and it needs no assumption about how many to publish.
    """
    name = "Cost per video"
    each = f"{_amount(spend / videos)} a video, {videos} videos; " if videos else ""
    reading = f"{each}{_amount(spend)} of {_amount(logs.cap)} {logs.unit} spent"
    if round(spend, 9) > logs.cap:
        return Signal(name, f"Over cap ({reading})", STOP)
    if missing := _missing_reading(weeks, "spend"):
        return Signal(name, missing, None)
    if spend and round(spend, 9) >= round(logs.cap * logs.thresholds["near_cap_share"], 9):
        return Signal(name, f"Near cap ({reading})", CHANGE)
    return Signal(name, f"Within cap ({reading})", CONTINUE)


def _decide(signals, day):
    """Return (verdict, headline, reason). A verdict needs all four signals to agree."""
    split = "; ".join(
        f"{verdict}: {', '.join(names)}"
        for verdict in (CONTINUE, CHANGE, STOP)
        if (names := [signal.name.lower() for signal in signals.values() if signal.verdict == verdict])
    )
    missing = [signal.name.lower() for signal in signals.values() if signal.verdict is None]
    verdicts = {signal.verdict for signal in signals.values()}
    split = f"Pointing to {split}." if split else ""

    if day < PILOT_DAYS:
        return None, f"Too early to decide: day {day} of {PILOT_DAYS}", split
    if missing:
        return None, "No verdict: data is missing", f"Not measured: {', '.join(missing)}. {split}".strip()
    if len(verdicts) > 1:
        return None, "No verdict: the signals disagree", split
    verdict = verdicts.pop()
    return verdict, verdict, "All four signals agree."


def _find_gaps(logs, weeks):
    gaps = []
    for week in weeks:
        absent = [
            label
            for label, value in (
                ("posts", week.posts or None),
                ("spend", week.spend),
                ("hours", week.hours),
                ("enquiries", week.enquiries),
            )
            if value is None
        ]
        if absent:
            gaps.append(f"{_span(week)}: nothing logged for {', '.join(absent)}.")
        posts = _between(logs.posts, week.start, week.end)
        for label, field in (("watch-through", "watch"), ("followers gained", "followers")):
            blank = sum(getattr(post, field) is None for post in posts)
            if blank:
                gaps.append(f"{_span(week)}: {blank} of {len(posts)} posts have no {label}.")
    return gaps


# --- Writing the report ---


def render(report):
    logs, weeks = report.logs, report.weeks
    first_day = max(logs.start, report.as_of - timedelta(days=6))
    lines = [
        "# Weekly channel report",
        "",
        f"{_day(first_day)} to {_day(report.as_of)} {report.as_of.year}, day {report.day} of the pilot",
        "",
        f"**{report.headline}**",
    ]
    if report.reason:
        lines += ["", report.reason]
    if round(report.spend, 9) > logs.cap:
        lines += ["", "**Over the cap.** The plan says nothing is spent beyond it, so paid tools stop here."]

    lines += ["", "## Day-30 signals", ""]
    lines += _table(
        ["Signal", "Reading", "Points to"],
        [[s.name, s.reading, s.verdict or "Not enough data"] for s in report.signals.values()],
    )

    if weeks:
        lines += ["", "## Week by week", ""]
        lines += _table(["", *[_span(week) for week in weeks], "Latest change"], _week_rows(weeks, logs.unit))

    lines += ["", f"## Spend this week ({logs.unit})", ""]
    if report.week_spend:
        lines += _table(
            ["Date", "Tool", "Amount", "Note"],
            [[_day(row.date), row.tool, _amount(row.amount), row.note] for row in report.week_spend],
        )
    else:
        lines.append("Nothing logged.")

    if report.gaps:
        lines += ["", "## Data gaps", ""] + [f"- {gap}" for gap in report.gaps]

    limits = logs.thresholds
    lines += [
        "",
        "---",
        "",
        "The four signals and the hour limits come from the launch plan. These cut-offs are working definitions: "
        f"watch-through is flat under {limits['watch_flat_points']:g} point(s) of change a week, "
        f"followers per post is flat under {limits['followers_flat_share']:.0%} of its average a week "
        f"and near zero under {limits['followers_near_zero']:g}, "
        f"and near cap starts at {limits['near_cap_share']:.0%}. "
        f"Spend and cost per video cover the last {PILOT_DAYS} days.",
        "",
    ]
    return "\n".join(lines)


def _week_rows(weeks, unit):
    def row(label, values, show):
        cells = ["not logged" if value is None else show(value) for value in values]
        change = "–"
        if len(values) > 1 and None not in values[-2:]:
            difference = round(values[-1] - values[-2], 9)
            change = ("+" if difference > 0 else "-" if difference < 0 else "") + show(abs(difference))
        return [label, *cells, change]

    def cost(week):
        return week.spend / week.videos if week.videos and week.spend is not None else None

    return [
        row("Average watch-through (%)", [week.watch for week in weeks], "{:.1f}".format),
        row("Followers per post", [week.followers for week in weeks], "{:.1f}".format),
        row("Your hours", [week.hours for week in weeks], _amount),
        row(f"Spend ({unit})", [week.spend for week in weeks], _amount),
        row(f"Cost per video ({unit})", [cost(week) for week in weeks], _amount),
        row("Posts", [week.posts for week in weeks], str),
        row("Coaching enquiries", [week.enquiries for week in weeks], str),
    ]


def _table(header, rows):
    def line(cells):
        return "| " + " | ".join(cell.replace("|", "\\|").replace("\n", " ") for cell in cells) + " |"

    return [line(header), "|" + " --- |" * len(header), *map(line, rows)]


def _amount(value):
    return f"{value:,.2f}".removesuffix(".00")


def _day(day):
    return f"{day.day} {day:%b}"


def _span(week):
    return f"{_day(week.start)}–{_day(week.end)}"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Write the weekly channel report.")
    parser.add_argument("logs", type=Path, help="folder with settings.json and the CSV logs")
    parser.add_argument(
        "--as-of", type=date.fromisoformat, default=date.today() - timedelta(days=1), metavar="YYYY-MM-DD",
        help="last day to include (default: yesterday, the last complete day)",
    )
    parser.add_argument("--out", type=Path, help="write the report here instead of printing it")
    args = parser.parse_args(argv)
    try:
        text = render(analyse(load_logs(args.logs), args.as_of))
        if args.out:
            args.out.write_text(text, encoding="utf-8")
            print(f"Wrote {args.out}")
        else:
            print(text, end="")
    except (LogError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
