# SPDX-License-Identifier: BSD-3-Clause
"""Map time-coded silence and timestamp gaps in a local audio stream using PyAV."""
import argparse
from fractions import Fraction
from html import escape
import json
from math import isfinite
from pathlib import Path

import av

FORMATS={'.wav':'wav','.flac':'flac','.m4a':'mov','.mp4':'mov','.mov':'mov',
         '.mkv':'matroska','.mka':'matroska','.nut':'nut'}
SAMPLES={'u8':('B',128,128),'s16':('h',32768,0),'s32':('i',2147483648,0),
         's64':('q',9223372036854775808,0),'flt':('f',1,0),'dbl':('d',1,0)}


def db_peak(data,fmt,start,count,channels):
    is_planar=fmt.endswith('p'); kind=fmt.removesuffix('p')
    if kind not in SAMPLES:raise ValueError(f'Unsupported decoded sample format: {fmt}')
    type_,scale,zero=SAMPLES[kind]; width=1 if is_planar else channels
    maximum=0
    for plane in data:
        sample=memoryview(plane).cast(type_)[start*width:(start+count)*width]
        if len(sample)!=count*width:raise ValueError('Decoded sample buffer is shorter than reported')
        for value in sample:
            if kind in ('flt','dbl') and not isfinite(value):raise ValueError('Non-finite decoded audio sample')
            maximum=max(maximum,abs(value-zero))
    return maximum/scale


class Detector:
    def __init__(self,rate,window_ms,min_ms,threshold_db,tolerance_ms):
        self.rate=rate;self.window=max(1,round(Fraction(window_ms*rate,1000)))
        self.min_len=Fraction(min_ms,1000);self.amplitude=10**(threshold_db/20)
        self.tolerance=Fraction(tolerance_ms,1000)
        self.start=None;self.total=0;self.used=0;self.peak=0;self.quiet=None
        self.events=[];self.frames=0;self.known=0;self.unknown_frames=0;self.unknown_samples=0

    def timestamp(self,index):return self.start+Fraction(index,self.rate)

    def event(self,kind,a,b):
        self.events.append(dict(kind=kind,start_ms=round(float(a*1000),3),end_ms=round(float(b*1000),3),duration_ms=round(float((b-a)*1000),3)))

    def stop_quiet(self,end):
        if self.quiet is not None and end-self.quiet>=self.min_len:self.event('measured silence',self.quiet,end)
        self.quiet=None

    def finish_window(self):
        begin=self.timestamp(self.total-self.used)
        if self.peak<=self.amplitude:
            if self.quiet is None:self.quiet=begin
        else:self.stop_quiet(begin)
        self.used=0;self.peak=0

    def finish_segment(self):
        if self.start is None:return
        if self.used:self.finish_window()
        self.stop_quiet(self.timestamp(self.total))
        self.start=None;self.total=0

    def frame(self,frame):
        self.frames+=1
        if not frame.samples:return
        if frame.sample_rate!=self.rate:raise ValueError('Sample rate changed mid-stream; scan separately')
        if frame.pts is None or frame.time_base is None:
            self.finish_segment();self.unknown_frames+=1;self.unknown_samples+=frame.samples;return
        at=frame.pts*Fraction(frame.time_base)
        span=Fraction(frame.samples,self.rate)
        self.known+=frame.samples
        if self.start is not None:
            expect=self.timestamp(self.total)
            tolerance=max(self.tolerance,Fraction(frame.time_base),Fraction(1,2*self.rate))
            if abs(at-expect)>tolerance:
                self.finish_segment()
                if at>expect:self.event('timestamp gap',expect,at)
                else:self.event('timestamp overlap',at,min(expect,at+span))
        if self.start is None:self.start=at
        position=0;channels=len(frame.layout.channels)
        while position<frame.samples:
            n=min(frame.samples-position,self.window-self.used)
            self.peak=max(self.peak,db_peak(frame.planes,frame.format.name,position,n,channels))
            self.used+=n;self.total+=n;position+=n
            if self.used==self.window:self.finish_window()

    def result(self,slot):
        self.finish_segment()
        return dict(slot=slot,frames=self.frames,sample_rate=self.rate,decoded_clocked_ms=round(self.known/self.rate*1000,3),
            unclocked_frames=self.unknown_frames,unclocked_ms=round(self.unknown_samples/self.rate*1000,3),
            events=sorted(self.events,key=lambda row:(row['start_ms'],row['end_ms'],row['kind'])))


def scan(path,slot=1,window=20,minimum=100,threshold=-45.0,tolerance=1,limit_seconds=900):
    fmt=FORMATS.get(path.suffix.lower())
    if fmt is None or not path.is_file():raise ValueError('Choose a supported local media file')
    if path.stat().st_size>2*1024**3:raise ValueError('Input exceeds the 2 GiB limit')
    if not (1<=slot<=32 and 5<=window<=100 and window<=minimum<=60000 and -100<=threshold<=-1 and 0<=tolerance<=100):
        raise ValueError('Invalid slot, window, minimum duration, threshold or tolerance')
    with path.open('rb') as source, av.open(source, format=fmt,options={'protocol_whitelist':'file'}) as container:
        audio=container.streams.audio
        if slot>len(audio):raise ValueError(f'Audio slot {slot} not found ({len(audio)} available)')
        stream=audio[slot-1]; d=None
        for frame in container.decode(stream):
            if d is None:
                if not frame.sample_rate:raise ValueError('Decoded sample rate is missing')
                d=Detector(frame.sample_rate,window,minimum,threshold,tolerance)
            if d.frames>=200000 or d.known+d.unknown_samples+frame.samples>d.rate*limit_seconds:
                raise ValueError('Decode limit reached; scan a short extracted clip instead')
            d.frame(frame)
        if d is None:raise ValueError('No audio frames decoded')
    report=d.result(slot)
    report['settings']=dict(window_ms=window,minimum_ms=minimum,threshold_dbfs=threshold,tolerance_ms=tolerance)
    return report


def review_html(data):
    events=data['events'];settings=data['settings']
    fields=[('Measured silence','measured silence','#a5e8ce'),('Timestamp gaps','timestamp gap','#ffbe8e'),('Timestamp overlaps','timestamp overlap','#ffd989')]
    cards=''.join(f'<article><b style="color:{color}">{sum(x["kind"]==key for x in events)}</b>{label}</article>' for label,key,color in fields)
    rows=''.join(f'<tr><th>{escape(row["kind"].capitalize())}</th><td>{row["start_ms"]:.3f}</td><td>{row["end_ms"]:.3f}</td><td>{row["duration_ms"]:.3f}</td></tr>' for row in events)
    rows=rows or '<tr><td colspan="4">No intervals matched the configured checks.</td></tr>'
    return f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Audio Silence &amp; Gap Map</title><style>*{{box-sizing:border-box}}body{{background:#102034;color:#eff6ff;font:16px/1.45 system-ui;margin:0}}main{{max-width:1000px;margin:auto;padding:32px 20px}}small,strong{{color:#a5e8ce}}h1{{font-size:clamp(31px,5vw,51px);margin:.2rem 0 .6rem}}p{{color:#c6d8ea}}.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}}article,section{{background:#1b334e;border:1px solid #3a5877;border-radius:11px;padding:12px 16px}}b{{display:block;font-size:32px}}section{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;text-align:left}}th,td{{padding:10px 7px;border-bottom:1px solid #3a5877}}th{{color:#cee6fc}}</style><main><small>PYAV / DECODED AUDIO REVIEW</small><h1>Audio Silence &amp; Gap Map</h1><p>Audio slot {data['slot']} · {data['sample_rate']} Hz · {data['decoded_clocked_ms']:.3f} ms of clocked samples</p><div class="cards">{cards}</div><p><strong>Window:</strong> {settings['window_ms']} ms · peak threshold {settings['threshold_dbfs']:g} dBFS · minimum silence {settings['minimum_ms']} ms. {data['unclocked_frames']} unclocked frames ({data['unclocked_ms']:.3f} ms) excluded from timed decisions.</p><h2>Intervals</h2><p>Times are on the container clock. A gap has no decoded audio to measure.</p><section><table><thead><tr><th>Type</th><th>Start (ms)</th><th>End (ms)</th><th>Duration (ms)</th></tr></thead><tbody>{rows}</tbody></table></section></main></html>'''


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('input',type=Path);p.add_argument('--slot',type=int,default=1)
    p.add_argument('--window-ms',type=int,default=20);p.add_argument('--min-ms',type=int,default=100)
    p.add_argument('--threshold-dbfs',type=float,default=-45);p.add_argument('--timing-tolerance-ms',type=int,default=1)
    p.add_argument('--json',type=Path,required=True);p.add_argument('--html',type=Path,required=True)
    a=p.parse_args()
    try:
        if a.json.resolve()==a.html.resolve() or a.json.exists() or a.html.exists():raise ValueError('Choose two distinct, new review paths')
        result=scan(a.input,a.slot,a.window_ms,a.min_ms,a.threshold_dbfs,a.timing_tolerance_ms)
        with a.json.open('x',encoding='utf-8') as f:json.dump(result,f,indent=2)
        with a.html.open('x',encoding='utf-8') as f:f.write(review_html(result))
    except (ValueError,OSError,av.error.FFmpegError) as error:p.error(str(error))
    print(f"{len(result['events'])} intervals, {result['unclocked_frames']} unclocked frames")

if __name__=='__main__':main()
