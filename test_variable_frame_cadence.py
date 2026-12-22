from fractions import Fraction
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

import av
from variable_frame_cadence import decode,review


def generate(path, stamps):
    with av.open(str(path),'w') as output:
        stream=output.add_stream('ffv1',rate=25)
        stream.width=48;stream.height=48;stream.pix_fmt='yuv420p';stream.codec_context.time_base=Fraction(1,1000)
        for i,stamp in enumerate(stamps):
            frame=av.VideoFrame(48,48,'yuv420p');frame.pts=stamp;frame.time_base=Fraction(1,1000)
            for j,plane in enumerate(frame.planes): plane.update(bytes([32+i if j==0 else 128])*plane.buffer_size)
            for packet in stream.encode(frame): output.mux(packet)
        for packet in stream.encode(): output.mux(packet)


def demo(root):
    root.mkdir(parents=True,exist_ok=True)
    generate(root/'intentional-vfr.mkv',[0,40,120,160,240,280,360])
    generate(root/'cadence-break.mkv',[0,40,120,170,250,290,370])
    generate(root/'uniform.mkv',[0,40,80,120,160,200,240])


class Cadence(unittest.TestCase):
    def test_round_trip_patterns(self):
        with TemporaryDirectory() as t:
            root=Path(t);demo(root)
            frames,_=decode(root/'intentional-vfr.mkv',0,20)
            self.assertEqual(frames,[0,40,120,160,240,280,360]);self.assertEqual(review(frames,[40,80],1)['verdict'],'pass')
            frames,_=decode(root/'cadence-break.mkv',0,20)
            r=review(frames,[40,80],1);self.assertEqual(r['counts']['unexpected'],1);self.assertEqual(r['intervals'][2]['observed_ms'],50)
            frames,_=decode(root/'uniform.mkv',0,20); self.assertEqual(review(frames,[40],1)['verdict'],'pass')

    def test_missing_clock_no_bridging(self):
        r=review([0,40,None,120,160],[40],0)
        self.assertEqual(r['counts']['unknown'],2);self.assertEqual(r['verdict'],'unknown')
        self.assertEqual(review([0],[40],0)['verdict'],'unknown')

    def test_nonmonotonic_overrides_unknown(self):
        r=review([0,None,100,99,99],[40],1000)
        self.assertEqual(r['counts']['nonmonotonic'],2);self.assertEqual(r['verdict'],'review')

    def test_exact_fraction_tolerance(self):
        a=Fraction(1001,30)
        r=review([Fraction(1,3),a+Fraction(1,3),2*a+Fraction(1,3)],[a],Fraction())
        self.assertEqual(r['counts']['expected'],2)
        with self.assertRaises(ValueError):review([0,1],[0],0)

    def test_decode_limit_and_wrong_stream(self):
        with TemporaryDirectory() as t:
            root=Path(t);demo(root);video=root/'uniform.mkv';before=video.read_bytes()
            frames,truncated=decode(video,0,4);self.assertTrue(truncated);self.assertEqual(len(frames),4)
            self.assertFalse(decode(video,0,7)[1]);self.assertEqual(video.read_bytes(),before)
            with self.assertRaises(ValueError):decode(video,1,4)


if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--demo':demo(Path(sys.argv[2]))
    else:unittest.main()
