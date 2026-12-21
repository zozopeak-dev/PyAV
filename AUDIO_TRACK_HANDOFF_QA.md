# Audio Track Handoff QA

Verify how audio is assigned and timed in one local MP4 or MOV. PyAV decodes the video and audio, checks sample rate and channel layout, and reports how each audio stream's decoded start and end compare with video. It flags gaps/overlaps greater than one audio timing tick and unexpected streams. It does not inspect loudness, dialogue, lip sync or mix content.

```json
{"tolerance_ms":20,"tracks":[{"audio_slot":1,"role":"program","layout":"stereo","sample_rate":48000},{"audio_slot":2,"role":"voice","layout":"mono","sample_rate":48000}]}
```

```sh
python audio_track_handoff_qa.py delivery.mov delivery-spec.json --html review.html --json review.json --csv assignments.csv
```

Audio slots are one-based among the file's audio streams in demux order. The video must have exactly one non-cover video stream and measurable frame boundaries. Decoded AAC padding and other codec delay can affect measured ends; choose a tolerance appropriate for the intended workflow and inspect mismatches. Output is an assignment CSV, not an edit or media file. On a blocked run the CSV is withheld; give a fresh path to avoid mistaking an old CSV for a current result. There are bounds of 12 audio tracks, 150,000 decoded frames total and 2 GB per input. Use short clips. Exit 0 pass, 1 failed QA, 2 invalid input or I/O error. Tested using PyAV 17.1.0; the demo needs FFmpeg with libx264 and PCM support. The upstream BSD-3-Clause license is retained.

```sh
python -m unittest -v audio_track_handoff_qa_test.py
python audio_track_handoff_qa_test.py --demo /tmp/audio-handoff-demo
```
