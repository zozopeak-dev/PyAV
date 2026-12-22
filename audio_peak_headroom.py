"""Measure decoded per-channel sample peaks in a local audio stream."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path

import av
import numpy as np


def dbfs(linear: float) -> float | None:
    return 20 * math.log10(linear) if linear > 0 else None


def channel_rows(frame) -> np.ndarray:
    """Return normalized float samples in (channels, samples) order."""
    raw = frame.to_ndarray()
    channels = len(frame.layout.channels)
    rows = raw.reshape(channels, frame.samples) if frame.format.is_planar else raw.reshape(frame.samples, channels).T
    if rows.dtype.kind == 'u' and rows.dtype.itemsize == 1:
        return (rows.astype(np.float64) - 128) / 128
    if rows.dtype.kind == 'i':
        return rows.astype(np.float64) / -np.iinfo(rows.dtype).min
    if rows.dtype.kind == 'f':
        return rows.astype(np.float64, copy=False)
    raise ValueError(f'Unsupported decoded sample format: {rows.dtype}')


@dataclass
class Peak:
    magnitude: float = 0.0
    location: int | None = None
    finite: int = 0
    unknown: int = 0

    def add(self, data: np.ndarray, offset: int):
        valid = np.isfinite(data)
        self.finite += int(np.count_nonzero(valid))
        self.unknown += len(data) - int(np.count_nonzero(valid))
        if not valid.any():
            return
        magnitudes = np.where(valid, np.abs(data), -1)
        index = int(np.argmax(magnitudes))
        if magnitudes[index] > self.magnitude:
            self.magnitude = float(magnitudes[index])
            self.location = offset + index

    def result(self, ceiling: float, quiet: float, truncated: bool) -> dict:
        measured = dbfs(self.magnitude)
        if measured is not None and measured > ceiling:
            state = 'above_ceiling'
        elif self.unknown or truncated or not self.finite:
            state = 'unknown'
        elif measured is None or measured <= quiet:
            state = 'silent_or_below_floor'
        else:
            state = 'within_ceiling'
        return dict(state=state, peak_dbfs=None if measured is None else round(measured, 6),
                    headroom_to_sample_full_scale_db=None if measured is None else round(-measured, 6),
                    peak_sample_index=self.location, finite_samples=self.finite, nonfinite_samples=self.unknown)


def analyze(path: Path, ordinal: int, ceiling: float, quiet: float, max_samples: int) -> dict:
    if not math.isfinite(ceiling) or not math.isfinite(quiet) or not -180 <= quiet < ceiling <= 0:
        raise ValueError('Expected -180 <= quiet floor < ceiling <= 0 dBFS.')
    if not 1 <= max_samples <= 100_000_000:
        raise ValueError('Sample cap must be between 1 and 100,000,000 per channel.')
    scanned = 0
    rate = None
    labels = []
    metrics = []
    truncated = False
    with av.open(str(path), mode='r') as c:
        if not 0 <= ordinal < len(c.streams.audio):
            raise ValueError('No audio stream at the selected audio ordinal.')
        stream = c.streams.audio[ordinal]
        for frame in c.decode(stream):
            if not frame.samples:
                continue
            if scanned >= max_samples:
                truncated = True
                break
            layout = [ch.name for ch in frame.layout.channels]
            if not metrics:
                labels, rate = layout, frame.sample_rate
                metrics = [Peak() for _ in labels]
            if labels != layout or rate != frame.sample_rate:
                raise ValueError('Channel layout or sample rate changed inside the stream; review each stable segment separately.')
            frame_rows = channel_rows(frame)
            length = min(frame.samples, max_samples-scanned)
            for i, values in enumerate(frame_rows):
                metrics[i].add(values[:length], scanned)
            scanned += length
            if length < frame.samples:
                truncated = True
                break
    rows = [dict(channel=label, ordinal=i, **m.result(ceiling, quiet, truncated)) for i,(m,label) in enumerate(zip(metrics,labels))]
    states = {r['state'] for r in rows}
    verdict = ('review' if 'above_ceiling' in states else 'unknown' if not rows or 'unknown' in states
               else 'silent_or_below_floor' if states == {'silent_or_below_floor'} else 'within_ceiling')
    return dict(audio_stream=ordinal, sample_rate_hz=rate, samples_scanned_per_channel=scanned, truncated=truncated,
                ceiling_dbfs=ceiling, quiet_floor_dbfs=quiet, verdict=verdict, channels=rows)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('audio',type=Path)
    p.add_argument('--stream',type=int,default=0,help='Zero-based ordinal among audio streams')
    p.add_argument('--ceiling-dbfs',type=float,default=-3.0)
    p.add_argument('--quiet-floor-dbfs',type=float,default=-90.0)
    p.add_argument('--max-samples',type=int,default=10_000_000)
    p.add_argument('--strict',action='store_true',help='Exit 2 for a measured over-ceiling peak, 3 if measurement is unknown')
    a=p.parse_args()
    try:
        result=analyze(a.audio,a.stream,a.ceiling_dbfs,a.quiet_floor_dbfs,a.max_samples)
    except (OSError,ValueError,av.FFmpegError) as e:
        p.error(str(e))
    print(json.dumps(result,indent=2,allow_nan=False))
    return {'review':2,'unknown':3}.get(result['verdict'],0) if a.strict else 0


if __name__=='__main__':
    raise SystemExit(main())
