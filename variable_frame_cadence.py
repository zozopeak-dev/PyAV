"""Audit decoded presentation timestamps using an export-specific interval pattern."""
import argparse
from fractions import Fraction
import json
from pathlib import Path

import av


def review(stamps, pattern, tolerance):
    """Times in milliseconds, with None for unsampled frame clocks."""
    if not pattern or any(x <= 0 for x in pattern) or tolerance < 0:
        raise ValueError('Expected positive interval pattern and nonnegative tolerance.')
    intervals=[]
    for i,(earlier,later) in enumerate(zip(stamps,stamps[1:])):
        expected=pattern[i % len(pattern)]
        delta=None if earlier is None or later is None else later-earlier
        state=('unknown' if delta is None else 'nonmonotonic' if delta<=0 else
               'unexpected' if abs(delta-expected)>tolerance else 'expected')
        intervals.append(dict(from_frame=i+1,to_frame=i+2,expected_ms=float(expected),
                              observed_ms=None if delta is None else round(float(delta),6),state=state))
    counts={state:sum(i['state']==state for i in intervals) for state in ('expected','unknown','nonmonotonic','unexpected')}
    verdict=('review' if counts['nonmonotonic'] or counts['unexpected'] else
             'unknown' if counts['unknown'] or not intervals else 'pass')
    return dict(frames=len(stamps),verdict=verdict,counts=counts,intervals=intervals)


def decode(path, index, max_frames):
    with av.open(str(path),mode='r') as container:
        streams=container.streams.video
        if not 0<=index<len(streams):
            raise ValueError('No video stream at the selected video index.')
        frames=[]
        for frame in container.decode(streams[index]):
            if len(frames)==max_frames:
                return frames,True
            base=frame.time_base
            frames.append(Fraction(frame.pts)*base*1000 if frame.pts is not None and base else None)
    return frames,False


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('clip',type=Path)
    parser.add_argument('--pattern-ms',required=True,help='Comma-separated sequence beginning at the first decoded interval')
    parser.add_argument('--tolerance-ms',default='1')
    parser.add_argument('--video',type=int,default=0,help='Zero-based index among video streams')
    parser.add_argument('--max-frames',type=int,default=2000)
    args=parser.parse_args()
    try:
        if not 2<=args.max_frames<=50000:
            raise ValueError('Frame cap must be 2–50000.')
        pattern=[Fraction(s) for s in args.pattern_ms.split(',')]
        tolerance=Fraction(args.tolerance_ms)
        stamps,partial=decode(args.clip,args.video,args.max_frames)
        result=review(stamps,pattern,tolerance)
        result['truncated']=partial
        result['verdict']='unknown' if partial and result['verdict']=='pass' else result['verdict']
        print(json.dumps(result,indent=2))
    except (ValueError,ZeroDivisionError,OSError,av.FFmpegError) as err:
        parser.exit(2,f'Cannot review clip: {err}\n')


if __name__=='__main__':
    main()
