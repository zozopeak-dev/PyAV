# SPDX-License-Identifier: BSD-3-Clause
import av
from fractions import Fraction
from array import array
from pathlib import Path
from multi_audio_start_sync import scan

def make(path,offset, rates=(48000,44100), fmt='mov'):
    with av.open(str(path),'w',format=fmt) as out:
        streams=[]
        for rate in rates:
            st=out.add_stream('pcm_s16le',rate=rate);st.codec_context.layout='mono';streams.append(st)
        for j in range(0,10):
            for i,rate in enumerate(rates):
                n=rate//100;s=streams[i];f=av.AudioFrame(format='s16',layout='mono',samples=n);f.sample_rate=rate
                f.time_base=Fraction(1,rate);f.pts=(0 if i==0 else offset*rate//1000)+j*n;f.planes[0].update(array('h',[100]*n).tobytes())
                for pkt in s.encode(f):out.mux(pkt)
        for st in streams:
            for pkt in st.encode(None):out.mux(pkt)

import sys
import unittest
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from multi_audio_start_sync import bounds,clock,offsets
import subprocess

class StartSync(unittest.TestCase):
    def setUp(self):
        t=TemporaryDirectory();self.addCleanup(t.cleanup);self.p=Path(t.name)/'audio.mov';make(self.p,120)
    def test_mixed_time_bases_and_intentional_offset(self):
        a,b=scan(self.p,0,{1:120})['tracks'];self.assertEqual((a['frame_time_base'],b['frame_time_base']),('1/48000','1/44100'));self.assertEqual((b['first_pts'],b['observed_offset_ms'],b['status']),(5292,120,'within tolerance'))
    def test_bad_sync_and_exact_inclusive_threshold(self):
        b=scan(self.p,0,{1:100},20)['tracks'][1];self.assertEqual(b['status'],'within tolerance')
        b=scan(self.p,0,{1:100},'19.999')['tracks'][1];self.assertEqual((b['error_ms'],b['status']),(20,'offset mismatch'))
    def test_unknown_clock_and_packet_cap(self):
        self.assertIsNone(clock(SimpleNamespace(pts=None,time_base=Fraction(1,44100))))
        self.assertEqual(bounds({0:None,1:100},0,{1:120},10)[1]['status'],'unknown clock')
        self.assertEqual(scan(self.p,0,{1:120},packet_limit=1)['tracks'][1]['status'],'unknown clock')
    def test_reverse_reference_and_invalid_selection(self):
        self.assertEqual(scan(self.p,1,{0:-120})['tracks'][0]['observed_offset_ms'],-120)
        with self.assertRaises(ValueError):scan(self.p,0,{2:0})
        with self.assertRaises(ValueError):offsets(['1=0','1=20'])
    def test_cli_preserves_input(self):
        before=self.p.read_bytes();cmd=Path(__file__).with_name('multi_audio_start_sync.py')
        output=subprocess.check_output([sys.executable,str(cmd),str(self.p),'--track','1=120'])
        self.assertIn(b'"observed_offset_ms": 120.0',output);self.assertEqual(before,self.p.read_bytes())

def demo(folder):
    folder.mkdir(parents=True,exist_ok=True);cmd=Path(__file__).with_name('multi_audio_start_sync.py')
    for n,ms in [('early',40),('intentional',120)]:
        path=folder/f'{n}.mov';make(path,ms)
        (folder/f'{n}.json').write_bytes(subprocess.check_output([sys.executable,str(cmd),str(path),'--track','1=120']))

if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--demo':demo(Path(sys.argv[2]))
    else:unittest.main()
