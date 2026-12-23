"""Review cancellation risk in an equal-weight mono mix of decoded stereo audio."""
import argparse,json,math
from collections import Counter
from pathlib import Path
import av
import numpy as np


def rms(a):return float(np.sqrt(np.mean(a.astype(np.float64)**2)))


def window_state(data,active_db,loss_db):
    l,r=data;left,right=rms(l),rms(r);mono=rms((l.astype(np.float64)+r)/2)
    active=10**(active_db/20);reference=(left+right)/2
    loss=None if not mono or not reference else min(0.0,20*math.log10(mono/reference))
    if max(left,right)<active:state='quiet_stereo'
    elif min(left,right)<active:state='one_channel_active'
    elif loss is None or loss<=loss_db:state='mono_cancellation'
    else:state='mono_retained'
    return {'left_rms':round(left,8),'right_rms':round(right,8),'mono_rms':round(mono,8),'relative_mono_db':None if loss is None else round(loss,2),'state':state}


def review(path,window_ms=100,active_db=-50,loss_db=-12,stream_index=0):
    if type(window_ms) is not int or not 20<=window_ms<=2000 or type(stream_index) is not int or stream_index<0 or not -100<=active_db<=-6 or not -100<=loss_db<=-1:raise ValueError('Invalid stream index, window or dB threshold.')
    windows=[];rate=None;tail=None;offset=0;resampler=None
    with av.open(str(path)) as source:
        if stream_index>=len(source.streams.audio):raise ValueError('Requested audio stream is absent.')
        stream=source.streams.audio[stream_index]
        for frame in source.decode(stream):
            if frame.layout.name!='stereo':raise ValueError('Only explicitly labeled left/right stereo is supported.')
            if rate is None:
                rate=frame.sample_rate;size=max(1,round(rate*window_ms/1000));resampler=av.AudioResampler(format='fltp',layout='stereo',rate=rate)
            elif frame.sample_rate!=rate:raise ValueError('A changing sample rate is not supported.')
            # Use decoded sample order; this is not a PTS continuity or sync test.
            frame.pts=None
            for planar in resampler.resample(frame):
                decoded=planar.to_ndarray()
                if not np.isfinite(decoded).all():raise ValueError('Decoded samples include invalid values.')
                a=decoded if tail is None else np.concatenate((tail,decoded),axis=1)
                stop=a.shape[1]//size*size
                for i in range(0,stop,size):
                    windows.append({'start_sample':offset,'samples':size,**window_state(a[:,i:i+size],active_db,loss_db)});offset+=size
                tail=a[:,stop:].copy()
    if tail is not None and tail.shape[1]:
        windows.append({'start_sample':offset,'samples':tail.shape[1],**window_state(tail,active_db,loss_db)})
    counts=dict(sorted(Counter(x['state'] for x in windows).items()))
    return {'stream_index':stream_index,'rate':rate,'window_ms':window_ms,'active_dbfs':active_db,'loss_threshold_db':loss_db,'counts':counts,'windows':windows,'result':'findings' if counts.get('mono_cancellation') else 'no_cancellation_observed' if counts.get('mono_retained') else 'no_two_channel_evidence'}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('audio',type=Path);p.add_argument('--stream-index',type=int,default=0);p.add_argument('--window-ms',type=int,default=100);p.add_argument('--active-dbfs',type=float,default=-50);p.add_argument('--loss-threshold-db',type=float,default=-12);p.add_argument('--strict',action='store_true');a=p.parse_args(argv)
    try:
        if not a.audio.is_file():raise ValueError('Supply a local audio or video file.')
        result=review(a.audio,a.window_ms,a.active_dbfs,a.loss_threshold_db,a.stream_index)
    except (ValueError,OSError,av.error.FFmpegError) as e:p.error(str(e))
    print(json.dumps(result,indent=2));return {'findings':2,'no_two_channel_evidence':3}.get(result['result'],0) if a.strict else 0


if __name__=='__main__':raise SystemExit(main())
