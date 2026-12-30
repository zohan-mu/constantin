from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from . import breakdown
from .sample import build_sample
from .spec import write_spec

HERE = Path(__file__).parent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m reference_breakdown", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    measure = commands.add_parser("measure", help="measure the videos and save stills")
    measure.add_argument("list", type=Path, help="text file of `video.mp4 | why I like it` lines")
    spec = commands.add_parser("spec", help="draft the editing spec from the filled-in sheet")
    sample = commands.add_parser("sample", help="rebuild the sample output from generated clips")
    for command, folder in ((measure, "work"), (spec, "work"), (sample, "sample")):
        command.add_argument("--out", type=Path, default=HERE / folder,
                             help=f"results folder (default: reference_breakdown/{folder})")
    args = parser.parse_args(argv)

    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        print("ffmpeg is not installed. See reference_breakdown/README.md.", file=sys.stderr)
        return 2
    try:
        if args.command == "sample":
            build_sample(args.out)
            print(f"Sample written to {args.out}")
            return 0
        if args.command == "measure":
            references = breakdown.read_references(args.list)
            breakdown.read_judgements(args.out)  # stop on a bad sheet before the slow part
            data = breakdown.measure_all(references, args.out)
            rows = breakdown.add_blank_judgements(args.out, data["videos"])
            page = breakdown.write_breakdown(args.out, data, rows)
            print(f"Look at {page}, fill in {args.out / 'judgements.csv'}, then run `spec`.")
            return 1 if data["failed"] else 0
        data = breakdown.load_breakdown(args.out)
        rows = breakdown.read_judgements(args.out)
        breakdown.write_breakdown(args.out, data, rows)
        print(f"Draft spec written to {write_spec(args.out, data, rows)}")
        return 0
    except breakdown.InputError as error:
        print(error, file=sys.stderr)
        return 2
