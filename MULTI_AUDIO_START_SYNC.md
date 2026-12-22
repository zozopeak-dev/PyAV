# Multi-Audio Start Sync Review

Read a local media file with PyAV and compare the first nonempty decoded audio frame from each selected stream. Audio slots are zero-based among audio streams, not container stream indices. Enter expected signed offsets relative to one reference slot. The tool combines each frame's PTS with its own time base using rational arithmetic, then checks the signed offset against an inclusive tolerance. The displayed output is rounded after comparison.

It reports `unknown clock` for a missing first clock, missing reference clock, or no frame found within the bounded packet scan. It never skips an unclocked first frame to pretend a later clock is the start. It does not estimate audible onset or align waveforms. Codec priming, edit lists or container timestamps can affect measurements; verify with the playback or editing pipeline that matters. The file is not altered.

```sh
python -m pip install av==17.1.0
python -m unittest -v test_multi_audio_start_sync
python test_multi_audio_start_sync.py --demo ./audio-sync-demo
python multi_audio_start_sync.py ./audio-sync-demo/early.mov --reference 0 --track 1=120 --tolerance-ms 10
```

Pass `--track SLOT=OFFSET_MS` repeatedly to compare more streams. The demo uses 48 kHz and 44.1 kHz PCM. One track starts 40 ms after the reference instead of the intended 120 ms; the second fixture starts at the intended offset. No resampling or resync is done.
