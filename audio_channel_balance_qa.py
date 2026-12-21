# SPDX-License-Identifier: BSD-3-Clause
"""Measure level and near-full-scale samples in a decoded stereo stream."""
import argparse
from array import array
import json
import math
from pathlib import Path

import av


class Windows:
    def __init__(self, rate, window_ms, quiet_db, max_delta_db, limit_seconds):
        self.rate=rate; self.size=max(1,round(rate*window_ms/1000));self.quiet=quiet_db;self.delta=max_delta_db
        self.limit=rate*limit_seconds;self.total=0;self.rows=[];self.n=0
        self.stats=[[0.,0.,0],[0.,0.,0]]

    def write(self,left,right):
        if len(left)!=len(right) or self.total+self.n+len(left)>self.limit:
            raise ValueError('Inconsistent sample planes or decode limit exceeded.')
        idx=0
        while idx<len(left):
            length=min(self.size-self.n,len(left)-idx)
            for ch, data in enumerate((left,right)):
                seg=data[idx:idx+length]; self.stats[ch][0]+=sum(s*s for s in seg)
                peak=max(map(abs,seg))
                if not math.isfinite(self.stats[ch][0]):raise ValueError('Non-finite audio sample.')
                self.stats[ch][1]=max(self.stats[ch][1],peak)
                self.stats[ch][2]+=sum(abs(s)>=.9999 for s in seg)
            self.n+=length;idx+=length
            if self.n==self.size:self.flush()

    def flush(self):
        if not self.n:return
        def db(value): return 20*math.log10(value) if value>0 else None
        levels=[db(math.sqrt(ch[0]/self.n)) for ch in self.stats]
        delta=levels[0]-levels[1] if all(v is not None for v in levels) else None
        left_quiet,right_quiet=(level is None or level<=self.quiet for level in levels)
        flags=[]
        if left_quiet and right_quiet:flags.append('both quiet')
        elif left_quiet:flags.append('left quiet only')
        elif right_quiet:flags.append('right quiet only')
        elif abs(delta)>self.delta:flags.append('level imbalance')
        if any(ch[2] for ch in self.stats):flags.append('near full scale')
        def show(v): return round(v,3) if v is not None else None
        self.rows.append({'first_sample':self.total,'samples':self.n,'start_ms':round(self.total/self.rate*1000,3),
            'left_rms_dbfs':show(levels[0]),'right_rms_dbfs':show(levels[1]),'left_minus_right_db':show(delta),
            'left_peak_dbfs':show(db(self.stats[0][1])),'right_peak_dbfs':show(db(self.stats[1][1])),
            'left_near_full_scale':self.stats[0][2],'right_near_full_scale':self.stats[1][2], 'flags':flags})
        self.total+=self.n;self.n=0;self.stats=[[0.,0.,0],[0.,0.,0]]


def review(path, slot=0, window_ms=250, quiet_db=-55., max_delta_db=6., limit_seconds=300):
    if not (0<=slot and 20<=window_ms<=10000 and -120<=quiet_db<0 and 0<max_delta_db<=120 and 1<=limit_seconds<=900):
        raise ValueError('Invalid stream index, window, threshold or decode limit.')
    with av.open(str(path)) as media:
        streams=media.streams.audio
        if slot>=len(streams):raise ValueError('Audio stream not found.')
        stream=streams[slot]; stats=None; resampler=None
        def consume(frames):
            for frm in frames:
                planes=[]
                for p in frm.planes:
                    vals=array('f');vals.frombytes(memoryview(p)[:frm.samples*4]);planes.append(vals)
                if len(planes)!=2:raise ValueError('Expected two decoded stereo planes.')
                stats.write(*planes)
        for frame in media.decode(stream):
            if tuple(ch.name for ch in frame.layout.channels)!=('FL','FR'):
                raise ValueError('Input must have explicit front-left/front-right stereo.')
            rate=frame.sample_rate
            if stats is None:
                if not 1<=rate<=384000:raise ValueError('Unsupported sample rate.')
                stats=Windows(rate,window_ms,quiet_db,max_delta_db,limit_seconds)
                resampler=av.AudioResampler(format='fltp',layout='stereo',rate=rate)
            if rate!=stats.rate:raise ValueError('Sample rate changes during decoding.')
            frame.pts=None  # Scan decoded-sample offsets, not the container timeline.
            consume(resampler.resample(frame))
        if stats is None:raise ValueError('No decoded stereo audio.')
        consume(resampler.resample(None));stats.flush()
        return {'sample_rate':stats.rate,'samples':stats.total,'window_ms':window_ms,'quiet_dbfs':quiet_db,
                'max_delta_db':max_delta_db,'windows':stats.rows}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('media',type=Path);p.add_argument('--stream',type=int,default=0)
    p.add_argument('--window-ms',type=int,default=250);p.add_argument('--quiet-dbfs',type=float,default=-55);p.add_argument('--max-delta-db',type=float,default=6)
    a=p.parse_args()
    try: data=review(a.media,a.stream,a.window_ms,a.quiet_dbfs,a.max_delta_db)
    except (ValueError,OSError,av.error.FFmpegError) as exc:p.exit(2,f'Audio review not available: {exc}\n')
    print(json.dumps(data,indent=2,allow_nan=False))

if __name__=='__main__':main()
