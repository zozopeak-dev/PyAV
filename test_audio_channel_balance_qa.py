# SPDX-License-Identifier: BSD-3-Clause
from array import array
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
import math
import subprocess
import sys
import unittest

import av
from audio_channel_balance_qa import review, Windows


def make(path, segments, rate=48000, channels=2, block=733):
    with av.open(str(path),'w',format='mov') as out:
        st=out.add_stream('pcm_s16le',rate=rate);layout='stereo' if channels==2 else 'mono';st.codec_context.layout=layout
        pos=0
        for amps,length in segments:
            for start in range(0,length,block):
                n=min(block,length-start);f=av.AudioFrame(format='s16',layout=layout,samples=n)
                f.sample_rate=rate;f.time_base=Fraction(1,rate);f.pts=pos
                arr=array('h',(int(amplitude)*(1 if (pos+i)%2==0 else -1) for i in range(n) for amplitude in amps[:channels]))
                f.planes[0].update(arr.tobytes());pos+=n
                for pkt in st.encode(f):out.mux(pkt)
        for pkt in st.encode(None):out.mux(pkt)


def demo(folder):
    folder.mkdir(parents=True,exist_ok=True)
    for name,amps in [('before',[(10000,0),(32767,6000),(0,0)]),('after',[(10000,10000),(9000,9000),(0,0)])]:
        path=folder/f'{name}.mov';make(path,[(x,12000) for x in amps])
        cli=Path(__file__).with_name('audio_channel_balance_qa.py')
        (folder/f'{name}.json').write_bytes(subprocess.check_output([sys.executable,str(cli),str(path)]))


class AudioBalance(unittest.TestCase):
    def setUp(self):
        t=TemporaryDirectory();self.addCleanup(t.cleanup);self.p=Path(t.name)/'a.mov'
    def test_real_decode_mixed_issues(self):
        make(self.p,[((10000,0),12000),((32767,6000),12000),((0,0),12000)])
        result=review(self.p);a,b,c=result['windows'];self.assertEqual(result['samples'],36000)
        self.assertEqual(a['flags'],['right quiet only']);self.assertIsNone(a['right_rms_dbfs'])
        self.assertEqual(b['flags'],['level imbalance','near full scale']);self.assertEqual(b['left_near_full_scale'],12000)
        self.assertEqual(c['flags'],['both quiet']);self.assertEqual(c['start_ms'],500)
    def test_balance_levels_and_partial_window(self):
        make(self.p,[((8192,8192),13000)]);a,b=review(self.p)['windows']
        self.assertAlmostEqual(a['left_rms_dbfs'],20*math.log10(.25),places=3);self.assertEqual(a['flags'],[]);self.assertEqual(b['samples'],1000)
    def test_reject_mono_and_missing_stream(self):
        make(self.p,[((8192,8192),4000)],channels=1)
        with self.assertRaisesRegex(ValueError,'stereo'):review(self.p)
        with self.assertRaisesRegex(ValueError,'not found'):review(self.p,slot=1)
    def test_invalid_policy_and_decode_limit(self):
        with self.assertRaises(ValueError):review(self.p,window_ms=19)
        make(self.p,[((8192,8192),50000)])
        with self.assertRaisesRegex(ValueError,'limit'):review(self.p,limit_seconds=1)
    def test_nan_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'Non-finite'):Windows(48000,250,-55,6,3).write([float('nan')],[0])

if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--demo':demo(Path(sys.argv[2]))
    else:unittest.main()
