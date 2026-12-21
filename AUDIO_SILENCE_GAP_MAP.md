# Audio Silence & Gap Map

Review a local audio stream before editing. The report keeps quiet decoded audio separate from missing timestamp spans, overlapping decoded timing and frames without a clock. The source is not changed.

```sh
python -m pip install 'av==17.1.0'
python audio_silence_gap_map.py delivery.mov --slot 1 --window-ms 20 \
  --threshold-dbfs -45 --min-ms 100 --timing-tolerance-ms 1 \
  --json audio-map.json --html audio-map.html
```

The audio slot is one-based, ordered by the input container. Supported local containers: WAV, FLAC, NUT, MP4/MOV/M4A, MKV/MKA. Use new output paths. The scan is bounded to the first 200,000 decoded frames, 15 minutes of sample data and 2 GiB of input; if it exceeds a limit it does not write a partial report.

- **Measured silence:** Uninterrupted decoded windows whose peak on every channel is at or below the dBFS threshold, long enough to meet the minimum duration. This is not speech detection or integrated loudness measurement. Edges are window-quantized; partial windows at breaks use actual sample length.
- **Timestamp gap or overlap:** The difference between expected decoded time and the next frame timestamp exceeds the largest of the configured tolerance, one timestamp tick and half a sample. Times are relative to the container's clock, not normalized to the first frame. This does not infer expected head or tail gaps. Frames without timestamps break the timed run and are counted separately instead of being treated as silence.

Open the HTML report locally. Container timing and codec delay may differ from editorial intent, so use the map to decide what to inspect, not as an automatic edit list.

## Actual offline trial

```sh
python -m unittest -v test_audio_silence_gap_map
python test_audio_silence_gap_map.py --demo ./audio-gap-demo
```

The demo encodes invented PCM into two NUT files and runs the real decoder. Both contain silence from 200 to 400 ms. The first omits samples from 600 to 800 ms, so it has a timestamp gap; the second supplies continuous audio there, so only the intentional silence remains. Open `gap.html` and `continuous.html` to compare. No network services or input clips are needed.
