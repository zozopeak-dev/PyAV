from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import av
import numpy as np
from audio_peak_headroom import analyze, channel_rows, Peak


def stereo_file(path, left, right, *, floating=False, split=None):
    fmt='flt' if floating else 's16'
    codec='pcm_f32le' if floating else 'pcm_s16le'
    source=np.array([left,right],dtype=np.float32 if floating else np.int16).T.reshape(-1)
    with av.open(str(path),'w') as out:
        s=out.add_stream(codec,rate=48000);s.layout='stereo'
        offsets=[0,len(left)] if not split else [0,split,len(left)]
        for start,end in zip(offsets,offsets[1:]):
            frame=av.AudioFrame.from_ndarray(source[2*start:2*end].reshape(1,-1),format=fmt,layout='stereo')
            frame.sample_rate=48000
            for packet in s.encode(frame):out.mux(packet)
        for packet in s.encode():out.mux(packet)


class AudioPeakTests(unittest.TestCase):
    def test_actual_stereo_pcm_left_peaks_while_right_is_silent(self):
        with TemporaryDirectory() as temp:
            path=Path(temp)/'mix.mov'; stereo_file(path,[0,-32768,50,24000],[0,0,0,0],split=2)
            got=analyze(path,0,-3,-85,100)
            self.assertEqual(got['verdict'],'review');self.assertEqual(got['samples_scanned_per_channel'],4)
            left,right=got['channels'];self.assertEqual((left['peak_dbfs'],left['peak_sample_index']),(0,1))
            self.assertEqual((right['state'],right['peak_dbfs']),('silent_or_below_floor',None))

    def test_bounded_measurement_never_confirms_pass_but_keeps_observed_overage(self):
        with TemporaryDirectory() as temp:
            a=Path(temp)/'a.mov'; b=Path(temp)/'b.mov'
            stereo_file(a,[5,6,32767],[0,0,0]);stereo_file(b,[32767,5,6],[0,0,0])
            self.assertFalse(analyze(a,0,-3,-90,3)['truncated'])
            short=analyze(a,0,-3,-90,2);self.assertTrue(short['truncated']);self.assertEqual(short['verdict'],'unknown')
            self.assertEqual(analyze(b,0,-3,-90,2)['verdict'],'review')

    def test_actual_float_out_of_range_and_nonfinite(self):
        with TemporaryDirectory() as temp:
            path=Path(temp)/'float.mov'; stereo_file(path,[0,1.25,0],[0,float('nan'),0],floating=True)
            got=analyze(path,0,-3,-85,100);a,b=got['channels']
            self.assertAlmostEqual(a['peak_dbfs'],1.9382,places=4);self.assertLess(a['headroom_to_sample_full_scale_db'],0)
            self.assertEqual((b['state'],b['nonfinite_samples']),('unknown',1))

    def test_planar_and_unsigned_pcm_normalization(self):
        p=av.AudioFrame.from_ndarray(np.array([[32767,0],[0,-32768]],dtype=np.int16),format='s16p',layout='stereo')
        u=av.AudioFrame.from_ndarray(np.array([[128,0,255,128]],dtype=np.uint8),format='u8',layout='stereo')
        self.assertEqual(channel_rows(p).tolist(),[[32767/32768,0],[0,-1]])
        self.assertEqual(channel_rows(u).tolist(),[[0,127/128],[-1,0]])

    def test_quiet_floor_and_tie_use_first_absolute_sample(self):
        p=Peak();p.add(np.array([0,.5,-.5]),0);p.add(np.array([.5]),3)
        self.assertEqual(p.result(-3,-80,False)['peak_sample_index'],1)
        self.assertEqual(p.result(-3,-6,False)['state'],'silent_or_below_floor')

    def test_invalid_limits_and_missing_stream_are_not_a_pass(self):
        with self.assertRaises(ValueError): analyze(Path('absent'),0,float('nan'),-80,100)
        with TemporaryDirectory() as temp:
            path=Path(temp)/'a.mov';stereo_file(path,[0,0],[0,0])
            with self.assertRaises(ValueError):analyze(path,1,-3,-80,100)
            self.assertEqual(analyze(path,0,-3,-80,100)['verdict'],'silent_or_below_floor')


if __name__=='__main__':unittest.main()
