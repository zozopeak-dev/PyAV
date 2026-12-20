# SPDX-License-Identifier: BSD-3-Clause
"""Check a local media delivery against a JSON handoff manifest using PyAV."""
from __future__ import annotations
import argparse
from collections import defaultdict
from fractions import Fraction
import hashlib
from html import escape
import json
import math
from pathlib import Path, PurePosixPath
import re
import av

DEMUX = {'.mp4':'mov','.mov':'mov','.m4v':'mov','.mkv':'matroska','.webm':'matroska','.wav':'wav','.flac':'flac','.mp3':'mp3'}
FIELDS = {'path','kind','width','height','fps','fps_tolerance','min_seconds','max_seconds','video_codec','audio','audio_hz','max_bytes','sha256'}
VIDEO = {'width','height','fps','fps_tolerance','video_codec'}
MEDIA = VIDEO | {'min_seconds','max_seconds','audio','audio_hz'}


def positive_number(value):
    return type(value) in (int,float) and math.isfinite(value) and value>=0


def path_parts(raw):
    if not isinstance(raw,str) or not raw or len(raw)>240 or '\\' in raw or ':' in raw or '\x00' in raw:
        raise ValueError('Each asset path must be a relative POSIX path.')
    p=PurePosixPath(raw)
    if p.is_absolute() or not p.parts or '..' in p.parts or p.as_posix()!=raw:
        raise ValueError('Asset paths cannot use traversal, redundant separators or absolute roots.')
    return p


def manifest(path):
    with Path(path).open('rb') as f: data=f.read(2_000_001)
    if len(data)>2_000_000: raise ValueError('Manifest over 2 MB.')
    obj=json.loads(data.decode('utf-8-sig'))
    if not isinstance(obj,dict) or type(obj.get('version')) is not int or obj['version']!=1 or set(obj)-{'version','label','assets'}:
        raise ValueError('Manifest must use version 1 and may have label and assets fields only.')
    assets=obj.get('assets'); label=obj.get('label','Media delivery')
    if not isinstance(label,str) or not 1<=len(label)<=120 or not isinstance(assets,list) or not 1<=len(assets)<=300:
        raise ValueError('Provide a short label and a list of 1 to 300 assets.')
    seen=set()
    for item in assets:
        if not isinstance(item,dict) or set(item)-FIELDS or not isinstance(item.get('kind'),str) or item['kind'] not in ('video','audio','file'):
            raise ValueError('Each asset needs a supported kind (video/audio/file); unknown fields are rejected.')
        p=path_parts(item.get('path'))
        if p.as_posix().casefold() in seen: raise ValueError('Repeated asset path (case-insensitive).')
        seen.add(p.as_posix().casefold())
        if item['kind']!='file' and p.suffix.lower() not in DEMUX: raise ValueError(f'Unsupported local media extension for {p}.')
        if (item['kind']=='file' and set(item)&MEDIA) or (item['kind']=='audio' and set(item)&VIDEO):
            raise ValueError(f'Media requirements do not match the declared kind for {p}.')
        for k in ('width','height','audio_hz','max_bytes'):
            if k in item and (type(item[k]) is not int or not 0<item[k]<=10**15): raise ValueError(f'{k} must be a positive integer for {p}.')
        for k in ('min_seconds','max_seconds','fps_tolerance'):
            if k in item and (not positive_number(item[k]) or item[k]>10**9): raise ValueError(f'{k} must be a finite nonnegative number for {p}.')
        if item.get('min_seconds',0)>item.get('max_seconds',math.inf): raise ValueError(f'Duration bounds are reversed for {p}.')
        if 'fps' in item:
            try:
                raw=item['fps']; freq=Fraction(str(raw)) if type(raw) in (float,int,str) and len(str(raw))<24 else Fraction(0)
                if not 0<freq<=240: raise ValueError
            except (ValueError,ZeroDivisionError) as err: raise ValueError(f'Provide FPS up to 240, e.g. "30000/1001", for {p}.') from err
        if 'fps_tolerance' in item and 'fps' not in item: raise ValueError(f'fps_tolerance requires fps for {p}.')
        if 'audio' in item and (not isinstance(item['audio'],str) or item['audio'] not in ('require','forbid')): raise ValueError(f'audio must be require or forbid for {p}.')
        if (item['kind']=='audio' or 'audio_hz' in item) and item.get('audio')=='forbid': raise ValueError(f'Conflicting audio requirements for {p}.')
        if 'video_codec' in item and (not isinstance(item['video_codec'],str) or not re.fullmatch('[a-z0-9_]{1,24}',item['video_codec'])): raise ValueError(f'Use a PyAV codec name like h264 for {p}.')
        if 'sha256' in item and (not isinstance(item['sha256'],str) or not re.fullmatch('[a-fA-F0-9]{64}',item['sha256'])): raise ValueError(f'Invalid SHA-256 for {p}.')
    return label,assets


def probe(path):
    # Explicit demuxer and a local file object: no HLS, playlist or user-provided protocol URL.
    with path.open('rb') as disk:
        opts={'enable_drefs':'0','use_absolute_path':'0'} if DEMUX[path.suffix.lower()]=='mov' else {}
        with av.open(disk,mode='r',format=DEMUX[path.suffix.lower()],container_options=opts) as media:
            video=[s for s in media.streams.video if not (s.disposition & s.disposition.attached_pic)]
            audio=list(media.streams.audio)
            v=video[0] if video else None; a=audio[0] if audio else None
            seconds=float(media.duration/av.time_base) if media.duration is not None else None
            if seconds is not None and (seconds<0 or not math.isfinite(seconds)): seconds=None
            return {'width':v.codec_context.width if v else None, 'height':v.codec_context.height if v else None,
                    'fps':str(v.average_rate) if v and v.average_rate else None, 'video_codec':v.codec_context.name if v else None,
                    'video_streams':len(video),'audio_streams':len(audio),'audio_hz':a.codec_context.sample_rate if a else None,'seconds':seconds}


def check(root,specs):
    root=Path(root).resolve(strict=True)
    if not root.is_dir():raise ValueError('Delivery root must be a folder.')
    rows=[];groups=defaultdict(list)
    for spec in specs:
        p=spec['path'];kind=spec['kind'];candidate=root/p
        field=[];row={'asset':p,'kind':kind,'expected':{k:v for k,v in spec.items() if k not in ('path','kind')},'actual':{},'issues':field};rows.append(row)
        def add(level,message):field.append({'level':level,'message':message})
        try:
            path=candidate.resolve()
            if not path.is_relative_to(root): add('blocker','Path resolves outside the delivery folder.');continue
            if not path.is_file(): add('blocker','Expected asset is missing.');continue
            size=path.stat().st_size;row['actual']['bytes']=size
            if not size:add('blocker','Asset is empty.');continue
            h=hashlib.sha256()
            with path.open('rb') as stream:
                for chunk in iter(lambda:stream.read(1024*1024),b''):h.update(chunk)
            sha=h.hexdigest();row['actual']['sha256']=sha;groups[sha].append(row)
            if 'sha256' in spec and sha.lower()!=spec['sha256'].lower():add('blocker','SHA-256 differs from the approved manifest.')
            if 'max_bytes' in spec and size>spec['max_bytes']:add('blocker',f"Size is {size:,} bytes; maximum {spec['max_bytes']:,}.")
            if kind=='file':continue
            details=probe(path);row['actual'].update(details)
            if kind=='video' and details['video_streams']==0:add('blocker','No video stream is present.')
            if kind=='audio' and details['audio_streams']==0:add('blocker','No audio stream is present.')
            if spec.get('audio')=='require' and not details['audio_streams']:add('blocker','Audio is required but absent.')
            if spec.get('audio')=='forbid' and details['audio_streams']:add('blocker','Audio is forbidden but present.')
            for key in ('width','height','video_codec','audio_hz'):
                if key in spec and details[key]!=spec[key]:add('blocker',f'{key}: found {details[key]}, expected {spec[key]}.')
            if 'fps' in spec:
                actual=details['fps'];wanted=Fraction(str(spec['fps']));maximum=spec.get('fps_tolerance',0.01)
                if actual is None or abs(float(Fraction(actual)-wanted))>maximum:add('blocker',f'Average FPS {actual} differs from {wanted} (±{maximum:g}).')
            seconds=details['seconds']
            if 'min_seconds' in spec or 'max_seconds' in spec:
                if seconds is None:add('blocker','Container duration could not be measured.')
                elif not spec.get('min_seconds',0)<=seconds<=spec.get('max_seconds',math.inf):add('blocker',f'Container duration {seconds:.3f}s is outside the requested range.')
        except (av.error.FFmpegError,OSError,RuntimeError,ValueError,KeyError):add('blocker','Could not inspect this asset as the declared media type.')
    for items in groups.values():
        if len(items)>1:
            for item in items:item['issues'].append({'level':'warning','message':f'Byte-identical to {len(items)-1} other expected asset(s). Check for duplicate exports.'})
    return rows


def render(label,rows,failed):
    esc=lambda s:escape(str(s),quote=True)
    blockers=sum(x['level']=='blocker' for row in rows for x in row['issues']);warnings=sum(x['level']=='warning' for row in rows for x in row['issues'])
    result=[]
    for row in rows:
        actual=row['actual']; summary=[]
        if actual.get('width'):summary.append(f"{actual['width']} × {actual['height']} · {actual['fps'] or '?'} fps · {actual['video_codec']}")
        if actual.get('seconds') is not None:summary.append(f"{actual['seconds']:.3f} s")
        if 'audio_streams' in actual:summary.append(f"{actual['audio_streams']} audio stream(s)")
        if 'bytes' in actual:summary.append(f"{actual['bytes']:,} bytes")
        messages=''.join(f"<li><b class='{issue['level']}'>{issue['level']}</b> {esc(issue['message'])}</li>" for issue in row['issues']) or '<li>All declared checks passed.</li>'
        result.append(f"<article><h2>{esc(row['asset'])}</h2><p>{esc(' · '.join(summary) or 'No metadata available')}</p><ul>{messages}</ul></article>")
    status='BLOCKED' if failed else 'PASS'
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Media Handoff QA</title><style>
*{{box-sizing:border-box}}body{{margin:0;background:#111b27;color:#eef8ff;font:1rem/1.5 system-ui}}main{{max-width:1050px;margin:auto;padding:1.8rem 1rem}}h1{{font-size:clamp(2rem,5vw,3.2rem);margin:.25rem 0}}h2{{font-size:1.16rem;margin:0;overflow-wrap:anywhere}}p{{color:#c4d8e8;margin:.3rem 0}}.tag{{letter-spacing:.14em;text-transform:uppercase;color:#9ce9d7;font-size:.78rem}}.status{{padding:.28rem .7rem;border-radius:.4rem;background:#{'792e42' if failed else '176052'}}}.cards{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:.55rem;margin:1rem 0}}.cards div,article{{background:#1a2b3c;border:1px solid #435f73;border-radius:.66rem;padding:.7rem .85rem}}.cards strong{{display:block;font-size:1.35rem;color:#a6f2e0}}article{{margin:.62rem 0}}ul{{margin:.6rem 0 .2rem;padding-left:1.2rem}}.blocker{{color:#feb6cb}}.warning{{color:#ffe09b}}footer{{color:#bed2e4;padding:1rem 0}}
</style></head><body><main><div class="tag">PyAV extension · Offline delivery gate</div><h1>Media Handoff QA</h1><p>{esc(label)} <b class="status">{status}</b></p><div class="cards"><div><strong>{len(rows)}</strong>Expected assets</div><div><strong>{blockers}</strong>Blockers</div><div><strong>{warnings}</strong>Warnings</div></div>{''.join(result)}<footer>Checks are against the supplied manifest. Stream metadata is not a full playback, VFR, caption or visual-quality check.</footer></main></body></html>'''


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path);parser.add_argument('manifest',type=Path)
    parser.add_argument('--html',type=Path);parser.add_argument('--json',type=Path,dest='json_output');parser.add_argument('--strict',action='store_true')
    a=parser.parse_args(argv)
    try:
        label,expected=manifest(a.manifest)
        root=a.folder.resolve(strict=True); protected={a.manifest.resolve(), *((root/x['path']).resolve() for x in expected)}
        out=[p.resolve() for p in (a.html,a.json_output) if p]
        if len(set(out))!=len(out) or any(p in protected or p.is_relative_to(root) for p in out):raise ValueError('Keep outputs outside the delivery folder, away from the manifest, and at distinct paths.')
        rows=check(root,expected); count=sum(i['level']=='blocker' for r in rows for i in r['issues']); warnings=sum(i['level']=='warning' for r in rows for i in r['issues'])
        failed=bool(count or (a.strict and warnings));report={'label':label,'assets':rows,'blockers':count,'warnings':warnings,'passed':not failed}
        if a.html:a.html.write_text(render(label,rows,failed),encoding='utf8')
        if a.json_output:a.json_output.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
        print(f"{'BLOCKED' if failed else 'PASS'} · {len(rows)} expected assets · {count} blockers · {warnings} warnings")
        return 1 if failed else 0
    except (OSError,ValueError,TypeError,RuntimeError,OverflowError) as err:parser.exit(2,f'Input or report error: {err}\n')


if __name__=='__main__':raise SystemExit(main())
