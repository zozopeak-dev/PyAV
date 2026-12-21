# SPDX-License-Identifier: BSD-3-Clause
"""Verify explicit audio assignments and decoded timing against local MP4/MOV video."""
import argparse,csv,json,re
from fractions import Fraction
from html import escape
from io import StringIO
from pathlib import Path
import av

LAYOUTS={'mono','stereo','2.1','quad','5.1','5.1(side)','7.1'}
SAFE=re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}')


def specification(path):
    def pairs(raw):
        clean=dict(raw)
        if len(clean)!=len(raw):raise ValueError('Duplicate manifest field.')
        return clean
    with path.open('rb') as f:raw=f.read(80_001)
    if len(raw)>80_000:raise ValueError('Manifest exceeds 80 KB.')
    m=json.loads(raw.decode('utf-8-sig'),object_pairs_hook=pairs)
    if not isinstance(m,dict) or set(m)!={'tolerance_ms','tracks'} or type(m['tolerance_ms']) is not int or not 0<=m['tolerance_ms']<=1000 or not isinstance(m['tracks'],list) or not 1<=len(m['tracks'])<=12:raise ValueError('Set an integer tolerance from 0–1,000 ms and list 1–12 audio assignments.')
    slots=set();roles=set()
    for row in m['tracks']:
        if not isinstance(row,dict) or set(row)!={'audio_slot','role','layout','sample_rate'}:raise ValueError('Each assignment needs audio_slot, role, layout and sample_rate.')
        n,r,l,h=[row[k] for k in ('audio_slot','role','layout','sample_rate')]
        if type(n) is not int or not 1<=n<=12 or n in slots or not isinstance(r,str) or not SAFE.fullmatch(r) or r.casefold() in roles or not isinstance(l,str) or l not in LAYOUTS or type(h) is not int or not 8000<=h<=192000:raise ValueError('Invalid or repeated audio slot or role, unsupported layout, or sample rate outside 8–192 kHz.')
        slots.add(n);roles.add(r.casefold())
    return m


def ms(sec):return round(float(sec*1000),3)


def measure(path):
    if path.suffix.lower() not in ('.mp4','.mov') or not path.is_file() or path.stat().st_size>2_000_000_000:raise ValueError('Choose a local MP4/MOV file no larger than 2 GB.')
    with path.open('rb') as disk, av.open(disk,mode='r',format='mov',container_options={'enable_drefs':'0','use_absolute_path':'0'}) as media:
        video=[v for v in media.streams.video if not (v.disposition & v.disposition.attached_pic)];audio=list(media.streams.audio)
        if len(video)!=1 or len(audio)>12:raise ValueError('Expected one non-cover video stream and at most 12 audio streams.')
        indexes={s.index:i for i,s in enumerate(audio,1)};stats={s.index:{'first':None,'end':None,'last_end':None,'breaks':0,'signature':None,'count':0,'bad':False} for s in video+audio}
        count=0
        for packet in media.demux(video+audio):
            info=stats[packet.stream.index];slot=indexes.get(packet.stream.index)
            for frame in packet.decode():
                count+=1;info['count']+=1
                if count>150_000:raise ValueError('Decode budget exceeded. Use a shorter QA clip.')
                if frame.pts is None or not frame.time_base:info['bad']=True;continue
                start=frame.pts*frame.time_base
                if slot is not None:
                    if not frame.sample_rate or not frame.samples:info['bad']=True;continue
                    signature=(frame.layout.name,frame.sample_rate);duration=Fraction(frame.samples,frame.sample_rate)
                    if info['signature'] is not None and info['signature']!=signature:info['bad']=True
                    info['signature']=signature
                    if info['last_end'] is not None and abs(start-info['last_end'])>max(frame.time_base,Fraction(1,frame.sample_rate)):info['breaks']+=1
                elif frame.duration and frame.duration>0:duration=frame.duration*frame.time_base
                else:info['bad']=True;continue
                end=start+duration
                info['first']=start if info['first'] is None else min(info['first'],start)
                info['end']=end if info['end'] is None else max(info['end'],end)
                info['last_end']=end
        return stats[video[0].index],{i:stats[k] for k,i in indexes.items()}


def verify(path,m):
    video,audio=measure(path);rows=[];tol=Fraction(m['tolerance_ms'],1000)
    for req in sorted(m['tracks'],key=lambda r:r['audio_slot']):
        slot=req['audio_slot'];s=audio.get(slot);observed=None;issues=[]
        if s is None:issues.append('Assigned audio slot is missing.')
        else:
            layout,rate=s['signature'] or (None,None)
            observed={'layout':layout,'sample_rate':rate,'start_drift_ms':None,'end_drift_ms':None,'continuity_breaks':s['breaks']}
            if layout!=req['layout']:issues.append(f'Layout is {layout or "unknown"}; expected {req["layout"]}.')
            if rate!=req['sample_rate']:issues.append(f'Sample rate is {rate or "unknown"}; expected {req["sample_rate"]} Hz.')
            if s['bad'] or s['first'] is None:issues.append('Audio timestamps or decoded frame format were not consistently measurable.')
            elif not video['bad'] and video['first'] is not None:
                for key,bound in (('start','first'),('end','end')):
                    delta=s[bound]-video[bound];observed[key+'_drift_ms']=ms(delta)
                    if abs(delta)>tol:issues.append(f'Audio {key} differs from video by {ms(delta):g} ms; limit ±{m["tolerance_ms"]} ms.')
            if s['breaks']:issues.append(f'{s["breaks"]} decoded audio gaps or overlaps exceed one timing tick.')
        rows.append({'expected':req,'observed':observed,'issues':issues})
    batch=[];extra=sorted(audio.keys()-{r['audio_slot'] for r in m['tracks']})
    if extra:batch.append('Unexpected audio slots: '+', '.join(map(str,extra))+'.')
    if video['bad'] or video['first'] is None:batch.append('Decoded video boundaries could not be verified.')
    return {'video':path.name,'tolerance_ms':m['tolerance_ms'],'audio_slots':len(audio),'rows':rows,'batch_issues':batch,'blockers':len(batch)+sum(len(r['issues']) for r in rows),'passed':not (batch or any(r['issues'] for r in rows))}


def assignments(r):
    if not r['passed']:return None
    out=StringIO(newline='');w=csv.writer(out);w.writerow(('audio_slot','role','layout','sample_rate','start_drift_ms','end_drift_ms'))
    for row in r['rows']:
        x,y=row['expected'],row['observed'];w.writerow([x['audio_slot'],x['role'],y['layout'],y['sample_rate'],y['start_drift_ms'],y['end_drift_ms']])
    return out.getvalue()


def render(r):
    e=lambda x:escape(str(x),quote=True);cards=[]
    for row in r['rows']:
        x,y=row['expected'],row['observed'];issues=''.join(f'<li>{e(i)}</li>' for i in row['issues']);actual='No observed stream'
        if y:
            start,end=y['start_drift_ms'],y['end_drift_ms'];actual=f"Observed {y['layout'] or 'unknown'} · {y['sample_rate'] or 'unknown'} Hz"+(f' · drift {start:g} ms at start and {end:g} ms at end' if start is not None else '')
        cards.append(f'<article><h2>Audio {x["audio_slot"]} · {e(x["role"])}</h2><p>Expected {e(x["layout"])} · {x["sample_rate"]:,} Hz</p><p>{e(actual)}</p>'+ (f'<ul class="error">{issues}</ul>' if issues else '<p class="ok">Assignment verified.</p>')+'</article>')
    batch=''.join(f'<p class="error">{e(i)}</p>' for i in r['batch_issues'])
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Audio Track Handoff QA</title><style>*{{box-sizing:border-box}}body{{margin:0;background:#111d30;color:#f0f6ff;font:16px/1.5 system-ui}}main{{max-width:940px;margin:auto;padding:1.65rem 1rem}}h1{{font-size:clamp(2rem,5vw,3.2rem);margin:.28rem 0}}h2{{font-size:1.2rem;margin:0;overflow-wrap:anywhere}}p{{margin:.35rem 0;color:#c7d8ea}}article,.badge{{background:#1c304b;border:1px solid #466381;border-radius:.62rem;padding:.6rem .9rem}}article{{margin:.64rem 0}}.badge{{display:inline-block;margin:.6rem 0}}.ok,strong{{color:#abefdf}}.error{{color:#ffc5d1}}</style></head><body><main><strong>PyAV extension · Offline audio delivery QA</strong><h1>Audio Track Handoff QA</h1><div class="badge">{'PASS' if r['passed'] else 'BLOCKED'} · {r['blockers']} blockers</div><p>{e(r['video'])} · {r['audio_slots']} audio slots · ±{r['tolerance_ms']} ms allowable boundary drift</p>{batch}{''.join(cards)}<p>{'Verified audio assignments available in CSV.' if r['passed'] else 'Assignment CSV withheld.'} Timing checks use decoded boundaries and do not assess lip sync, the audible content or loudness.</p></main></body></html>'''


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('video',type=Path);p.add_argument('manifest',type=Path);p.add_argument('--json',type=Path);p.add_argument('--html',type=Path);p.add_argument('--csv',type=Path);a=p.parse_args(argv)
    try:
        paths=[x.resolve() for x in (a.video,a.manifest,a.json,a.html,a.csv) if x]
        if len(set(paths))!=len(paths) or a.csv and a.csv.exists():raise ValueError('Use distinct paths and a new assignment CSV path.')
        r=verify(a.video,specification(a.manifest))
        if a.json:a.json.write_text(json.dumps(r,indent=2)+'\n',encoding='utf8')
        if a.html:a.html.write_text(render(r),encoding='utf8')
        if a.csv and r['passed']:
            with a.csv.open('x',encoding='utf8',newline='') as f:f.write(assignments(r))
        print(f"{'PASS' if r['passed'] else 'BLOCKED'} | {r['audio_slots']} audio slots | {r['blockers']} blockers")
        return 0 if r['passed'] else 1
    except (OSError,ValueError,RecursionError,av.error.FFmpegError) as e:p.exit(2,f'Input or report error: {e}\n')

if __name__=='__main__':raise SystemExit(main())
