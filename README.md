# constantin
zohan-mu support

## Weekly channel report

`channel_report.py` reads a folder of log files for the tennis and mindfulness channel and writes a one-page report. It applies the day-30 table from the [launch plan](https://claude.ai/artifact/3cR4UGnnjN7wZdxPhC2y93): continue, change format, or stop or pause. When signals disagree or data is missing, it says so and gives no verdict.

It needs Python 3.10 or later and nothing else.

```sh
python3 channel_report.py samples/continue --as-of 2027-02-02
python3 channel_report.py logs --out logs/report.md
```

Keep your own logs in `logs/`, which git ignores because this repository is public. [docs/log-format.md](docs/log-format.md) describes the files and the rules. `samples/` holds made-up logs for each outcome with the report they produce.

Run the tests with `python3 -m unittest discover tests`.
