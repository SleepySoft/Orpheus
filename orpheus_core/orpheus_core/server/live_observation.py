"""Bounded, read-only view of a native live observation artifact.

Only complete records are consumed. No graph memory, polling reconstruction,
interpolation or invented samples; frame indexes belong to each track.
"""
from __future__ import annotations

import json
import math
import re
import struct
import shutil
import hashlib
import threading
from collections import OrderedDict
from bisect import bisect_right
from pathlib import Path

from .observation import validate_observation, observation_targets, MAX_BYTES

RECORD = struct.Struct('<4sIQQQQQdIIII')
LIMIT_HEADER = 65536
MAX_RAW = 8192
MAX_PIXELS = 2000
MAX_GAPS = 2048


def prepare_live(plan, request, directory, run_id, revision, plan_path):
    cfg = validate_live(plan, request, revision=revision)
    req, artifact = paths(directory, run_id)
    req.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(req.parent).free < cfg['max_bytes'] + 16 * 1024 * 1024:
        raise ValueError('Insufficient disk space for recording budget')
    cfg.update(run_id=run_id, live=True,
               environment=getattr(plan, "execution_environment", None),
               project_revision=getattr(plan, "execution_project_revision", revision),
               plan_sha256=hashlib.sha256(plan_path.read_bytes()).hexdigest())
    with req.open('x', encoding='utf-8') as stream:
        json.dump(cfg, stream, ensure_ascii=False, indent=2)
    return req, artifact, cfg


def validate_live(plan, request, *, revision):
    cfg = validate_observation(plan, request, revision=revision)
    catalog = {(r['node'],r['kind'],r['name']):r for r in observation_targets(plan)}
    metadata = []
    for track in cfg['tracks']:
        target = catalog[(track['node'],track['kind'],track['name'])]
        if (target['signal_type'] != 'audio' or target['dtype'] != 'f32'
            or track['kind'] != 'output' or track['mode'] != 'publication' or track['every'] != 1):
            raise ValueError('Live recording requires f32 audio output publication, every=1')
        sig = plan.node_configs[track['node']]['port_signatures'][track['name']]
        if sig.get('logical_type') == 'complex<f32>' or sig.get('logical_layout'):
            raise ValueError('Live recording of logical complex streams is not yet supported; select a real audio projection')
        rate = float(sig['sample_rate'])
        if not math.isfinite(rate) or rate <= 0:
            raise ValueError('Live recording requires a resolved positive sample rate')
        metadata.append(dict(track, channels=target['channels'], frame_capacity=target['frames'], rate=rate))
    cfg['track_metadata'] = metadata
    cfg.setdefault('duration_frames', min(plan.duration_frames or plan.sample_rate * 10, plan.sample_rate * 600))
    return cfg


def paths(directory, run_id):
    if not re.fullmatch(r'[0-9a-f]{32}', run_id):
        raise ValueError('Invalid observation run identity')
    directory = Path(directory).resolve()
    base = (directory / 'outputs' / 'observations').resolve()
    if not base.is_relative_to(directory):
        raise ValueError('Observation path is outside project')
    req, artifact = base / f'{run_id}.live.request.json', base / f'{run_id}.live.bin'
    if not req.resolve().is_relative_to(base) or not artifact.resolve().is_relative_to(base):
        raise ValueError('Observation path is outside recording directory')
    return req, artifact


def read_config(req):
    if not req.is_file() or req.stat().st_size > LIMIT_HEADER:
        raise FileNotFoundError('Recording request does not exist')
    cfg = json.loads(req.read_text(encoding='utf-8'))
    if cfg.get('live') is not True or not 128*1024 <= cfg['max_bytes'] <= MAX_BYTES:
        raise ValueError('Invalid live recording request')
    return cfg


def read_header(stream, cfg):
    line = stream.readline(LIMIT_HEADER + 1)
    if not line.endswith(b'\n') or len(line) > LIMIT_HEADER:
        raise ValueError('Recording header is incomplete')
    header = json.loads(line)
    if header.get('format') != 'orpheus-live-f32-v1' or header.get('schema') != 1:
        raise ValueError('Native host does not support live observation format')
    if header.get('run_id') != cfg['run_id']:
        raise ValueError('Native recording run identity mismatch')
    for key, val in cfg['plan_identity'].items():
        if str(header.get(key)) != str(val):
            raise ValueError(f'Native recording {key} mismatch')
    if header.get('max_bytes') != cfg['max_bytes'] or len(header.get('tracks', [])) != len(cfg['tracks']):
        raise ValueError('Native recording budget/track mismatch')
    for actual, expected in zip(header['tracks'], cfg['track_metadata']):
        if any(actual.get(k) != expected[k] for k in ('node','name','kind','mode','every','channels','frame_capacity','rate')):
            raise ValueError('Native recording track shape/identity mismatch')
        if actual.get('dtype') != 'f32' or type(actual.get('interleaved')) is not bool:
            raise ValueError('Invalid native recording datatype/layout')
    return header


def header_for(path, cfg):
    with path.open('rb') as stream:
        return read_header(stream, cfg)


def _records(stream, header, size):
    """Bound traversal to size measured before scan; incomplete tail is ignored."""
    while stream.tell() + RECORD.size <= size:
        offset = stream.tell()
        raw = stream.read(RECORD.size)
        if len(raw) != RECORD.size: break
        magic, typ, seq, frame, gf, tick, epoch, rate, track, frames, flags, n = RECORD.unpack(raw)
        if magic != b'OLV1' or typ not in (1,2,3):
            raise ValueError('Invalid recording record header')
        if typ == 3:
            if track != 0xffffffff or n > LIMIT_HEADER: raise ValueError('Invalid recording footer')
        else:
            if track >= len(header['tracks']): raise ValueError('Invalid recording track')
            t = header['tracks'][track]
            if typ == 1 and (not 0 < frames <= t['frame_capacity'] or n != frames*t['channels']*4 or rate != t['rate']):
                raise ValueError('Invalid sample shape or rate')
            if typ == 2 and (n or not frames): raise ValueError('Invalid gap')
        if n > size-stream.tell(): break
        payload = stream.read(n)
        if len(payload) != n: break
        yield (typ,seq,frame,gf,tick,epoch,rate,track,frames,flags,payload)
        if typ == 3: break



class _Index:
    """Incremental complete-record inventory. Only sparse seek checkpoints,
    never retained PCM, bounded by the file budget and cache entry count.
    """
    def __init__(self, header, offset):
        self.lock=threading.Lock()
        self.header=header;self.cursor=offset
        self.tracks=[dict(bounds={},latest=None,last_seq=0,prev=None,count=0,checkpoints={})
                     for _ in header['tracks']]
        self.finished=False

    def update(self, stream, size):
        if self.finished: return
        stream.seek(self.cursor)
        # _records saves exactly the complete payload before yielding.
        for typ,seq,frame,gf,tick,epoch,rate,track,frames,flags,payload in _records(stream,self.header,size):
            offset=stream.tell()-RECORD.size-len(payload)
            if typ==3:
                self.finished=True
            else:
                t=self.tracks[track]
                if seq<=t['last_seq']: raise ValueError('Duplicate or reversed publication sequence')
                t['last_seq']=seq+(frames-1 if typ==2 else 0)
                if typ==1:
                    previous=t['prev']
                    if previous and previous[0]==epoch and frame<previous[1]:
                        raise ValueError('Overlapping or reversed sample range in one epoch')
                    t['prev']=(epoch,frame+frames)
                    bounds=t['bounds']
                    if len(bounds)>=MAX_GAPS and epoch not in bounds:
                        raise ValueError('Too many recording epochs for one view')
                    old=bounds.get(epoch,(frame,frame+frames))
                    bounds[epoch]=(min(old[0],frame),max(old[1],frame+frames))
                    t['latest']=epoch
                    checkpoints=t['checkpoints'].setdefault(epoch,[])
                    if not checkpoints or t['count']%256==0:
                        checkpoints.append((frame,offset))
                    t['count']+=1
            self.cursor=stream.tell()


_INDEXES=OrderedDict()
_INDEX_LOCK=threading.Lock()


def _index_for(path, stream, header, offset, size, track, epoch, start, seconds):
    stat=path.stat()
    key=(str(path),stat.st_ino,header['run_id'])
    with _INDEX_LOCK:
        index=_INDEXES.get(key)
        if index is None or size<index.cursor or index.header!=header:
            index=_Index(header,offset);_INDEXES[key]=index
        _INDEXES.move_to_end(key)
        while len(_INDEXES)>4: _INDEXES.popitem(last=False)
    with index.lock:
        # Another query may have observed later file bytes. Use the committed
        # cursor actually indexed (all subsequent reads remain bounded).
        if size>=index.cursor: index.update(stream,size)
        t=index.tracks[track]; bounds=dict(t['bounds'])
        selected=t['latest'] if epoch is None else epoch
        first,last=bounds.get(selected,(0,0))
        wanted=(max(first,last-math.ceil(seconds*header['tracks'][track]['rate']))
                if seconds is not None else first if start is None else max(start,first))
        marks=t['checkpoints'].get(selected,[])
        # Start a checkpoint earlier to preserve boundary/loss information.
        mark=bisect_right(marks,(wanted,2**64))-2
        seek=marks[max(0,mark)][1] if marks and mark>=0 else offset
        return bounds,selected,index.cursor,seek

def _footer(path, cfg):
    # A footer is small and always final. Match end exactly, including payload.
    size = path.stat().st_size
    if size > cfg['max_bytes']: raise ValueError('Native recording exceeded budget')
    with path.open('rb') as stream:
        stream.seek(max(0, size-LIMIT_HEADER-RECORD.size))
        tail = stream.read(LIMIT_HEADER+RECORD.size)
    pos = tail.rfind(b'OLV1\x03\x00\x00\x00')
    if pos < 0 or pos+RECORD.size > len(tail): return None
    fields = RECORD.unpack_from(tail,pos)
    if fields[8] != 0xffffffff or pos+RECORD.size+fields[-1] != len(tail): return None
    try:
        val = json.loads(tail[pos+RECORD.size:])
        return val if isinstance(val,dict) and val.get('record')=='footer' and isinstance(val.get('status'),str) and isinstance(val.get('track_summary'),list) and len(val['track_summary'])==len(cfg['tracks']) else None
    except ValueError: return None


def status(directory, files, *, running=False):
    req, artifact, cfg = files
    result = dict(run_id=cfg['run_id'], request=req.relative_to(Path(directory).resolve()).as_posix(),
                  artifact=artifact.relative_to(Path(directory).resolve()).as_posix(),
                  tracks=cfg['track_metadata'], plan_identity=cfg['plan_identity'],
                  environment=cfg.get('environment'), project_revision=cfg.get('project_revision'),
                  max_bytes=cfg['max_bytes'], status='recording' if running else 'incomplete', bytes=0)
    if artifact.is_file():
        result['bytes']=artifact.stat().st_size
        footer=_footer(artifact,cfg)
        if footer:
            reason=footer['status']
            loss=sum(sum(int(t.get(k,0)) for k in ('dropped_queue','dropped_invalid','dropped_budget')) for t in footer['track_summary'])
            result.update(footer=footer, reason=reason, has_gaps=bool(loss), lost_publications=loss,
                          status='full' if reason in ('duration_limit','byte_budget','row_budget') else
                          'complete' if reason in ('complete','interrupted','stopped') else 'incomplete')
    return result


def window(directory, files, *, track=0, channel=0, start=None, end=None, seconds=None,
           pixels=800, raw=False, running=False, epoch=None):
    req, path, cfg = files
    epoch_filter=epoch
    if not 0 <= track < len(cfg['tracks']) or not 0 <= pixels <= MAX_PIXELS:
        raise ValueError('Invalid track or pixel limit')
    if not path.is_file(): raise FileNotFoundError('Recording has not started')
    size = path.stat().st_size
    if size > cfg['max_bytes']: raise ValueError('Native recording exceeded budget')
    result = status(directory,files,running=running)
    with path.open('rb') as stream:
        header=read_header(stream,cfg); offset=stream.tell(); t=header['tracks'][track]
        rate=t['rate']; channels=t['channels']
        if not 0 <= channel < channels: raise ValueError('Invalid recording channel')
        if seconds is not None and (start is not None or end is not None or not math.isfinite(seconds) or not 0<seconds<=600):
            raise ValueError('seconds requires a positive latest window, without start/end')
        bounds,selected,size,seek=_index_for(path,stream,header,offset,size,track,epoch_filter,start,seconds)
        if selected not in bounds and bounds:
            raise ValueError('Invalid recording epoch')
        first,last=bounds.get(selected,(0,0))
        if seconds is not None:
            if start is not None or end is not None or not math.isfinite(seconds) or not 0 < seconds <= 600:
                raise ValueError('seconds requires a positive latest window, without start/end')
            start=max(first,last-math.ceil(seconds*rate))
        end=last if end is None else min(end,last)
        start=first if start is None else max(start,first)
        if start<0 or end<start: raise ValueError('Invalid sample range')
        raw=raw or pixels==0
        if raw and end-start > MAX_RAW: raise ValueError('Raw window exceeds 8192 samples')
        width=max(1,math.ceil((end-start)/max(1,pixels)))
        result.update(track=track,channel=channel,channels=channels,rate=rate,first_frame=first,
                      available_end=last,start_frame=start,end_frame=end,segments=[],gaps=[],raw=raw,epoch=selected,
                      epochs=[dict(epoch=k,first_frame=v[0],available_end=v[1]) for k,v in bounds.items()])
        seg=None; bucket=None; prev_frame=prev_epoch=prev_seq=None; truncated=False; pending_gaps=[]; total_bins=0
        def gap(**info):
            nonlocal truncated
            if len(result['gaps']) < MAX_GAPS: result['gaps'].append(info)
            else: truncated=True
        def flush_bucket():
            nonlocal bucket,total_bins,truncated
            if bucket is not None:
                b,squares=bucket
                b['rms']=math.sqrt(squares/b['count']) if b['count'] else None
                if total_bins < MAX_PIXELS+MAX_GAPS:
                    seg['bins'].append(b); total_bins+=1
                else: truncated=True
                bucket=None
        def close_segment():
            nonlocal seg
            flush_bucket(); seg=None
        stream.seek(seek)
        for typ,seq,frame,gf,tick,epoch,r,ix,frames,flags,payload in _records(stream,header,size):
            if ix != track: continue
            if typ==2:
                # Unknown location until the next publication; never invent samples.
                if len(pending_gaps)<MAX_GAPS: pending_gaps.append((seq,frames,prev_frame,prev_epoch))
                else: truncated=True
                close_segment(); continue
            if typ!=1: continue
            for gseq,gcount,gfirst,gepoch in pending_gaps:
                if epoch==selected or gepoch==selected:
                    gap(reason='lost_publications',sequence=gseq,publications=gcount,
                        start_frame=gfirst if gepoch==selected else None,
                        end_frame=frame if gfirst is not None and gepoch==epoch==selected and frame>=gfirst else None)
            pending_gaps.clear()
            if epoch!=selected:
                prev_frame,prev_epoch,prev_seq=None,epoch,seq
                close_segment(); continue
            stop=frame+frames
            disconnected=prev_frame is not None and (prev_epoch!=epoch or frame!=prev_frame or seq!=prev_seq+1)
            if disconnected and frame<=end and frame>=start and prev_frame<=end:
                gap(reason='epoch' if prev_epoch!=epoch else 'discontinuity',start_frame=prev_frame,end_frame=frame,epoch=epoch)
                close_segment()
            prev_frame,prev_epoch,prev_seq=stop,epoch,seq
            a=max(start,frame); z=min(end,stop)
            if a>=z: continue
            if seg is None or seg['end_frame']!=a or seg['epoch']!=epoch:
                close_segment()
                if len(result['segments'])>=MAX_GAPS: truncated=True; break
                seg=dict(epoch=epoch,start_frame=a,end_frame=a,flags=flags,**({'values':[]} if raw else {'bins':[]}))
                result['segments'].append(seg)
            values=struct.unpack(f'<{frames*channels}f',payload)
            vals=values[channel::channels] if t['interleaved'] else values[channel*frames:(channel+1)*frames]
            vals=vals[a-frame:z-frame]
            if raw:
                seg['values'].extend(v if math.isfinite(v) else None for v in vals)
            else:
                index=a
                while index<z:
                    bin_start=start+(index-start)//width*width
                    right=min(z,bin_start+width)
                    data=vals[index-a:right-a]
                    if not all(map(math.isfinite,data)):
                        # Treat invalid runs as holes, do not silently interpolate.
                        right=index+1;data=data[:1]
                        if not math.isfinite(data[0]):
                            flush_bucket();gap(reason='nonfinite',start_frame=index,end_frame=right,epoch=epoch)
                            index=right;continue
                    low,high=min(data),max(data)
                    if bucket is None or bucket[0]['end']!=index or bucket[0]['start']<bin_start:
                        flush_bucket();bucket=({'start':index,'end':index,'min':low,'max':high,'count':0},0.)
                    b,squares=bucket;b['end']=right;b['count']+=len(data);b['min']=min(b['min'],low);b['max']=max(b['max'],high)
                    bucket=(b,squares+sum(v*v for v in data));index=right
            seg['end_frame']=z
        close_segment()
        for seq,count,frame,ep in pending_gaps:
            if ep==selected or ep is None: gap(reason='lost_publications',sequence=seq,publications=count,start_frame=frame,end_frame=None)
        result['truncated']=truncated
        result['has_gaps']=bool(result['gaps']) or result.get('has_gaps',False)
    return result
