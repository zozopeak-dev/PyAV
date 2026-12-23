# Stereo Mono-Compatibility Review

Decode a local, explicitly stereo track with PyAV and audit `(L + R) / 2` in short windows. RMS below the activity floor distinguishes quiet or single-channel windows from loss between two active channels. The reference is `(RMS(L) + RMS(R)) / 2`. `relative_mono_db: null` means no finite ratio (including exact cancellation when both channels are active). It is not a loudness, speaker, PTS or codec-quality test.

```sh
python -m pip install av numpy
python -m unittest -v test_stereo_mono_compatibility_review
python stereo_mono_compatibility_review.py local.flac --window-ms 100 --strict
```

`--stream-index` is zero-based among audio tracks. Strict exit 2 means a cancellation finding, 3 means there was no evidence from two active channels, and 0 means no cancellation observed in the tested windows. A final short window is included with its actual sample count. This tool does not modify audio or claim to reproduce every playback downmixer.
