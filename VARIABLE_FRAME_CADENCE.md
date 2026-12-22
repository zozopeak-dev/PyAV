# Variable Frame Cadence Review

Compare adjacent decoded video frame presentation timestamps to a known export profile. For a constant-rate source, supply one interval. For a deliberate variable cadence, supply the repeating interval schedule starting with the first decoded interval. Left-to-right patterns are phase-sensitive; choose the expected pattern from the export plan, not by tuning against the file under test.

```sh
pip install av
python -m unittest -v test_variable_frame_cadence
python test_variable_frame_cadence.py --demo ./cadence-demo
python variable_frame_cadence.py ./cadence-demo/intentional-vfr.mkv --pattern-ms 40,80
python variable_frame_cadence.py ./cadence-demo/cadence-break.mkv --pattern-ms 40,80
```

Select a video stream with `--video` (default 0). Tolerance defaults to 1 ms; comparison uses exact timestamp fractions before rounding display values. Missing frame timestamps or frame time bases mark adjacent intervals unknown; the tool never bridges the gap. Repeated or decreasing times are flagged separately. A frame-limit cut cannot report a clean pass; verified divergences remain visible. `pass` is limited to the measured timestamp pattern, not bitrate, dropped-frame causes, content defects, or render smoothness. No input files are modified. Results are JSON; check `verdict`, not shell exit status, for policy outcomes.
