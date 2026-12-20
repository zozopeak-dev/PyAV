# SPDX-License-Identifier: BSD-3-Clause
"""Decode local video, check frame cuts against actual delivery, and export a handoff worklist."""
from __future__ import annotations
from argparse import ArgumentParser
from collections import defaultdict
import csv
from fractions import Fraction
from html import escape
from io import StringIO
import json
from pathlib import Path,PurePosixPath
import re
import av

FIELDS=('cut_id','clip','fps','in_frame','out_frame')
EXACT=re.compile(r'[0-9]+(?:/[1-9][0-9]*|\.[0-9]+)?')
FRAME=re.compile(r'[0-9]{1,8}')
IDENT=re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,31}')
PART=re.compile(r'[A-Za-z0-9_][ A-Za-z0-9_.-]{0,79}')


def read_manifest(path):
    with path.open('rb') as f:raw=f.read(300_001)
    if len(raw)>300_000:raise ValueError('CSV exceeds 300 KB.')
    table=csv.DictReader(StringIO(raw.decode('utf-8-sig'),newline=''),strict=True)
    if list(table.fieldnames or [])!=list(FIELDS):raise ValueError('Expected the five columns in order: '+','.join(FIELDS)+'.')
    rows=[];seen=set()
    for n,row in enumerate(table,2):
        if len(rows)>=500:raise ValueError('At most 500 cuts per batch.')
        if None in row or None in row.values():raise ValueError(f'CSV row {n} has the wrong number of fields.')
        name,clip,rate,a,b=[row[k].strip() for k in FIELDS];rel=PurePosixPath(clip)
        if not IDENT.fullmatch(name) or name.casefold() in seen:raise ValueError(f'CSV row {n} has an invalid or duplicate cut ID.')
        if len(clip)>220 or rel.as_posix()!=clip or rel.suffix.lower() not in ('.mp4','.mov') or not all(PART.fullmatch(x) for x in rel.parts):raise ValueError(f'CSV row {n} must give a relative .mp4 or .mov path without traversal.')
        if len(rate)>14 or not EXACT.fullmatch(rate) or not 0<Fraction(rate)<=240:raise ValueError(f'CSV row {n} must give a positive frame rate no greater than 240.')
        if not FRAME.fullmatch(a) or not FRAME.fullmatch(b):raise ValueError(f'CSV row {n} must use nonnegative integer frame indices.')
        seen.add(name.casefold());rows.append({'cut_id':name,'clip':clip,'fps':str(Fraction(rate)),'in_frame':int(a),'out_frame':int(b)})
    if not rows:raise ValueError('The cut list is empty.')
    if len({r['clip'] for r in rows})>30:raise ValueError('At most 30 clips per batch.')
    return rows


def scan(path,max_frames):
    """Check actual PTS in presentation order rather than trusting container frame counts."""
    if not path.is_file():raise ValueError('Clip is missing or not a regular file.')
    if path.stat().st_size>2_000_000_000:raise ValueError('Clip exceeds the 2 GB scanning limit.')
    with path.open('rb') as fh, av.open(fh,mode='r',format='mov',container_options={'enable_drefs':'0','use_absolute_path':'0'}) as media:
        videos=[v for v in media.streams.video if not (v.disposition & v.disposition.attached_pic)]
        if len(videos)!=1:raise ValueError('Exactly one non-cover video stream is required.')
        stream=videos[0];rate=stream.average_rate
        if not rate or not 0<rate<=240:raise ValueError('Clip has no supported average frame rate.')
        first=None;num=0
        for f in media.decode(stream):
            num+=1
            if num>max_frames:raise ValueError('Clip exceeded remaining per-run decode frame budget.')
            if f.pts is None or f.time_base is None:raise ValueError('Frame without time information; cannot verify exact cuts.')
            moment=f.pts*f.time_base
            if first is None:first=moment
            if moment-first!=Fraction(num-1,1)/rate:raise ValueError('Decoded presentation timestamps are not an exact constant-rate frame grid.')
        if not num:raise ValueError('No frames were decoded.')
        return {'frames':num,'fps':str(rate),'time_base':str(stream.time_base),'first_seconds':str(first)}


def audit(root,source,strict=False,frame_budget=150000):
    root=root.resolve(strict=True)
    if not root.is_dir():raise ValueError('Clip root is not a directory.')
    info={};bad={};aliases={};reports=[];segment_seen=set();valid=[];left=frame_budget
    for item in source:
        row={**item,'issues':[],'duration_exact_seconds':None,'sequence_start_exact_seconds':None,'sequence_end_exact_seconds':None,'source':None};reports.append(row)
        def add(code,sev,msg):row['issues'].append({'code':code,'level':sev,'detail':msg})
        if item['clip'] not in aliases:
            local=(root/item['clip']).resolve()
            aliases[item['clip']]=local if local.is_relative_to(root) else None
        resolved=aliases[item['clip']]
        if resolved is None:add('scope','blocker','Clip path resolves outside the supplied folder.');continue
        if resolved not in info and resolved not in bad:
            try:
                # Reserve the per-run budget even for failed scans to limit repeated work.
                allowance=min(left,30000)
                if allowance<=0:raise ValueError('The per-run decode frame budget was exhausted, including failed scans.')
                left-=allowance
                info[resolved]=scan(resolved,allowance)
                left+=allowance-info[resolved]['frames']
            except (ValueError,OSError,av.error.FFmpegError) as e:bad[resolved]=str(e) if type(e) is ValueError else 'Could not open or decode the expected local video.'
        if resolved in bad:add('media','blocker',bad[resolved]);continue
        data=info[resolved];row['source']=data;s,e=item['in_frame'],item['out_frame'];rate=Fraction(item['fps'])
        if item['fps']!=data['fps']:add('frame_rate','blocker',f'Declared FPS {item["fps"]} does not match decoded source FPS {data["fps"]}.')
        if s>=e:add('empty_or_reversed','blocker','Out frame must be greater than in frame.')
        if e>data['frames'] or s>=data['frames']:add('outside_source','blocker',f'Cut is outside the available frame range [0, {data["frames"]}).')
        if row['issues']:continue
        dup=(resolved,s,e)
        if dup in segment_seen:add('duplicate','warning','This exact source range already appears in the list.')
        segment_seen.add(dup);row['duration_exact_seconds']=str((e-s)/rate);valid.append((resolved,s,e,row))
    groups=defaultdict(list)
    for key,s,e,row in valid:groups[key].append((s,e,row))
    for segments in groups.values():
        right=0;previous=set()
        for s,e,row in sorted(segments,key=lambda x:(x[0],-x[1])):
            if s<right and (s,e) not in previous:row['issues'].append({'code':'overlap','level':'warning','detail':'This cut reuses some frames from another range of the same source.'})
            right=max(right,e);previous.add((s,e))
    total=sum((Fraction(r['duration_exact_seconds']) for _,_,_,r in valid),Fraction(0))
    blockers=sum(i['level']=='blocker' for r in reports for i in r['issues']);warnings=sum(i['level']=='warning' for r in reports for i in r['issues'])
    passed=not (blockers or (strict and warnings))
    if passed:
        cursor=Fraction(0)
        for _,_,_,row in valid:
            row['sequence_start_exact_seconds']=str(cursor);cursor+=Fraction(row['duration_exact_seconds']);row['sequence_end_exact_seconds']=str(cursor)
    return {'rows':reports,'passed':passed,'blockers':blockers,'warnings':warnings,'clips_verified':len(info),'valid_cuts':len(valid),'verified_duration_exact_seconds':str(total)}


def csv_report(r):
    out=StringIO(newline='');fields=[*FIELDS,'duration_exact_seconds','sequence_start_exact_seconds','sequence_end_exact_seconds','check_codes','status'];w=csv.DictWriter(out,fields);w.writeheader()
    for row in r['rows']:
        data={k:row[k] for k in fields[:-2]};data['check_codes']=';'.join(i['code'] for i in row['issues']);data['status']='ready' if r['passed'] else 'review only';w.writerow(data)
    return out.getvalue()


def render(r):
    t=lambda x:escape(str(x),quote=True)
    rows=[]
    for x in r['rows']:
        source=x['source'];lines=''.join(f'<li class="{i["level"]}">{t(i["detail"])}</li>' for i in x['issues']) or '<li>Cut range verified.</li>'
        actual=f'{source["frames"]} decoded frames · FPS {source["fps"]} · time base {source["time_base"]}' if source else 'Source could not be verified'
        length=f'{float(Fraction(x["duration_exact_seconds"])):.4f} s ({x["duration_exact_seconds"]} exactly)' if x['duration_exact_seconds'] else 'Not verified'
        rows.append(f'<article><h2>{t(x["cut_id"])} · {t(x["clip"])}</h2><p>{t(actual)}</p><p>Frames [{x["in_frame"]}, {x["out_frame"]}) · {t(length)}</p><ul>{lines}</ul></article>')
    seconds=Fraction(r['verified_duration_exact_seconds'])
    label=lambda n,s:f'{n} {s}'+('s' if n!=1 else '')
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Python Edit Cut List QA</title><style>
*{{box-sizing:border-box}}body{{margin:0;background:#111d2d;color:#eff6ff;font:16px/1.5 system-ui}}main{{max-width:1000px;margin:auto;padding:1.6rem 1rem}}h1{{font-size:clamp(2rem,5vw,3.1rem);margin:.2rem 0}}h2{{font-size:1.2rem;margin:0;overflow-wrap:anywhere}}p{{color:#c7d8eb;margin:.35rem 0}}.tag,strong{{color:#a8eadc}}article,.badges b{{background:#1c3048;border:1px solid #415c76;border-radius:.56rem;padding:.55rem .75rem}}article{{margin:.6rem 0}}.badges{{display:flex;flex-wrap:wrap;gap:.5rem;margin:.9rem 0}}ul{{margin:.25rem 0;padding-left:1.25rem}}.blocker{{color:#ffc5cf}}.warning{{color:#ffe4a7}}
</style></head><body><main><div class="tag">PyAV extension · Offline delivery QA</div><h1>Python Edit Cut List QA</h1><div class="badges"><b>{'PASS' if r['passed'] else 'BLOCKED'}</b><b>{label(r['clips_verified'],'decoded clip')}</b><b>{r['valid_cuts']}/{len(r['rows'])} verified cuts</b><b>{label(r['blockers'],'blocker')}</b><b>{label(r['warnings'],'warning')}</b></div><p>Verified cuts sum to <strong>{float(seconds):.4f} s</strong> ({seconds} exactly). {'Sequence offsets are in the CSV and JSON.' if r['passed'] else 'Review only. Sequence offsets are withheld on a blocked run.'}</p>{''.join(rows)}<p>Starts are inclusive, ends are exclusive. This checks exact decoded video timing, not audio sync, transitions or export quality.</p></main></body></html>'''


def main(argv=None):
    p=ArgumentParser(description=__doc__);p.add_argument('root',type=Path);p.add_argument('manifest',type=Path);p.add_argument('--html',type=Path);p.add_argument('--json',type=Path);p.add_argument('--csv',type=Path);p.add_argument('--strict',action='store_true');a=p.parse_args(argv)
    try:
        root=a.root.resolve(strict=True);outs=[x.resolve() for x in (a.html,a.json,a.csv) if x]
        if len(set(outs))!=len(outs) or any(x.is_relative_to(root) or x==a.manifest.resolve() for x in outs):raise ValueError('Write distinct reports outside the media folder, away from the manifest.')
        r=audit(root,read_manifest(a.manifest),a.strict)
        if a.html:a.html.write_text(render(r),encoding='utf-8')
        if a.json:a.json.write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        if a.csv:a.csv.write_bytes(csv_report(r).encode('utf-8'))
        print(f"{'PASS' if r['passed'] else 'BLOCKED'} | {r['valid_cuts']}/{len(r['rows'])} verified ranges | {r['blockers']} blockers | {r['warnings']} warnings")
        return 0 if r['passed'] else 1
    except (OSError,ValueError,csv.Error,RuntimeError) as e:p.exit(2,f'Input or report error: {e}\n')

if __name__=='__main__':raise SystemExit(main())
