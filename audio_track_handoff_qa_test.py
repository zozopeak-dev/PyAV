# SPDX-License-Identifier: BSD-3-Clause
import json,subprocess,sys,unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from audio_track_handoff_qa import main,verify,specification,assignments

REQ={'tolerance_ms':20,'tracks':[{'audio_slot':1,'role':'program','layout':'stereo','sample_rate':48000},{'audio_slot':2,'role':'voice','layout':'mono','sample_rate':48000}]}

def sample(path,bad=False,missing=False):
    v=['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-y','-f','lavfi','-i','testsrc2=size=160x90:rate=24:duration=2','-f','lavfi','-i','anullsrc=r=48000:cl=stereo:d=2']
    if not missing:v+=['-f','lavfi','-i','anullsrc=r=44100:cl=stereo:d=1.6' if bad else 'anullsrc=r=48000:cl=mono:d=2']
    v+=['-map','0:v','-map','1:a'];v+=[] if missing else ['-map','2:a']
    subprocess.run([*v,'-c:v','libx264','-c:a','pcm_s16le',str(path)],check=True)

def demo(folder):
    folder.mkdir(parents=True,exist_ok=True);req=folder/'spec.json';req.write_text(json.dumps(REQ))
    for tag,expect in [('blocked',1),('ready',0)]:
        m=folder/f'{tag}.mov';sample(m,bool(expect));assert main([str(m),str(req),'--html',str(folder/f'{tag}.html'),'--json',str(folder/f'{tag}.json'),'--csv',str(folder/f'{tag}.csv')])==expect

class QA(unittest.TestCase):
    def setUp(self):
        t=TemporaryDirectory();self.addCleanup(t.cleanup);self.p=Path(t.name)
    def test_real_video_fails_three_and_corrected_has_assignments(self):
        demo(self.p);bad=json.loads((self.p/'blocked.json').read_text());ok=json.loads((self.p/'ready.json').read_text());self.assertEqual(bad['blockers'],3);self.assertFalse((self.p/'blocked.csv').exists());self.assertEqual(ok['blockers'],0);self.assertTrue(ok['passed']);self.assertIn('2,voice,mono,48000,0.0,0.0',(self.p/'ready.csv').read_text());self.assertEqual(bad['rows'][1]['observed']['end_drift_ms'],-400)
    def test_video_without_second_slot(self):
        a=self.p/'one.mov';sample(a,missing=True);r=verify(a,REQ);self.assertIn('missing',r['rows'][1]['issues'][0]);self.assertIsNone(assignments(r))
    def test_extra_slot_blocks_assignment(self):
        a=self.p/'two.mov';sample(a);r=verify(a,dict(REQ,tracks=REQ['tracks'][:1]));self.assertEqual(r['batch_issues'],['Unexpected audio slots: 2.']);self.assertFalse(r['passed'])
    def test_tolerance_inclusive(self):
        a=self.p/'timing.mov';sample(a,True);wanted=dict(REQ,tracks=[REQ['tracks'][0],dict(REQ['tracks'][1],layout='stereo',sample_rate=44100)]);self.assertTrue(verify(a,dict(wanted,tolerance_ms=400))['passed']);self.assertFalse(verify(a,dict(wanted,tolerance_ms=399))['passed'])
    def test_rejects_duplicate_roles_and_output_overwrite(self):
        req=self.p/'spec.json';req.write_text(json.dumps(dict(REQ,tracks=[REQ['tracks'][0],dict(REQ['tracks'][1],role='Program')])));before=req.read_bytes()
        with self.assertRaises(ValueError):specification(req)
        with self.assertRaises(SystemExit) as e:main([str(self.p/'x.mov'),str(req),'--json',str(req)])
        self.assertEqual(e.exception.code,2);self.assertEqual(req.read_bytes(),before)

if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--demo':demo(Path(sys.argv[2]))
    else:unittest.main()
