# SPDX-License-Identifier: BSD-3-Clause
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from media_handoff_qa import check, main, manifest


def ffmpeg(*args):
    subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y',*map(str,args)],check=True)


def fixtures(work):
    work.mkdir(parents=True,exist_ok=True)
    ready=work/'ready';trial=work/'trial'
    for folder in (ready,trial):(folder/'exports').mkdir(parents=True,exist_ok=True)
    ffmpeg('-f','lavfi','-i','testsrc2=size=360x640:rate=30000/1001','-f','lavfi','-i','sine=frequency=600:sample_rate=48000',
           '-t','2','-c:v','libx264','-threads','2','-pix_fmt','yuv420p','-c:a','aac',ready/'exports/vertical-preview.mp4')
    ffmpeg('-f','lavfi','-i','sine=frequency=440:sample_rate=48000','-t','2',ready/'exports/mix.wav')
    (ready/'exports/captions.srt').write_text('1\n00:00:00,000 --> 00:00:01,000\nOutdoor product demo\n',encoding='utf8')
    ffmpeg('-f','lavfi','-i','testsrc2=size=640x360:rate=25','-t','1.4','-c:v','libx264','-threads','2','-an',trial/'exports/vertical-preview.mp4')
    shutil.copyfile(ready/'exports/mix.wav',trial/'exports/mix.wav')
    data={'version':1,'label':'Outdoor campaign · delivery checklist','assets':[
      {'path':'exports/vertical-preview.mp4','kind':'video','width':360,'height':640,'fps':'30000/1001','video_codec':'h264','audio':'require','audio_hz':48000,'min_seconds':1.95,'max_seconds':2.1},
      {'path':'exports/mix.wav','kind':'audio','audio_hz':48000,'min_seconds':1.95,'max_seconds':2.1},
      {'path':'exports/captions.srt','kind':'file','sha256':hashlib.sha256((ready/'exports/captions.srt').read_bytes()).hexdigest(),'max_bytes':1000}]}
    spec=work/'handoff.json';spec.write_text(json.dumps(data,indent=2),encoding='utf8')
    return trial,ready,spec


def demo(work):
    bad,good,spec=fixtures(work)
    for folder,label,result in [(bad,'blocked',1),(good,'ready',0)]:
        assert main([str(folder),str(spec),'--html',str(work/f'{label}.html'),'--json',str(work/f'{label}.json')])==result
    return json.loads((work/'blocked.json').read_text()),json.loads((work/'ready.json').read_text())


class AuditTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)

    @unittest.skipUnless(shutil.which('ffmpeg'),'FFmpeg CLI needed for synthetic media integration fixture')
    def test_real_synthetic_media_blocks_then_passes(self):
        bad,good=demo(self.root)
        self.assertFalse(bad['passed']);self.assertTrue(good['passed']);self.assertEqual(bad['blockers'],7);self.assertEqual(good['blockers'],0)
        measured=good['assets'][0]['actual']; self.assertEqual((measured['width'],measured['height'],measured['fps'],measured['audio_hz']),(360,640,'30000/1001',48000));self.assertEqual(measured['video_codec'],'h264')
        self.assertIn('missing',bad['assets'][2]['issues'][0]['message']);self.assertIn('Audio is required',str(bad['assets'][0]['issues']))

    def test_hash_duplicates_and_mismatch(self):
        for f in ['a.txt','b.txt']:(self.root/f).write_text('same')
        result=check(self.root,[{'path':'a.txt','kind':'file','sha256':'0'*64},{'path':'b.txt','kind':'file'}])
        self.assertEqual([i['level'] for i in result[0]['issues']],['blocker','warning']);self.assertIn('Byte-identical',result[1]['issues'][0]['message'])

    def test_escape_and_invalid_manifest_are_rejected(self):
        spec=self.root/'manifest.json'
        for item in [{'path':'../clip.mp4','kind':'video'},{'path':'a.mp4','kind':'video','fps':'30/0'}, {'path':'a.txt','kind':'file','audio':'require'},{'path':'a.m3u8','kind':'video'}]:
            spec.write_text(json.dumps({'version':1,'assets':[item]}));self.assertRaises(ValueError,manifest,spec)
        outside=self.root/'elsewhere';outside.write_text('secret-ish data');area=self.root/'delivery';area.mkdir();(area/'alias.txt').symlink_to(outside)
        result=check(area,[{'path':'alias.txt','kind':'file'}]);self.assertEqual(result[0]['actual'],{});self.assertIn('outside',result[0]['issues'][0]['message'])

    def test_bad_container_and_required_file_still_reported(self):
        (self.root/'bad.mp4').write_text('not a video')
        result=check(self.root,[{'path':'bad.mp4','kind':'video'},{'path':'missing','kind':'file'}]);self.assertEqual([i['level'] for r in result for i in r['issues']],['blocker','blocker'])

    def test_output_never_overwrites_deliverables(self):
        spec=self.root/'manifest.json';spec.write_text(json.dumps({'version':1,'assets':[{'path':'test.txt','kind':'file'}]}));source=self.root/'test.txt';source.write_text('keep me')
        with self.assertRaises(SystemExit) as error:main([str(self.root),str(spec),'--json',str(source)])
        self.assertEqual(error.exception.code,2);self.assertEqual(source.read_text(),'keep me')


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--demo',type=Path);a=p.parse_args()
    if a.demo:demo(a.demo)
    else:unittest.main(argv=['media_handoff_qa_test.py'])
