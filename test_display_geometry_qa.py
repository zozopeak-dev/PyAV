# SPDX-License-Identifier: BSD-3-Clause
from fractions import Fraction
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import av
from display_geometry_qa import geometry,ratio,scan


def video(path,width,height,sar=Fraction(1),angle=0,mirror=False):
    with av.open(str(path),'w') as o:
        s=o.add_stream('mpeg4',rate=24);s.width=width;s.height=height;s.pix_fmt='yuv420p'
        s.codec_context.sample_aspect_ratio=sar
        if angle or mirror:s.set_display_rotation(angle,hflip=mirror)
        for i in range(6):
            f=av.VideoFrame(width,height,'yuv420p')
            for n,p in enumerate(f.planes):p.update(bytes([72+20*i if n==0 else 128])*p.buffer_size)
            for pkt in s.encode(f):o.mux(pkt)
        for pkt in s.encode():o.mux(pkt)


class Review(unittest.TestCase):
    def run_clip(self,w,h,sar=Fraction(1),angle=0,mirror=False,baked=False,expected='9:16',orient='portrait'):
        with TemporaryDirectory() as d:
            p=Path(d)/'sample.mov';video(p,w,h,sar,angle,mirror)
            return scan(p,1,4,ratio(expected),orient,Fraction(1),not baked)
    def test_real_metadata_rotated_landscape_decodes_as_portrait(self):
        result=self.run_clip(320,180,angle=90)
        self.assertEqual(result['findings'],[])
        self.assertEqual(result['frames_sampled'],4)
        self.assertEqual(result['groups'][0]['rotation'],90)
        self.assertEqual((result['groups'][0]['decoded'],result['groups'][0]['aspect']),([320,180],'9:16'))
    def test_unrotated_landscape_fails_portrait_policy(self):
        result=self.run_clip(320,180)
        self.assertEqual(len(result['findings']),2)
        self.assertEqual(result['groups'][0]['aspect'],'16:9')
    def test_require_baked_accepts_native_portrait_only(self):
        result=self.run_clip(320,180,angle=90,baked=True)
        self.assertEqual(len(result['findings']),1)
        self.assertIn('baked upright',(result['findings'])[0])
        self.assertEqual(self.run_clip(180,320,baked=True)['findings'],[])
    def test_non_square_sample_aspect_uses_fraction(self):
        result=self.run_clip(240,160,sar=Fraction(8,9),expected='4:3',orient='landscape')
        self.assertEqual(result['findings'],[])
        self.assertEqual((result['groups'][0]['sar'],result['groups'][0]['aspect']),('8:9','4:3'))
    def test_unmodeled_matrix_not_a_pass(self):
        for angle,mirror in [(0,True),(15,False)]:
            result=self.run_clip(320,180,angle=angle,mirror=mirror)
            self.assertEqual(result['groups'][0]['aspect'],None)
            self.assertIn('unverified',result['findings'][0])
    def test_size_must_be_decoded_pixels_not_rotated_axis(self):
        with TemporaryDirectory() as d:
            p=Path(d)/'rotated.mov';video(p,320,180,angle=90)
            a=scan(p,1,2,Fraction(9,16),'portrait',Fraction(1),True,(180,320))
            self.assertEqual(len(a['findings']),1)
            self.assertIn('decoded size',a['findings'][0])
    def test_geometry_validates_rotations_and_square(self):
        self.assertEqual(geometry(20,40,Fraction(2),270),(Fraction(1),'square'))
        self.assertEqual(geometry(240,180,Fraction(2),270),(Fraction(3,8),'portrait'))
        with self.assertRaises(ValueError):geometry(320,180,Fraction(1),45)


def demo(folder):
    folder.mkdir(parents=True,exist_ok=True)
    script=Path(__file__).with_name('display_geometry_qa.py')
    for key,w,h,rotation,rc in [('wide',320,180,0,1),('flagged',320,180,90,1),('portrait',180,320,0,0)]:
        p=folder/(key+'.mov');video(p,w,h,angle=rotation)
        done=subprocess.run([sys.executable,str(script),str(p),'--orientation','portrait','--aspect','9:16','--require-baked',
                             '--html',str(folder/(key+'.html')),'--json',str(folder/(key+'.json'))])
        if done.returncode!=rc:raise RuntimeError(f'Expected {rc} for {key}, saw {done.returncode}')

if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--demo':demo(Path(sys.argv[2]))
    else:unittest.main()
