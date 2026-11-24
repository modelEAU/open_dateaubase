# Demo recordings

Playwright scripts that walk the demo stack and record a video of each walkthrough.

| Script | Walkthrough |
| --- | --- |
| `sb1_stream_and_tag.py` | One stream across a sensor swap; where it has been |
| `sb2_swap_vs_move.py` | Changing wiring versus changing location; two streams on one sensor |
| `sb3_derived_series.py` | Derived series and the recipe behind each |
| `sb4_calibration_validation.py` | Calibration and validation history of an ammonium sensor |
| `sb5_sensor_pedigree.py` | Everything that happened to one turbidity probe |
| `sb6_labels_vs_comments.py` | Labels and comments, filed at the level they belong to |

## Run

Needs `ffmpeg` on the PATH (the WebM Playwright records is re-encoded as a compressed MP4).
The demo stack must be up with the demo seed loaded (app on `http://localhost:8521` by default).

```bash
uv run python scripts/recordings/sb1_stream_and_tag.py
```

| Flag | Effect |
| --- | --- |
| `--out DIR` | Where the video goes, as `sbN.mp4` (default: `<system temp>/dateaubase_recordings`) |
| `--fast` | No slow motion and minimal pauses |
| `--headless` | No visible browser window |
| `--shots DIR` | Also save a screenshot at each step |
| `--app-url URL` | App address (also `DEMO_APP_URL`) |

Record at full pace with a window: no flags. Check a script quickly: `--headless --fast`.

## Nothing is saved

The scripts only read. Wizards stop on the review page and the button that would
save (Confirm, Record, Save as derived series) is highlighted, never clicked.
