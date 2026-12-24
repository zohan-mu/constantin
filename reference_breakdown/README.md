# Reference breakdown

Measures the videos you like, collects your judgement on the rest, and drafts an editing spec from
the patterns they share. This is steps 2 and 3 of the editing taste method in the launch plan.

[`sample/`](sample) shows the output. It is **sample data** made from generated clips: see its
[breakdown](sample/breakdown.md) and [draft spec](sample/editing_spec.draft.md).

## Set up

You need Python 3.10 or newer and ffmpeg 5.1 or newer. Run everything from the repository's top
folder.

```sh
pip install -r reference_breakdown/requirements.txt
```

## Use

1. Put the video files in `reference_breakdown/references/`. The tool reads files, not links.
2. Next to them, write `references.txt` with one line per video:

   ```
   serve-reset.mp4 | why this one works for me
   night-court.mp4 | why this one works for me
   ```

3. Measure them:

   ```sh
   python -m reference_breakdown measure reference_breakdown/references/references.txt
   ```

4. Open `reference_breakdown/work/breakdown.md` to see the measurements and stills. Then fill in
   `work/judgements.csv` in any spreadsheet app, using the values below.
5. Draft the spec, which is written to `work/editing_spec.draft.md`:

   ```sh
   python -m reference_breakdown spec
   ```

You can measure again after adding videos. Answers already in `judgements.csv` are kept.

`references/` and `work/` are ignored by git. This repository is public, and the videos and stills
belong to the people who made them.

## What is measured

| Value | How |
|---|---|
| Length | First frame to last frame |
| Cuts per 10 seconds | Hard cuts, found by comparing each frame with the one before |
| Time to first cut | From the first frame |
| Music sync | Distance from each cut to the nearest beat, and the share within 70 ms |

Read the music sync share against the "expected by chance" figure beside it. At 120 bpm, 28% of cuts
land within 70 ms of a beat even when the editor ignored the music.

## What you judge

These need a person looking at the stills, so the tool leaves them blank.

| Column | Values |
|---|---|
| `hook_type` | `action_moment`, `result_first`, `question`, `bold_statement`, `text_on_screen`, `person_to_camera`, `calm_atmosphere` |
| `caption_style` | `none`, `full_sentences`, `short_phrases`, `word_by_word`, `highlighted_words`, `title_only` |
| `caption_position` | `none`, `top`, `centre`, `lower_third`, `bottom`, `varies` |
| `ending_type` | `payoff`, `loop`, `call_to_action`, `end_card`, `abrupt_stop`, `fade_to_black` |
| `filled_by` | Who made the call |
| `notes` | Anything else |

If nothing fits, write `other: ` and your own words.

## Limits

- Dissolves, wipes and fades are not counted as cuts. Cuts hidden in a whip pan can be missed.
- A cut between two nearly identical pictures, such as a small jump cut, can be missed.
- Beats are found in the whole soundtrack. Under speech or loud court sound the tool may report no
  steady beat. It can also settle on the wrong tempo, most often above 150 bpm, so check the bpm
  shown if you know the song.
- Accuracy has been tested on generated clips only. Check the first few real videos by eye.

## Tests and sample

```sh
pip install -r reference_breakdown/requirements-dev.txt
python -m pytest reference_breakdown
python -m reference_breakdown sample   # rebuilds sample/
```
