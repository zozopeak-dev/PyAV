# Python Edit Cut List QA

Validate an editing cut list against locally delivered MOV or MP4 files. PyAV decodes video presentation timestamps, verifies an exact constant frame grid, and checks each range against the actual number of decoded frames. The tool flags declared-rate mismatches, missing/unreadable sources, empty/reversed or out-of-bounds cuts, and duplicated or overlapping source segments. It never writes to the media folder or renders a new edit.

```sh
python edit_cut_list_qa.py ./media cuts.csv --html review.html \
  --json details.json --csv handoff.csv --strict
```

```csv
cut_id,clip,fps,in_frame,out_frame
intro,timeline-24.mp4,24,0,24
scene,timeline-ntsc.mp4,30000/1001,0,60
```

Ranges are zero-based and half-open: in is inclusive, out is exclusive, and out can equal the decoded frame count. Use `30000/1001`, not decimal `29.97`, for exact NTSC-derived rates. Frame zero means the first frame PyAV decodes in presentation order regardless of its absolute PTS. For two passing cuts above the exact total is `1501/500` seconds (3.002 s). The CSV and JSON keep rational durations and add contiguous sequence offsets on a passing run; a blocked run exports review data only and withholds those offsets. Offsets are calculated in cut-list order, without modeling any transitions, audio, retiming or sequence FPS. Do not use this CSV as a native EDL.

The default gate fails on blockers. Expected source reuse can still be reviewed; use `--strict` to fail on warnings too. Exit codes: 0 pass, 1 QA blocked, 2 invalid input/report error. Bounds: up to 500 rows, 30 clips, 2 GB per clip, 30,000 decoded frames per clip and 150,000 frames per run. Assumes exactly one real video stream, intact and constant-rate source clips and local relative paths. VFR, missing timestamps and uncertain grids require review; they are not silently approximated. Intended for short delivery and QA batches, not decoding long feature-length media.

Run in a virtual environment with PyAV installed. The synthetic demo also needs `ffmpeg` with `libx264` to generate clips. Retains the upstream BSD-3-Clause license.

```sh
python -m unittest -v edit_cut_list_qa_test.py
python edit_cut_list_qa_test.py --demo /tmp/cut-list-demo
```
