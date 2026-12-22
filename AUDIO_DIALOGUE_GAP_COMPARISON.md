# Audio Dialogue Gap Comparison

Compare a local before/after audio export against the same explicit editorial marks. This checks decoded signal, not words or speech. Mark expected activity and pauses in a JSON array, for example:

```json
[{"id":"Opening","start_ms":0,"end_ms":200,"expected":"active"},
 {"id":"Marked pause","start_ms":200,"end_ms":400,"expected":"pause"}]
```

Install PyAV and NumPy from wheels in a clean folder outside the unbuilt PyAV source tree, with these three example files copied into that folder. Run:

```sh
python -m pip install 'av==17.1.0' numpy
python -m unittest -v test_audio_dialogue_gap_comparison
python audio_dialogue_gap_comparison.py before.nut after.nut marks.json --strict
```

Zero-based audio stream ordinal defaults to 0. Editorial time is measured on the decoded stream timestamp clock, not reset at the first audible sample. Spans are half-open. By default, any channel above -40 dBFS counts as signal, and a quiet run of 60 ms inside expected activity is flagged. Fully quiet spans marked active are also findings. An intended pause containing signal is flagged. Missing, duplicated, nonfinite, unplaceable or capped coverage is unknown, not credited as silence. If decoding ends early because of the cap or a frame has no usable sample-clock position, all spans are marked unknown conservatively. Local WAV, NUT and MOV/MP4/M4A are supported. Times occupy the first 120 seconds, with strict bounds on file size, frame count and samples scanned. Strict exit 2 indicates a measured final finding, 3 indicates unknown coverage without a measured finding, and 0 means final spans matched the marks. Source audio is untouched.
