from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import av
import numpy as np
from stereo_mono_compatibility_review import review


def write_fixture(path,blocks,rate=8000,layout='stereo',chunk=333):
    data=np.concatenate(blocks,axis=1)
    with av.open(str(path),'w',format='flac') as file:
        stream=file.add_stream('flac',rate=rate);stream.layout=layout
        for i in range(0,data.shape[1],chunk):
            packet=av.AudioFrame.from_ndarray(data[:,i:i+chunk].astype(np.int16),format='s16p',layout=layout);packet.sample_rate=rate
            for p in stream.encode(packet):file.mux(p)
        for p in stream.encode():file.mux(p)


def tone(right_ratio=1,count=800,left=12000):
    signal=np.tile(np.array([0,left,0,-left],dtype=np.int16),count//4+1)[:count]
    return np.stack((signal,(signal*right_ratio).astype(np.int16)))


class MonoTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.file=Path(tmp.name)/'stereo.flac'
    def run_audio(self,*blocks,**kw):write_fixture(self.file,blocks);return review(self.file,**kw)
    def test_exact_cancellation_vs_silence(self):
        g=self.run_audio(tone(-1),tone(left=0));self.assertEqual(g['counts'],{'mono_cancellation':1,'quiet_stereo':1});self.assertIsNone(g['windows'][0]['relative_mono_db']);self.assertEqual(g['result'],'findings')
    def test_in_phase_and_partial_cancellation(self):
        g=self.run_audio(tone(1),tone(-.8));self.assertEqual(g['counts'],{'mono_cancellation':1,'mono_retained':1});self.assertEqual(g['windows'][0]['relative_mono_db'],0);self.assertAlmostEqual(g['windows'][1]['relative_mono_db'],-19.08,places=1)
    def test_one_channel_is_not_a_pass(self):
        g=self.run_audio(tone(0));self.assertEqual(g['result'],'no_two_channel_evidence');self.assertEqual(g['counts'],{'one_channel_active':1})
    def test_window_joins_frames_and_retains_tail(self):
        g=self.run_audio(tone(1,count=800),tone(-1,count=127));self.assertEqual([(r['start_sample'],r['samples']) for r in g['windows']],[(0,800),(800,127)]);self.assertEqual(g['windows'][-1]['state'],'mono_cancellation')
    def test_mono_layout_is_rejected(self):
        write_fixture(self.file,[tone(1)[:1,:]],layout='mono')
        with self.assertRaisesRegex(ValueError,'stereo'):review(self.file)
    def test_threshold_and_stream_validation(self):
        write_fixture(self.file,[tone(-.8)])
        self.assertEqual(review(self.file,loss_db=-25)['result'],'no_cancellation_observed')
        with self.assertRaisesRegex(ValueError,'absent'):review(self.file,stream_index=1)
