# SPDX-License-Identifier: BSD-3-Clause
from array import array
from fractions import Fraction
import math
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import av
from audio_silence_gap_map import Detector,db_peak,scan

RATE=48000
BLOCK=480


def tone(n,count=BLOCK,channels=1,muted=False):
    return array('h',(0 if muted or channels==2 and channel==0 else round(6000*math.sin(2*math.pi*440*(n+i)/RATE))
                      for i in range(count) for channel in range(channels))).tobytes()


def pcm(start,count=BLOCK,channels=1,muted=False,unclocked=False):
    a=av.AudioFrame(format='s16',layout='stereo' if channels==2 else 'mono',samples=count)
    a.sample_rate=RATE;a.time_base=Fraction(1,RATE)
    a.pts=None if unclocked else start
    a.planes[0].update(tone(start,count,channels,muted))
    return a


def make_file(path,missing):
    with av.open(str(path),'w',format='nut') as out:
        stream=out.add_stream('pcm_s16le',rate=RATE);stream.codec_context.layout='mono'
        for n in range(0,RATE,BLOCK):
            millis=n/RATE*1000
            if missing and 600<=millis<800:continue
            for pkt in stream.encode(pcm(n,muted=200<=millis<400)):out.mux(pkt)
        for pkt in stream.encode(None):out.mux(pkt)


class Review(unittest.TestCase):
    def test_pcm_file_distinguishes_gap_and_measured_silence(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/'gap.nut';make_file(p,True);d=scan(p)
        self.assertEqual(d['decoded_clocked_ms'],800)
        self.assertEqual([(e['kind'],e['start_ms'],e['end_ms']) for e in d['events']],
            [('measured silence',200,400),('timestamp gap',600,800)])
    def test_repaired_fixture_leaves_real_silence_only(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/'fixed.nut';make_file(p,False);d=scan(p)
        self.assertEqual(d['decoded_clocked_ms'],1000)
        self.assertEqual([(e['kind'],e['start_ms'],e['end_ms']) for e in d['events']],[('measured silence',200,400)])
    def test_no_silence_if_any_channel_is_active(self):
        a=pcm(0,channels=2)
        self.assertGreater(db_peak(a.planes,'s16',0,BLOCK,2),.15)
        d=Detector(RATE,20,100,-45,1)
        for i in range(12):d.frame(pcm(i*BLOCK,channels=2))
        self.assertEqual(d.result(1)['events'],[])
    def test_gap_overlap_and_unclocked_not_joined(self):
        d=Detector(RATE,10,10,-45,0)
        d.frame(pcm(0,muted=True));d.frame(pcm(240,muted=True));d.frame(pcm(720,muted=True,unclocked=True));d.frame(pcm(1200,muted=True))
        result=d.result(1)
        self.assertEqual((result['unclocked_frames'],result['unclocked_ms']),(1,10))
        self.assertEqual([x['kind'] for x in result['events']].count('timestamp overlap'),1)
        self.assertNotIn('timestamp gap',[x['kind'] for x in result['events']])
        self.assertEqual([x['start_ms'] for x in result['events'] if x['kind']=='measured silence'],[0,5,25])
    def test_short_quiet_window_is_not_a_silence_event(self):
        d=Detector(RATE,20,100,-45,0)
        for i in range(22):d.frame(pcm(i*BLOCK,muted=4<=i<12))
        self.assertEqual(d.result(1)['events'],[])
    def test_invalid_slot_and_limit_do_not_return_partial_results(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/'clip.nut';make_file(p,False)
            with self.assertRaisesRegex(ValueError,'not found'):scan(p,slot=2)
            with self.assertRaisesRegex(ValueError,'Decode limit'):scan(p,limit_seconds=.2)


def demo(folder):
    folder.mkdir(parents=True,exist_ok=True)
    for name,missing in [('gap',True),('continuous',False)]:
        p=folder/(name+'.nut');make_file(p,missing)
        subprocess.run([sys.executable,str(Path(__file__).with_name('audio_silence_gap_map.py')),str(p),'--json',str(folder/(name+'.json')),'--html',str(folder/(name+'.html'))],check=True)

if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--demo':demo(Path(sys.argv[2]))
    else:unittest.main()
