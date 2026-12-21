# Display Geometry QA

Inspect a local video's decoded size and calculated display shape before handing it off. The report distinguishes the decoder's coded dimensions (if available), unrotated frame dimensions, sample aspect ratio, rotation metadata and final display orientation. It does not rotate or re-encode the media.

```sh
python -m pip install 'av==17.1.0'
python display_geometry_qa.py clip.mov --orientation portrait --aspect 9:16 \
  --require-baked --json geometry.json --html geometry.html
```

`--require-baked` flags rotation metadata even if the computed display is correct. Omit it when the delivery allows an ordinary metadata-based quarter-turn. `--expect-decoded 1080x1920` separately requires an exact size before rotation. `--tolerance-pct` defaults to 1% relative to the stated aspect. If the decoder has no positive sample aspect, the report labels the 1:1 fallback as assumed. Mirrors, non-quarter-turns, scale, perspective and an unresolved legacy rotate tag are treated as unverified, not accepted as an upright delivery.

By default, the first 12 decoded frames are sampled from video slot 1 (attached cover pictures excluded). Use `--frames` up to 120 and `--slot` for another video stream. This is not whole-file verification, a crop audit, or a check of how every player applies metadata. It accepts local MP4, MOV, M4V, MKV and WebM files up to 2 GiB. Open the HTML report locally and pick new output names. Exit status is 0 for no sampled findings, 1 when review is needed, and 2 for invalid input or failure.

## Reproduce the test clips

```sh
python -m unittest -v test_display_geometry_qa
python test_display_geometry_qa.py --demo ./display-geometry-demo
```

The trial writes and decodes generated MOV clips locally. The wide export fails the portrait brief; the rotated export displays in portrait but fails a baked-upright rule; the native 180×320 portrait clip passes. Open the three HTML reports beside those clips. Their rectangles are calculated from actual decoded geometry, not extracted video stills.
