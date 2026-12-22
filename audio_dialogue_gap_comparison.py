# SPDX-License-Identifier: BSD-3-Clause
"""Compare decoded signal against explicit editorial activity and pause spans."""
import argparse
from dataclasses import dataclass
from fractions import Fraction
import json
import math
from pathlib import Path

import av
import numpy as np

FORMATS={'.wav':'wav','.nut':'nut','.mov':'mov','.mp4':'mov','.m4a':'mov'}


def read_segments(data):
    if not isinstance(data,list) or not 1<=len(data)<=100:
        raise ValueError('Provide 1 through 100 segment rows.')
    order=[];ids=set()
    for row in data:
        label,start,end,expected=(row[k] for k in ('id','start_ms','end_ms','expected'))
        if not isinstance(label,str) or not label.strip() or label in ids or len(label)>100:
            raise ValueError('Each segment needs a distinct nonblank id of at most 100 characters.')
        if type(start) is not int or type(end) is not int or not 0<=start<end<=120_000:
            raise ValueError('Use increasing whole-millisecond boundaries within the first 120 seconds.')
        if expected not in ('active','pause'):
            raise ValueError('Expectation must be active or pause.')
        ids.add(label);order.append((start,end,label,expected))
    order.sort()
    if any(a[1]>b[0] for a,b in zip(order,order[1:])):
        raise ValueError('Expected segments must not overlap.')
    return order


def measure(frame,threshold):
    raw=frame.to_ndarray();n=len(frame.layout.channels)
    channels=raw.reshape(n,frame.samples) if frame.format.is_planar else raw.reshape(frame.samples,n).T
    if raw.dtype.kind=='i': linear=channels.astype(np.float64)/-np.iinfo(raw.dtype).min
    elif raw.dtype.kind=='u' and raw.dtype.itemsize==1: linear=(channels.astype(np.float64)-128)/128
    elif raw.dtype.kind=='f': linear=channels
    else: raise ValueError('Unsupported decoded sample format.')
    finite=np.isfinite(linear).all(axis=0)
    active=(np.abs(linear)>threshold).any(axis=0)
    return np.where(finite,np.where(active,2,1),3).astype(np.uint8)


@dataclass
class Span:
    row:tuple
    start:int
    end:int
    data:np.ndarray

    @classmethod
    def create(cls,row,rate):
        start,end=(math.ceil(Fraction(m*rate,1000)) for m in row[:2]);return cls(row,start,end,np.zeros(end-start,np.uint8))

    def add(self, sample,time):
        start,end=max(self.start,time),min(self.end,time+len(sample))
        if start<end:
            view=self.data[start-self.start:end-self.start]
            view[:]=np.where(view!=0,3,sample[start-time:end-time])

    def result(self,rate,unplaced,partial,min_run):
        start,end,name,expected=self.row
        missing=int(np.count_nonzero(self.data==0));ambiguous=int(np.count_nonzero(self.data==3));active=int(np.count_nonzero(self.data==2))
        quiet=self.data==1
        edges=np.flatnonzero(np.diff(np.r_[False,quiet,False].astype(np.int8)))
        longest=int(max(edges[1::2]-edges[::2],default=0))
        if not len(self.data) or unplaced or partial or missing or ambiguous:
            state='unknown_coverage'
        elif expected=='pause':
            state='signal_in_expected_pause' if active else 'expected_pause'
        else:
            state='unexpected_quiet_run' if longest*1000>=min_run*rate or not active else 'expected_activity'
        return {'id':name,'start_ms':start,'end_ms':end,'expected':expected,'state':state,
                'active_samples':active,'missing_samples':missing,'ambiguous_samples':ambiguous,
                'longest_decoded_quiet_ms':round(longest*1000/rate,3)}


def scan(path,segments,stream_number,threshold,min_run,cap):
    path=path.resolve(strict=True)
    fmt=FORMATS.get(path.suffix.lower())
    if not fmt or not path.is_file() or path.stat().st_size>512*1024*1024:
        raise ValueError('Use local WAV, NUT or MOV/MP4/M4A files at most 512 MiB.')
    rate=None;spans=[];unplaced=0;partial=False;scanned=0
    with av.open(str(path),mode='r',format=fmt) as handle:
        if not 0<=stream_number<len(handle.streams.audio):raise ValueError('No such audio stream.')
        stream=handle.streams.audio[stream_number]
        for n,frame in enumerate(handle.decode(stream),1):
            if not frame.samples:continue
            if n>50_000 or scanned+frame.samples>cap:partial=True;break
            scanned+=frame.samples
            if rate is None:
                rate=frame.sample_rate
                if not 1000<=rate<=192000:raise ValueError('Sample rate must be 1 through 192 kHz.')
                spans=[Span.create(s,rate) for s in segments]
            if frame.sample_rate!=rate:raise ValueError('Sample rate changed; split files into stable parts.')
            location=None if frame.pts is None or frame.time_base is None else Fraction(frame.pts)*Fraction(frame.time_base)*rate
            if location is None or location.denominator!=1:unplaced+=1;continue
            start=int(location)
            if all(start>=s.end or start+frame.samples<=s.start for s in spans):continue
            sample=measure(frame,threshold)
            for s in spans:s.add(sample,start)
    if rate is None:
        spans=[Span.create(s,1000) for s in segments]
    return {'sample_rate_hz':rate,'unplaced_frames':unplaced,'limited_scan':partial,'scanned_samples':scanned,
            'segments':[s.result(rate or 1000,unplaced,partial,min_run) for s in spans]}


def compare(before,after,segments,stream,threshold_db,min_run,cap):
    if not math.isfinite(threshold_db) or not -120<=threshold_db<=0 or not 1<=min_run<=5000 or not 1<=cap<=30_000_000:
        raise ValueError('Invalid activity threshold, quiet-run length or decode limit.')
    rows=read_segments(segments); linear=10**(threshold_db/20)
    a,b=(scan(p,rows,stream,linear,min_run,cap) for p in (before,after))
    good={'expected_activity','expected_pause'}
    states={x['state'] for x in b['segments']}
    verdict='review' if states-good-{'unknown_coverage'} else 'unknown' if 'unknown_coverage' in states else 'as_marked'
    return {'threshold_dbfs':threshold_db,'quiet_run_ms':min_run,'before':a,'after':b,'verdict':verdict}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('before','after','segments'):p.add_argument(name,type=Path)
    p.add_argument('--stream',type=int,default=0);p.add_argument('--threshold-dbfs',type=float,default=-40)
    p.add_argument('--quiet-run-ms',type=int,default=60);p.add_argument('--sample-limit',type=int,default=25_000_000)
    p.add_argument('--strict',action='store_true');a=p.parse_args(argv)
    try: r=compare(a.before,a.after,json.loads(a.segments.read_text(encoding='utf-8')),a.stream,a.threshold_dbfs,a.quiet_run_ms,a.sample_limit)
    except (OSError,ValueError,KeyError,TypeError,av.FFmpegError) as ex:p.error(str(ex))
    print(json.dumps(r,indent=2,allow_nan=False));return {'review':2,'unknown':3}.get(r['verdict'],0) if a.strict else 0


if __name__=='__main__':raise SystemExit(main())
