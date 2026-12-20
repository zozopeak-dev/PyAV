# Media Handoff QA

An offline PyAV workflow that checks a delivery folder against a manifest before editors hand it off. It combines asset inventory, stream metadata, delivery requirements, SHA-256 integrity checks, duplicate detection, and portable HTML/JSON reports. No files are modified or uploaded by the audit. Keep reports outside the delivery folder.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install 'av==17.1.0'
python media_handoff_qa.py delivery handoff.json --html report.html --json report.json
```

Example manifest:

```json
{
  "version": 1,
  "label": "Vertical campaign handoff",
  "assets": [
    {"path":"exports/cut.mp4","kind":"video","width":1080,"height":1920,"fps":"30000/1001","video_codec":"h264","audio":"require","audio_hz":48000,"min_seconds":9.9,"max_seconds":30.1},
    {"path":"exports/mix.wav","kind":"audio","audio_hz":48000},
    {"path":"exports/captions.srt","kind":"file","max_bytes":100000}
  ]
}
```

Each asset needs `path` and `kind`. Supported optional fields: width, height, fps (integer or fraction), fps_tolerance (default 0.01 FPS), min_seconds, max_seconds, video_codec (PyAV name), audio (`require` or `forbid`), audio_hz, max_bytes and sha256 (64 hex digits). File-only assets are checked for existence, size, integrity and duplication, not content validity. Supported media suffixes: MP4, MOV, M4V, MKV, WEBM, WAV, FLAC, MP3. Exit code 0 means pass; 1 means blocked by a mismatch; 2 means invalid configuration or report I/O failure. `--strict` also blocks on duplicate warnings.

This is a stream-metadata and integrity check, not a full playback test. It uses the first non-cover video stream and first audio stream, compares average reported FPS and container duration, and does not assess VFR, rotation/display orientation, loudness, caption text, color, or visual quality. Use approved local inputs and current PyAV/FFmpeg builds; reports are private if they contain client filenames or checksums.

## Run the included scenarios

The synthetic fixture generator requires an FFmpeg CLI with libx264 and AAC encoding. The audit itself uses PyAV and does not invoke the FFmpeg CLI.

```sh
python -m unittest -v media_handoff_qa_test.py
python media_handoff_qa_test.py --demo /tmp/media-handoff-demo
```

Open `blocked.html` and `ready.html`. It makes real two-second synthetic exports, including a horizontal/mute clip and missing caption file, then checks a corrected delivery. Tested with Python 3.10 and PyAV 17.1.0. Upstream BSD license notice retained.
