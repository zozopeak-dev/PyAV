# SPDX-License-Identifier: BSD-3-Clause
import csv
from fractions import Fraction
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from edit_cut_list_qa import FIELDS, main, read_manifest, audit, csv_report, scan

GOOD=[['intro','timeline-24.mp4','24','0','24'],['scene','timeline-ntsc.mp4','30000/1001','0','60']]
BAD=[['intro','timeline-24.mp4','24','0','24'],['same','timeline-24.mp4','24','0','24'],['reuse','timeline-24.mp4','24','12','36'],['outside','timeline-24.mp4','24','36','51'],['rate','timeline-ntsc.mp4','29.97','0','60']]


def clip(path,rate,frames,variable=False):
    cmd=['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-y','-f','lavfi','-i',f'testsrc2=size=192x108:rate={rate}']
    if variable:cmd+=['-vf',"setpts=PTS+gte(N\\,10)*3",'-fps_mode','vfr']
    subprocess.run([*cmd,'-frames:v',str(frames),'-c:v','libx264','-pix_fmt','yuv420p',str(path)],check=True)


def sources(root):
    root.mkdir(parents=True,exist_ok=True);clip(root/'timeline-24.mp4','24',48);clip(root/'timeline-ntsc.mp4','30000/1001',60)


def manifest(p,rows):
    with p.open('w',newline='',encoding='utf-8') as f:
        w=csv.writer(f);w.writerow(FIELDS);w.writerows(rows)
    return p


def demo(folder):
    clips=folder/'media';sources(clips)
    for k,rows,code in [('review',BAD,1),('ready',GOOD,0)]:
        path=manifest(folder/f'{k}-input.csv',rows)
        assert main([str(clips),str(path),'--html',str(folder/f'{k}.html'),'--json',str(folder/f'{k}.json'),'--csv',str(folder/f'{k}-handoff.csv')])==code


class CutList(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=TemporaryDirectory();cls.addClassCleanup(tmp.cleanup);cls.work=Path(tmp.name);cls.clips=cls.work/'media';sources(cls.clips)
    def inspect(self,items,strict=False,frame_budget=150000):return audit(self.clips,read_manifest(manifest(self.work/'input.csv',items)),strict,frame_budget)
    def test_exact_rate_count_time_base_and_offsets(self):
        r=self.inspect(GOOD);self.assertTrue(r['passed']);a,b=r['rows'];self.assertEqual(r['verified_duration_exact_seconds'],'1501/500');self.assertEqual(a['source']['frames'],48);self.assertEqual(b['source']['frames'],60);self.assertEqual(b['source']['fps'],'30000/1001')
        self.assertEqual(b['duration_exact_seconds'],'1001/500');self.assertEqual((b['sequence_start_exact_seconds'],b['sequence_end_exact_seconds']),('1','1501/500'));self.assertTrue(Fraction(b['source']['time_base'])>0);self.assertIn('ready',csv_report(r))
    def test_bad_range_decimal_mismatch_and_reuse(self):
        r=self.inspect(BAD);self.assertFalse(r['passed']);self.assertEqual((r['blockers'],r['warnings']),(2,2));self.assertEqual({x['code'] for row in r['rows'] for x in row['issues']},{'duplicate','overlap','frame_rate','outside_source'});self.assertTrue(all(x['sequence_start_exact_seconds'] is None for x in r['rows']));self.assertIn('review only',csv_report(r))
    def test_half_open_touch_and_strict_duplicate(self):
        rest=['after','timeline-24.mp4','24','24','48'];self.assertEqual(self.inspect([GOOD[0],rest])['warnings'],0)
        dup=[GOOD[0],['copy',*GOOD[0][1:]]];self.assertTrue(self.inspect(dup)['passed']);self.assertFalse(self.inspect(dup,True)['passed'])
    def test_variable_frame_grid_refused(self):
        p=self.clips/'variable.mp4';clip(p,'24',24,True)
        with self.assertRaisesRegex(ValueError,'constant-rate'):scan(p,100)
        self.assertEqual(self.inspect([['vfr','variable.mp4','24','0','10']])['rows'][0]['issues'][0]['code'],'media')
    def test_path_traversal_symlink_and_output_guard(self):
        p=manifest(self.work/'bad.csv',[['a','../hidden.mp4','24','0','24']])
        with self.assertRaisesRegex(ValueError,'relative'):read_manifest(p)
        outside=self.work/'external.mp4';outside.touch();link=self.clips/'link.mp4';link.symlink_to(outside)
        self.assertEqual(self.inspect([['a','link.mp4','24','0','24']])['rows'][0]['issues'][0]['code'],'scope')
        p=manifest(self.work/'valid.csv',GOOD);data=(self.clips/'timeline-24.mp4').stat().st_size
        with self.assertRaises(SystemExit) as e:main([str(self.clips),str(p),'--json',str(self.clips/'timeline-24.mp4')])
        self.assertEqual(e.exception.code,2)
        self.assertEqual((self.clips/'timeline-24.mp4').stat().st_size,data)
    def test_budget_and_corrupted_clip(self):
        p=self.clips/'truncated.mp4';p.write_text('not a video')
        r=self.inspect([['corrupt','truncated.mp4','24','0','10']]);self.assertEqual(r['blockers'],1);self.assertEqual(r['clips_verified'],0)
        r=self.inspect(GOOD,False,10);self.assertEqual(r['blockers'],2)
    def test_integration_output_shape(self):
        with TemporaryDirectory() as tmp:
            folder=Path(tmp);demo(folder)
            r=json.loads((folder/'ready.json').read_text());self.assertEqual(r['verified_duration_exact_seconds'],'1501/500')
            with (folder/'ready-handoff.csv').open() as f: data=list(csv.DictReader(f))
            self.assertEqual([(r['cut_id'],r['sequence_end_exact_seconds']) for r in data],[('intro','1'),('scene','1501/500')]);self.assertIn('3.0020 s', (folder/'ready.html').read_text())

if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--demo':demo(Path(sys.argv[2]))
    else:unittest.main()
