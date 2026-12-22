# SPDX-License-Identifier: BSD-3-Clause
"""Measure the first decoded frame clocks of selected audio streams."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import av


def clock(frame):
    if frame is None or frame.pts is None or not frame.time_base:return None
    return Fraction(frame.pts)*Fraction(frame.time_base)*1000


def bounds(clocks, reference, expected, tolerance):
    base=clocks[reference];result=[]
    for slot,value in sorted(clocks.items()):
        target=expected.get(slot,Fraction(0));actual=value-base if value is not None and base is not None else None
        err=actual-target if actual is not None else None
        show=lambda n:round(float(n),6) if n is not None else None
        result.append({'slot':slot,'first_ms':show(value),'expected_offset_ms':show(target),'observed_offset_ms':show(actual),
                       'error_ms':show(err),'status':'unknown clock' if err is None else 'offset mismatch' if abs(err)>tolerance else 'within tolerance'})
    return result


def scan(path,reference,expected,tolerance=10,packet_limit=10000):
    slots={reference,*expected};tolerance=Fraction(tolerance)
    expected={i:Fraction(v) for i,v in expected.items()}
    if (not 2<=len(slots)<=8 or min(slots)<0 or not 0<=tolerance<=10000 or expected.get(reference,0)!=0 or
        any(abs(v)>3600000 for v in expected.values()) or not 1<=packet_limit<=100000):raise ValueError('Invalid track, offset, tolerance or packet limit.')
    first={};formats={}
    with av.open(str(path),mode='r') as media:
        audio=media.streams.audio
        if max(slots)>=len(audio):raise ValueError('Selected audio slot not found.')
        streams=[audio[i] for i in sorted(slots)];slot_by_index={audio[i].index:i for i in slots}
        for j,packet in enumerate(media.demux(*streams)):
            if j>=packet_limit:break
            slot=slot_by_index[packet.stream.index]
            if slot in first:continue
            for frame in packet.decode():
                if not frame.samples:continue
                first[slot]=clock(frame);formats[slot]={'first_pts':frame.pts,'frame_time_base':str(frame.time_base) if frame.time_base else None,'rate':frame.sample_rate};break
            if slots<=first.keys():break
    rows=bounds({i:first.get(i) for i in slots},reference,expected,tolerance)
    for row in rows:
        slot=row['slot'];row.update(formats.get(slot,{}))
        if slot not in first:row['detail']='No decoded frame within the capture or scan cap.'
        elif first[slot] is None:row['detail']='First decoded frame had no usable clock.'
        elif first.get(reference) is None:row['detail']='Reference clock unavailable.'
    return {'reference_slot':reference,'tolerance_ms':float(tolerance),'tracks':rows}


def offsets(items):
    values={}
    for item in items:
        slot,sep,value=item.partition('=')
        if not sep or not slot.isascii() or not slot.isdecimal() or int(slot) in values:raise ValueError('Use distinct SLOT=OFFSET_MS values.')
        values[int(slot)]=Fraction(value)
    return values


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('media',type=Path);p.add_argument('--reference',type=int,default=0)
    p.add_argument('--track',action='append',required=True,metavar='SLOT=OFFSET_MS');p.add_argument('--tolerance-ms',default='10')
    a=p.parse_args()
    try:r=scan(a.media,a.reference,offsets(a.track),a.tolerance_ms)
    except (OSError,ValueError,ZeroDivisionError,av.error.FFmpegError) as e:p.exit(2,f'Cannot review audio starts: {e}\n')
    print(json.dumps(r,indent=2,allow_nan=False))

if __name__=='__main__':main()
