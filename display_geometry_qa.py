# SPDX-License-Identifier: BSD-3-Clause
"""Read decoded display geometry without changing a local video."""
import argparse
from fractions import Fraction
from html import escape
import json
import re
from pathlib import Path
import struct

import av
from av.sidedata.sidedata import Type

FORMATS={'.mov':'mov','.mp4':'mov','.m4v':'mov','.mkv':'matroska','.webm':'matroska'}
QUARTERS={(65536,0,0,65536),(0,65536,-65536,0),(-65536,0,0,-65536),(0,-65536,65536,0)}


def ratio(raw):
    try:v=Fraction(raw.replace(':','/'))
    except (ValueError,ZeroDivisionError) as error:raise argparse.ArgumentTypeError('Use an aspect such as 9:16') from error
    if not 0<v<=20:raise argparse.ArgumentTypeError('Expected aspect ratio must be greater than zero and at most 20:1')
    return v


def geometry(width,height,sar,rotation):
    if width<1 or height<1 or sar<=0 or rotation%90:raise ValueError('Invalid rectangular display geometry')
    dar=Fraction(width,height)*sar
    if rotation%180==90:dar=1/dar
    orient='landscape' if dar>1 else 'portrait' if dar<1 else 'square'
    return dar,orient


def matrix_state(frame):
    side=frame.side_data.get(Type.DISPLAYMATRIX)
    if side is None:return 0,'absent'
    pixels=bytes(side)
    if len(pixels)!=36:return None,'unsupported matrix size'
    a,b,u,c,d,v,x,y,w=struct.unpack('=9i',pixels)
    if (a,b,c,d) not in QUARTERS or u!=0 or v!=0 or w!=1<<30:
        return None,'unsupported transform (rotation, mirror, scale or perspective)'
    return frame.rotation%360,'quarter-turn matrix'


def dimensions(raw):
    if not re.fullmatch(r'[1-9][0-9]{0,4}[xX][1-9][0-9]{0,4}',raw):
        raise argparse.ArgumentTypeError('Use a decoded size such as 1080x1920')
    return tuple(map(int,raw.lower().split('x')))


def scan(path,slot,limit,expected,orientation,tolerance,metadata_allowed,expected_size=None):
    fmt=FORMATS.get(path.suffix.lower())
    if not fmt or not path.is_file():raise ValueError('Choose a local MP4, MOV, M4V, MKV or WebM file')
    if not 1<=slot<=32 or not 1<=limit<=120 or not 0<=tolerance<=20:raise ValueError('Invalid slot, frame sample count or tolerance')
    if path.stat().st_size>2*1024**3:raise ValueError('File exceeds the 2 GiB scan limit')
    with path.open('rb') as src,av.open(src,format=fmt,options={'protocol_whitelist':'file'}) as container:
        videos=[s for s in container.streams.video if not s.disposition & av.stream.Disposition.attached_pic]
        if slot>len(videos):raise ValueError(f'Video slot {slot} not found ({len(videos)} normal video streams)')
        stream=videos[slot-1];context=stream.codec_context
        nominal=[context.width,context.height]; legacy=stream.metadata.get('rotate')
        groups={};total=0
        for frame in container.decode(stream):
            total+=1
            reported=stream.sample_aspect_ratio
            sar=reported if reported is not None and reported>0 else Fraction(1)
            angle,transform=matrix_state(frame)
            if transform=='absent' and legacy not in (None,'0','0.0'):
                angle,transform=None,'unverified rotate tag without decoded matrix'
            key=(frame.width,frame.height,sar,angle,transform,bool(reported and reported>0))
            if key not in groups:groups[key]=[total,0]
            groups[key][1]+=1
            if total>=limit:break
        coded=[context.coded_width or None,context.coded_height or None]
    if not total:raise ValueError('No video frames decoded')
    findings=[];rows=[]
    if len(groups)>1:findings.append('Display geometry changed within the sampled frames.')
    for (w,h,sar,rot,transform,signaled),(first,count) in groups.items():
        dar=orient=None
        if expected_size and (w,h)!=expected_size:
            findings.append(f'Frame {first}: decoded size {w}×{h} does not match expected {expected_size[0]}×{expected_size[1]}.')
        if rot is None:findings.append(f'Frame {first}: {transform}; display aspect and orientation are unverified.')
        else:
            dar,orient=geometry(w,h,sar,rot)
            if orientation and orient!=orientation:findings.append(f'Frame {first}: expected {orientation}, observed {orient}.')
            if expected and abs(dar-expected)/expected*100>tolerance:
                findings.append(f'Frame {first}: display aspect {dar.numerator}:{dar.denominator} outside expected {expected.numerator}:{expected.denominator} tolerance.')
            if not metadata_allowed and rot:findings.append(f'Frame {first}: display relies on rotation metadata ({rot}° counter-clockwise); baked upright pixels required.')
        rows.append(dict(first_frame=first,frames=count,decoded=[w,h],sar=f'{sar.numerator}:{sar.denominator}',sar_signaled=signaled,rotation=rot,transform=transform,
                         aspect=f'{dar.numerator}:{dar.denominator}' if dar else None,aspect_value=float(dar) if dar else None,orientation=orient))
    return dict(slot=slot,stream_header=nominal,codec_coded=coded,frames_sampled=total,requested_sample=limit,groups=rows,findings=findings,
                expected=dict(orientation=orientation,decoded_size=expected_size,aspect=(f'{expected.numerator}:{expected.denominator}' if expected else None),tolerance_pct=float(tolerance),allow_rotation_metadata=metadata_allowed))


def html_report(data):
    h=lambda value:escape(str(value))
    status='NEEDS REVIEW' if data['findings'] else 'PASS FOR SAMPLED FRAMES'
    cards=''
    for row in data['groups']:
        a=row['aspect_value']
        if a is None:
            box='<div role="img" aria-label="Geometry unverified" class="preview">Unverified</div>'
        else:
            wide,high=(260,round(260/a)) if a>=1 else (round(210*a),210)
            box=f'<div role="img" aria-label="Calculated display shape" class="preview" style="width:{max(wide,20)}px;height:{max(high,22)}px"></div>'
        sar=row['sar']+(' signaled' if row['sar_signaled'] else ' assumed')
        rotation=str(row['rotation'])+'° CCW' if row['rotation'] is not None else 'unverified'
        cards+=f'<article>{box}<div><h2>{h(row["orientation"] or "Unknown orientation")} · {h(row["aspect"] or "unknown aspect")}</h2><p>Decoded {row["decoded"][0]} × {row["decoded"][1]} · sample aspect {h(sar)} · rotation {h(rotation)}</p><p>{h(row["transform"])} · {row["frames"]} sampled frames, first seen at frame {row["first_frame"]}</p></div></article>'
    reasons=''.join('<li>'+h(x)+'</li>' for x in data['findings'])
    coded=data['codec_coded'];nom=data['stream_header'];expect=data['expected']
    coded_label=f'{coded[0]} × {coded[1]}' if all(coded) else 'not reported by decoder'
    expected_size=' × '.join(map(str,expect['decoded_size'])) if expect['decoded_size'] else 'any decoded size'
    return f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Display Geometry QA</title><style>*{{box-sizing:border-box}}body{{margin:0;background:#102035;color:#eff7ff;font:16px/1.42 system-ui}}main{{max-width:1030px;margin:auto;padding:26px 20px}}h1{{font-size:clamp(30px,6vw,50px);margin:.2rem 0 .5rem}}small,b{{color:#a8ead4}}p{{color:#d0deed}}article,section{{background:#1b344f;border:1px solid #40607f;border-radius:12px;padding:14px;margin:12px 0}}article{{display:flex;gap:18px;align-items:center;flex-wrap:wrap}}.preview{{display:grid;place-items:center;max-width:100%;min-width:20px;border:2px solid #84e7cd;border-radius:8px;background:repeating-linear-gradient(45deg,#224965,#224965 10px,#15334f 10px,#15334f 20px)}}h2{{font-size:23px}}li{{margin:.4rem 0}}</style><main><small>PYAV / HANDOFF REVIEW</small><h1>Display Geometry QA</h1><section><b>{status}</b><p>Video slot {data['slot']} · {data['frames_sampled']} sampled frames · header {nom[0]} × {nom[1]} · codec coded size {h(coded_label)}</p><p>Expected {h(expect['orientation'] or 'any orientation')} · {h(expect['aspect'] or 'any aspect')} · {h(expected_size)} · ±{expect['tolerance_pct']:g}% aspect tolerance · {('rotation metadata allowed' if expect['allow_rotation_metadata'] else 'baked upright required')}</p>{f'<ul>{reasons}</ul>' if reasons else ''}</section>{cards}<p>The outlined shape is computed geometry, not a screenshot of the video. Only the sampled frames were inspected.</p></main></html>'''


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('input',type=Path);p.add_argument('--slot',type=int,default=1);p.add_argument('--frames',type=int,default=12)
    p.add_argument('--orientation',choices=('portrait','landscape','square'));p.add_argument('--aspect',type=ratio);p.add_argument('--tolerance-pct',type=Fraction,default=Fraction(1))
    p.add_argument('--require-baked',action='store_true');p.add_argument('--expect-decoded',type=dimensions);p.add_argument('--json',required=True,type=Path);p.add_argument('--html',required=True,type=Path);a=p.parse_args()
    try:
        if a.json.resolve()==a.html.resolve() or a.json.exists() or a.html.exists():raise ValueError('Choose two distinct, new output paths')
        data=scan(a.input,a.slot,a.frames,a.aspect,a.orientation,a.tolerance_pct,not a.require_baked,a.expect_decoded)
        with a.json.open('x',encoding='utf-8') as f:json.dump(data,f,indent=2)
        with a.html.open('x',encoding='utf-8') as f:f.write(html_report(data))
    except (OSError,ValueError,av.error.FFmpegError) as error:p.error(str(error))
    print(f"{len(data['findings'])} findings from {data['frames_sampled']} sampled frames")
    return int(bool(data['findings']))

if __name__=='__main__':raise SystemExit(main())
