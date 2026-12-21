# Audio Channel Balance QA

A read-only PyAV example for an explicit front-left/front-right stereo stream. It decodes the selected audio stream, converts only its samples to planar float at the original rate, and reports per-channel RMS, peak and near-full-scale sample counts in fixed-length windows. It does not downmix or change the source. No NumPy needed. Mono, ambiguous channel layouts and unsupported format changes fail instead of appearing balanced.

Measurements are dBFS (not LUFS); zero amplitude is JSON `null`. Default quiet threshold is −55 dBFS RMS; if both channels are above that, a difference over 6 dB is flagged. A peak threshold of 0.9999 counts near-full-scale samples, which are cues to inspect audio, not proof of clipping, distortion or true peak. A partial tail window is reported. Timeline offsets count decoded samples and do not include timestamp gaps. The CLI refuses more than 300 seconds of decoded input rather than returning partial results. Balanced channels can still be out of phase; this is a level review, not a phase test.

```sh
python -m pip install av==17.1.0
python -m unittest -v test_audio_channel_balance_qa
python test_audio_channel_balance_qa.py --demo ./balance-demo
python audio_channel_balance_qa.py ./balance-demo/before.mov --stream 0 --window-ms 250
```

The generated MOVs use PCM with deliberate amplitudes. One starts with a muted right channel and then a near-full-scale left channel. The corrected one has equal levels in both active windows and preserves a quiet ending. Keep source material and measurements private when needed.
