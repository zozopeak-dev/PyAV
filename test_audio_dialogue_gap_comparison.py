# SPDX-License-Identifier: BSD-3-Clause
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import av
import numpy as np
from audio_dialogue_gap_comparison import Span,compare,read_segments

RATE=8000
BLOCK=160
SEGMENTS=[{'id':name,'start_ms':i*200,'end_ms':(i+1)*200,'expected':role} for i,(name,role) in enumerate(
    [('Opening','active'),('Marked pause','pause'),('Middle line','active'),('Closing line','active')])]


def encode(path, modes):
    # Each 20 ms block encodes as actual stereo PCM; left channel stays quiet.
    with av.open(str(path),'w',format='nut') as out:
        stream=out.add_stream('pcm_s16le',rate=RATE);stream.codec_context.layout='stereo'
        for n,mode in enumerate(modes):
            if mode=='missing':continue
            samples=np.zeros((1,BLOCK*2),np.int16)
            if mode=='signal':samples[0,1::2]=np.repeat([6000,-6000],BLOCK//2)
            f=av.AudioFrame.from_ndarray(samples,format='s16',layout='stereo');f.sample_rate=RATE;f.time_base=Fraction(1,RATE);f.pts=n*BLOCK
            for p in stream.encode(f):out.mux(p)
        for p in stream.encode(None):out.mux(p)


def scenarios():
    clean=['signal']*10+['quiet']*10+['signal']*20
    bad=clean.copy();bad[22:28]=['quiet']*6;bad[33:37]=['missing']*4
    return bad,clean


class DialogueTests(unittest.TestCase):
    def setUp(self):
        t=TemporaryDirectory();self.addCleanup(t.cleanup);d=Path(t.name);self.a=d/'first.nut';self.b=d/'second.nut'

    def results(self,a,b,cap=25_000_000):
        encode(self.a,a);encode(self.b,b)
        return compare(self.a,self.b,SEGMENTS,0,-40,60,cap)

    def test_actual_quiet_missing_and_corrected_distinctions(self):
        result=self.results(*scenarios());a=result['before']['segments'];b=result['after']['segments']
        self.assertEqual([s['state'] for s in a],['expected_activity','expected_pause','unexpected_quiet_run','unknown_coverage'])
        self.assertEqual([s['state'] for s in b],['expected_activity','expected_pause','expected_activity','expected_activity'])
        self.assertEqual(a[2]['longest_decoded_quiet_ms'],120);self.assertEqual(a[3]['missing_samples'],640);self.assertEqual(result['verdict'],'as_marked')

    def test_noise_in_pause_and_only_right_active(self):
        _,clean=scenarios();intrusion=clean.copy();intrusion[11]='signal'
        r=self.results(clean,intrusion);self.assertEqual(r['verdict'],'review')
        self.assertEqual(r['after']['segments'][1]['state'],'signal_in_expected_pause')
        self.assertEqual(r['after']['segments'][0]['active_samples'],1600)

    def test_short_pause_does_not_fail_marked_activity(self):
        _,clean=scenarios();short=clean.copy();short[:2]=['quiet']*2
        r=self.results(clean,short);self.assertEqual(r['verdict'],'as_marked');self.assertEqual(r['after']['segments'][0]['longest_decoded_quiet_ms'],40)
        short[2]='quiet';r=self.results(clean,short);self.assertEqual(r['verdict'],'review')

    def test_capped_and_missing_tail_are_unknown(self):
        _,clean=scenarios();r=self.results(clean,clean,1700);self.assertEqual(r['verdict'],'unknown');self.assertTrue(r['after']['limited_scan'])
        r=self.results(clean,clean[:-2]+['missing']*2);self.assertEqual(r['verdict'],'unknown');self.assertEqual(r['after']['segments'][-1]['missing_samples'],320)

    def test_overlapping_samples_are_ambiguous_not_quiet(self):
        row=(0,2,'Test','pause');s=Span.create(row,RATE);q=np.ones(16,np.uint8);s.add(q,0);s.add(q,3)
        actual=s.result(RATE,0,False,60);self.assertEqual(actual['state'],'unknown_coverage');self.assertEqual(actual['ambiguous_samples'],13)

    def test_invalid_timing_and_stream_are_reported(self):
        with self.assertRaisesRegex(ValueError,'overlap'):read_segments(SEGMENTS+[{'id':'duplicate time','start_ms':1,'end_ms':35,'expected':'pause'}])
        _,clean=scenarios();encode(self.a,clean);encode(self.b,clean)
        with self.assertRaisesRegex(ValueError,'No such'):compare(self.a,self.b,SEGMENTS,1,-40,60,300000)
