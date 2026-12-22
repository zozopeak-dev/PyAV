# Audio peak headroom

Inspect a local audio file's decoded **sample peaks**, per channel, against a chosen ceiling and quiet floor. No file is modified. This is not a true-peak, clipping reconstruction, or loudness measurement. Intersample peaks are not estimated.

With an installed PyAV wheel, copy the two example Python files outside the PyAV clone first so the unbuilt `av/` source tree cannot shadow the installed package. From the checked-out branch:

```sh
mkdir -p ../audio-peak-example
cp audio_peak_headroom.py test_audio_peak_headroom.py ../audio-peak-example/
cd ../audio-peak-example
python -m pip install av numpy
python -m unittest -v test_audio_peak_headroom
python audio_peak_headroom.py mix.mov --ceiling-dbfs -3 --quiet-floor-dbfs -90 --strict
```

`--stream` is an audio stream ordinal, zero-based and independent of video streams. Packed PCM is separated into channels and planar PCM is read as channel planes. Signed samples use the negative full-scale magnitude, unsigned 8-bit PCM is centered at 128, and floats can exceed full scale. Peaks and locations are reported from decoded samples (0-based per channel; not packet timestamps). A null peak level is digital zero or no finite measured peak; look at the channel state and sample counts. A level at or below the floor is `silent_or_below_floor`, not a completeness error, and a level exactly at ceiling is allowed.

A scan curtailed by `--max-samples` or contaminated by nonfinite samples cannot certify a pass. A measured peak above ceiling remains a finding even when a later part of that stream is unknown. A stream with no decodable samples is unknown, and a changing sample rate or channel layout fails with a diagnostic. `--strict` exits 2 for a measured over-ceiling peak, 3 when unknown, and 0 for a complete within-ceiling or below-floor result. Invalid input also exits 2 with diagnostics rather than a JSON report.
