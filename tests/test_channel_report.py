"""Run with: python3 -m unittest discover tests"""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import channel_report as cr

START = date(2027, 1, 4)
DAY_30 = date(2027, 2, 2)
SAMPLES = ROOT / "samples"


def week_day(week, offset=0):
    """A date inside week 1-4 of the four weeks that end on day 30."""
    return DAY_30 - timedelta(days=27) + timedelta(days=7 * (week - 1) + offset)


class LogFolder(unittest.TestCase):
    """Writes a log folder whose four signals all say continue, then varies it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.settings = {"start_date": "2027-01-04", "monthly_cap": 100, "cap_unit": "GBP"}
        self.watch = [40, 43, 46, 49]
        self.followers = [2, 3, 4, 5]
        self.hours = [3, 3, 3, 3]
        self.spend = [10, 10, 10, 10]
        self.enquiries = [0, 0, 1, 2]

    def write(self, name, text):
        (self.dir / name).write_text(text, encoding="utf-8")

    def write_all(self):
        self.write("settings.json", json.dumps(self.settings))
        posts = ["date,video_id,platform,views,watch_through_pct,followers_gained"]
        spend, hours, enquiries = ["date,amount,tool,note"], ["date,hours,activity"], ["date,count,source"]
        for i in range(4):
            day = week_day(i + 1)
            for n in range(2):
                posts.append(f"{day},w{i + 1}v{n},tiktok,100,{self.watch[i]},{self.followers[i]}")
            for rows, values, tail in (
                (spend, self.spend, "ElevenLabs,voice"),
                (hours, self.hours, "filming"),
                (enquiries, self.enquiries, "tiktok"),
            ):
                if values[i] is not None:
                    rows.append(f"{day},{values[i]},{tail}")
        for name, rows in (("posts", posts), ("spend", spend), ("hours", hours), ("enquiries", enquiries)):
            self.write(f"{name}.csv", "\n".join(rows) + "\n")

    def analyse(self, as_of=DAY_30, write=True):
        if write:
            self.write_all()
        return cr.analyse(cr.load_logs(self.dir), as_of)

    def signal(self, key, **kwargs):
        return self.analyse(**kwargs).signals[key]


class WatchThrough(LogFolder):
    def test_rise_of_one_point_a_week_is_continue(self):
        self.watch = [40, 41, 42, 43]
        self.assertEqual(self.signal("watch").verdict, cr.CONTINUE)

    def test_change_just_inside_the_band_is_flat(self):
        for values in ([40, 40.9, 41.8, 42.7], [40, 39.1, 38.2, 37.3]):
            with self.subTest(values):
                self.watch = values
                self.assertEqual(self.signal("watch").verdict, cr.CHANGE)

    def test_fall_of_one_point_a_week_is_stop(self):
        self.watch = [43, 42, 41, 40]
        self.assertEqual(self.signal("watch").verdict, cr.STOP)

    def test_average_is_per_post(self):
        self.write_all()
        with open(self.dir / "posts.csv", "a", encoding="utf-8") as f:
            f.write(f"{DAY_30},extra,tiktok,9000,79,5\n")
        self.assertAlmostEqual(self.analyse(write=False).weeks[-1].watch, (49 + 49 + 79) / 3)

    def test_week_with_under_half_of_posts_measured_is_missing(self):
        self.write_all()
        with open(self.dir / "posts.csv", "a", encoding="utf-8") as f:
            for n in range(3):
                f.write(f"{DAY_30},gap{n},tiktok,,,\n")
        self.assertIsNone(self.signal("watch", write=False).verdict)


class FollowersPerPost(LogFolder):
    def test_growth_of_ten_percent_a_week_is_continue(self):
        self.followers = [17, 19, 21, 23]  # mean 20, up 2 a week
        self.assertEqual(self.signal("followers").verdict, cr.CONTINUE)

    def test_growth_under_ten_percent_a_week_is_flat(self):
        self.followers = [20, 21, 22, 23]
        self.assertEqual(self.signal("followers").verdict, cr.CHANGE)

    def test_under_half_a_follower_over_last_two_weeks_is_stop(self):
        self.followers = [5, 3, 0, 0]
        self.assertEqual(self.signal("followers").verdict, cr.STOP)

    def test_exactly_half_a_follower_is_not_near_zero(self):
        self.followers = [0, 0, 0, 1]
        self.assertEqual(self.signal("followers").verdict, cr.CONTINUE)

    def test_falling_but_not_near_zero_is_change_and_says_table_is_silent(self):
        self.followers = [20, 15, 10, 5]
        signal = self.signal("followers")
        self.assertEqual(signal.verdict, cr.CHANGE)
        self.assertIn("plan's table has no entry", signal.reading)


class TimePerWeek(LogFolder):
    def test_thresholds(self):
        for hours, expected in ((3.99, cr.CONTINUE), (4, cr.CHANGE), (6, cr.CHANGE), (6.01, cr.STOP)):
            with self.subTest(hours):
                self.hours = [hours] * 4
                self.assertEqual(self.signal("hours").verdict, expected)

    def test_unlogged_week_is_missing_not_zero(self):
        self.hours = [3, None, 3, 3]
        self.assertIsNone(self.signal("hours").verdict)

    def test_logged_zero_counts(self):
        self.hours = [0, 0, 0, 0]
        self.assertEqual(self.signal("hours").verdict, cr.CONTINUE)


class CostAgainstCap(LogFolder):
    def test_thresholds(self):
        for last, expected in ((49.99, cr.CONTINUE), (50, cr.CHANGE), (70, cr.CHANGE), (70.01, cr.STOP)):
            with self.subTest(total=30 + last):
                self.spend = [10, 10, 10, last]
                self.assertEqual(self.signal("cost").verdict, expected)

    def test_spend_on_days_one_and_two_counts_towards_the_cap(self):
        self.write_all()
        with open(self.dir / "spend.csv", "a", encoding="utf-8") as f:
            f.write(f"{START},61,Descript,\n")
        self.assertEqual(self.signal("cost", write=False).verdict, cr.STOP)

    def test_one_video_on_two_platforms_is_one_video(self):
        self.write_all()
        with open(self.dir / "posts.csv", "a", encoding="utf-8") as f:
            f.write(f"{DAY_30},w4v0,youtube,100,49,5\n")
        result = self.analyse(write=False)
        self.assertEqual(result.cost_per_video, 40 / 8)

    def test_unlogged_week_is_missing(self):
        self.spend = [10, None, 10, 10]
        self.assertIsNone(self.signal("cost").verdict)

    def test_over_cap_is_known_even_with_an_unlogged_week(self):
        self.spend = [101, None, 0, 0]
        self.assertEqual(self.signal("cost").verdict, cr.STOP)

    def test_zero_cap(self):
        self.settings["monthly_cap"] = 0
        for amount, expected in ((0, cr.CONTINUE), (0.01, cr.STOP)):
            with self.subTest(amount):
                self.spend = [amount, 0, 0, 0]
                self.assertEqual(self.signal("cost").verdict, expected)


class Verdict(LogFolder):
    def test_all_agree(self):
        self.assertEqual(self.analyse().verdict, cr.CONTINUE)

    def test_one_dissenting_signal_gives_no_verdict(self):
        self.hours = [5, 5, 5, 5]
        result = self.analyse()
        self.assertIsNone(result.verdict)
        self.assertIn("signals disagree", result.headline)

    def test_missing_signal_gives_no_verdict(self):
        self.hours = [3, 3, 3, None]
        result = self.analyse()
        self.assertIsNone(result.verdict)
        self.assertIn("data is missing", result.headline)

    def test_no_verdict_before_day_30(self):
        result = self.analyse(as_of=DAY_30 - timedelta(days=1))
        self.assertIsNone(result.verdict)
        self.assertIn("day 29 of 30", result.headline)

    def test_enquiries_are_shown_but_do_not_change_the_verdict(self):
        self.enquiries = [None] * 4
        result = self.analyse()
        self.assertEqual(result.verdict, cr.CONTINUE)
        self.assertIsNone(result.weeks[0].enquiries)

    def test_rows_after_the_report_date_are_ignored(self):
        self.write_all()
        with open(self.dir / "spend.csv", "a", encoding="utf-8") as f:
            f.write(f"{DAY_30 + timedelta(days=1)},500,Descript,\n")
        self.assertEqual(self.analyse(write=False).spend, 40)


class Loading(LogFolder):
    def assert_rejected(self, pattern):
        with self.assertRaisesRegex(cr.LogError, pattern):
            cr.load_logs(self.dir)

    def test_required_settings_have_no_default(self):
        for key in ("monthly_cap", "start_date", "cap_unit"):
            with self.subTest(key):
                self.write_all()
                kept = {k: v for k, v in self.settings.items() if k != key}
                self.write("settings.json", json.dumps(kept))
                self.assert_rejected(key)

    def test_bad_caps(self):
        for cap in (None, "100", -1, True, float("nan")):
            with self.subTest(cap):
                self.settings["monthly_cap"] = cap
                self.write_all()
                self.assert_rejected("monthly_cap")

    def test_unknown_threshold(self):
        self.settings["thresholds"] = {"near_cap": 0.9}
        self.write_all()
        self.assert_rejected("near_cap")

    def test_threshold_can_be_changed(self):
        self.settings["thresholds"] = {"near_cap_share": 0.4}
        self.assertEqual(self.signal("cost").verdict, cr.CHANGE)

    def test_bad_rows_name_file_and_line(self):
        for file, row, pattern in (
            ("hours", "05/01/2027,3,x", r"hours\.csv line 6.*YYYY-MM-DD"),
            ("hours", "2027-01-05,nan,x", r"hours\.csv line 6.*hours"),
            ("spend", "2027-01-05,-4,x,", r"spend\.csv line 6.*amount"),
            ("spend", "2027-01-05,,x,", r"spend\.csv line 6.*amount"),
            ("enquiries", "2027-01-05,1.5,x", r"enquiries\.csv line 6.*count"),
            ("posts", "2027-01-05,z,tiktok,1,0.45,1", r"posts\.csv line 10.*45 for 45%"),
            ("posts", "2027-01-05,w1v0,TikTok,1,45,1", r"posts\.csv line 10.*already"),
            ("posts", "2027-01-05,,tiktok,1,45,1", r"posts\.csv line 10.*video_id"),
        ):
            with self.subTest(row):
                self.write_all()
                with open(self.dir / f"{file}.csv", "a", encoding="utf-8") as f:
                    f.write(row + "\n")
                self.assert_rejected(pattern)

    def test_missing_column(self):
        self.write_all()
        self.write("hours.csv", "date,activity\n")
        self.assert_rejected(r"hours\.csv.*hours")

    def test_spreadsheet_exports_are_accepted(self):
        self.write_all()
        self.write("hours.csv", "\ufeffDate,Hours,Activity\n" + "".join(f"{week_day(w)},3,x\n" for w in range(1, 5)) + ",,\n")
        with open(self.dir / "posts.csv", "a", encoding="utf-8") as f:
            f.write(f'{DAY_30},big,tiktok,"12,400",49%,5\n')
        logs = cr.load_logs(self.dir)
        self.assertEqual(len(logs.hours), 4)
        self.assertEqual((logs.posts[-1].views, logs.posts[-1].watch), (12400, 49))

    def test_missing_file_is_missing_data(self):
        self.write_all()
        (self.dir / "hours.csv").unlink()
        self.assertIsNone(self.signal("hours", write=False).verdict)


class CommandLine(LogFolder):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cr.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def test_writes_report_file(self):
        self.write_all()
        target = self.dir / "report.md"
        self.assertEqual(self.run_cli(self.dir, "--as-of", DAY_30, "--out", target)[0], 0)
        self.assertIn("Continue", target.read_text(encoding="utf-8"))

    def test_missing_cap_exits_with_message_and_no_report(self):
        del self.settings["monthly_cap"]
        self.write_all()
        code, out, err = self.run_cli(self.dir, "--as-of", DAY_30)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("monthly_cap", err)

    def test_date_before_the_pilot_is_an_error(self):
        self.write_all()
        code, _, err = self.run_cli(self.dir, "--as-of", "2027-01-03")
        self.assertEqual(code, 2)
        self.assertIn("starts on 2027-01-04", err)

    def test_first_days_report_without_a_full_week(self):
        self.write_all()
        code, out, _ = self.run_cli(self.dir, "--as-of", "2027-01-05")
        self.assertEqual(code, 0)
        self.assertIn("day 2 of 30", out)

    def test_table_cells_cannot_break_the_report(self):
        self.write_all()
        with open(self.dir / "spend.csv", "a", encoding="utf-8") as f:
            f.write(f"{DAY_30},1,A|B,\n")
        self.assertIn(r"A\|B", self.run_cli(self.dir, "--as-of", DAY_30)[1])


class Samples(unittest.TestCase):
    EXPECTED = {
        "continue": "Continue",
        "change": "Change format",
        "stop": "Stop or pause",
        "disagree": "No verdict: the signals disagree",
        "missing-data": "No verdict: data is missing",
    }

    def test_samples_match_their_reports(self):
        for name, headline in self.EXPECTED.items():
            with self.subTest(name):
                folder = SAMPLES / name
                report = cr.render(cr.analyse(cr.load_logs(folder), DAY_30))
                self.assertIn(f"**{headline}", report)
                self.assertEqual(report, (folder / "report.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
