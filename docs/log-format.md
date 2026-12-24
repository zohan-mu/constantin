# Log format

One folder holds `settings.json` and four CSV files. Type them by hand or export them from a spreadsheet as "CSV UTF-8". Column order does not matter and extra columns are ignored. Dates are `YYYY-MM-DD`.

**Log a zero when the answer is zero.** A week with no row counts as not logged, and the report will not guess.

## settings.json

```json
{
  "start_date": "2027-01-04",
  "monthly_cap": 100,
  "cap_unit": "GBP"
}
```

All three are required. The 100 is only an example: the cap is your decision and the tool has no default.

- `start_date`: day 1 of the pilot.
- `monthly_cap`: the most you will spend in any 30 days.
- `cap_unit`: the unit for the cap and for every amount in `spend.csv`. Credits from different tools are not worth the same, so money is the safer choice.

## posts.csv

One row per video per platform. Update the row when the numbers change; a second row for the same video and platform is an error.

| Column | Meaning |
| --- | --- |
| `date` | Day it was posted |
| `video_id` | Any short name. Use the same one on every platform, so the video is counted once in cost per video |
| `platform` | Such as `tiktok` or `youtube` |
| `views` | Kept for reference; not used in the report |
| `watch_through_pct` | Average watch-through, `45` for 45% |
| `followers_gained` | Followers gained from the post; can be negative |

Leave a number blank if you don't have it. Read every post at the same age, for example 48 hours after posting. Otherwise newer posts look worse only because they are newer.

## spend.csv

| Column | Meaning |
| --- | --- |
| `date` | Day of the spend |
| `amount` | In `cap_unit`. `0` for a week without spending |
| `tool` | Such as `ElevenLabs`; can be blank |
| `note` | Optional |

## hours.csv

| Column | Meaning |
| --- | --- |
| `date` | Day of the work |
| `hours` | Such as `1.5` |
| `activity` | Optional |

## enquiries.csv

| Column | Meaning |
| --- | --- |
| `date` | Day of the enquiry |
| `count` | Coaching enquiries that came from the channel. `0` for a week without any |
| `source` | Such as `tiktok`; can be blank |
| `note` | Optional. Leave out names and contact details |

## How the report decides

Weeks are seven-day blocks counted back from the report date, so the latest week is always complete. Trends use the last four. Run it on the same weekday each time. `--as-of` sets the last day and defaults to yesterday.

| Signal | Continue | Change format | Stop or pause |
| --- | --- | --- | --- |
| Average watch-through | Rising | Flat | Falling |
| Followers per post | Growing | Flat | Near zero |
| Time per week | Under 4 hours | 4–6 hours | Over 6 hours |
| Cost per video | Within cap | Near cap | Over cap |

- The table applies from day 30. Before that the report shows where the signals point but gives no verdict.
- A verdict needs all four signals to agree. Otherwise the report lists which way each one points.
- Watch-through and followers are plain averages per post. A week where fewer than half the posts have a number counts as missing.
- A trend is the average change per week across the four weeks (a least-squares line), so one odd week cannot decide it.
- Time is the average of the four weeks.
- Cost covers the last 30 days. Cost per video is compared with the cap divided by the videos published, which is the same test as total spend against the cap. Going over the cap is reported even when other weeks are not logged.
- Enquiries are shown but never change the verdict, because the plan's table does not include them.
- The plan has no entry for followers per post that fall without nearing zero. The report says so and counts it as change format.

### Working definitions

The plan does not put numbers on "flat", "near zero" or "near cap". These are starting values, not findings. Change any of them in `settings.json`:

```json
"thresholds": {
  "watch_flat_points": 1.0,
  "followers_flat_share": 0.1,
  "followers_near_zero": 0.5,
  "near_cap_share": 0.8
}
```

- `watch_flat_points`: watch-through moving by less than this many percentage points a week is flat.
- `followers_flat_share`: followers per post moving by less than this share of its average a week is flat.
- `followers_near_zero`: fewer followers per post than this, averaged over the last two weeks, is near zero.
- `near_cap_share`: spend from this share of the cap upwards is near the cap.
