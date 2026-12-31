import json
import struct
import math
import pytest
from orpheus_core.server import live_observation as live


def setup(tmp_path):
    run_id='a'*32
    req,path=live.paths(tmp_path,run_id);req.parent.mkdir(parents=True)
    track=dict(node='tone',name='out',kind='output',mode='publication',every=1,rate=12000,channels=2,frame_capacity=4)
    cfg=dict(run_id=run_id,live=True,tracks=[track],track_metadata=[track],max_bytes=131072,
             environment='matched_850',project_revision='revision-1',
             plan_identity=dict(graph_hash='1',plan_hash='2',id_map_hash='3'))
    req.write_text(json.dumps(cfg))
    header=dict(record='header',schema=1,format='orpheus-live-f32-v1',run_id=run_id,
                tracks=[dict(track,dtype='f32',interleaved=True)],max_bytes=cfg['max_bytes'],**cfg['plan_identity'])
    path.write_bytes(json.dumps(header).encode()+b'\n')
    return req,path,cfg


def data(seq,frame,epoch,values):
    payload=struct.pack(f'<{len(values)}f',*values)
    return live.RECORD.pack(b'OLV1',1,seq,frame,frame,seq,epoch,12000,0,len(values)//2,0,len(payload))+payload


def append(path,payload):
    with path.open('ab') as stream: stream.write(payload)


def test_complete_only_raw_gap_and_epoch(tmp_path):
    files=setup(tmp_path);p=files[1]
    append(p,data(1,0,1,[1,2,3,4,5,6,7,8]))
    # One unknown missing publication, then a new retained value after a hole.
    append(p,live.RECORD.pack(b'OLV1',2,2,*([2**64-1]*4),12000,0,1,0,0))
    append(p,data(3,8,1,[9,10,11,12,13,14,15,16]))
    append(p,data(4,0,2,[20,21,22,23,24,25,26,27]))
    append(p,data(5,4,2,[28,29,30,31])[:-3])
    w=live.window(tmp_path,files,channel=1,raw=True,epoch=1,running=True)
    assert w['rate']==12000 and w['first_frame']==0 and w['available_end']==12
    assert w['environment']=='matched_850' and w['project_revision']=='revision-1'
    assert [s['values'] for s in w['segments']]==[[2,4,6,8],[10,12,14,16]]
    assert any(g['publications']==1 and g['start_frame']==4 and g['end_frame']==8 for g in w['gaps'] if 'publications' in g)
    latest=live.window(tmp_path,files,raw=True)
    assert latest['epoch']==2 and latest['available_end']==4
    assert latest['segments'][0]['values']==[20,22,24,26]
    assert len(latest['epochs'])==2


def test_minmax_peak_and_nan(tmp_path):
    files=setup(tmp_path);p=files[1]
    append(p,data(1,0,3,[0,0,9,0,float('nan'),0,-5,0]))
    w=live.window(tmp_path,files,pixels=1)
    bins=w['segments'][0]['bins']
    assert len(bins)==2 and bins[0]['min']==0 and bins[0]['max']==9 and bins[0]['count']==2
    assert bins[0]['rms']==pytest.approx(math.sqrt(81/2)) and bins[1]['min']==-5
    assert w['gaps'][0]['reason']=='nonfinite'
    assert live.window(tmp_path,files,raw=True)['segments'][0]['values']==[0.,9.,None,-5.]
    footer=json.dumps(dict(record='footer',status='duration_limit',track_summary=[{'dropped_queue':1}])).encode()
    append(p,live.RECORD.pack(b'OLV1',3,0,0,0,0,0,0,0xffffffff,0,0,len(footer))+footer)
    assert live.status(tmp_path,files,running=True)['status']=='full'
    assert live.status(tmp_path,files,running=True)['has_gaps']


def test_invalid_limits_and_identity(tmp_path):
    files=setup(tmp_path)
    with pytest.raises(ValueError): live.paths(tmp_path,'../bad')
    with pytest.raises(ValueError): live.window(tmp_path,files,pixels=2001)
    with pytest.raises(ValueError): live.window(tmp_path,files,channel=2)
    files[2]['run_id']='b'*32
    with pytest.raises(ValueError,match='identity mismatch'): live.header_for(files[1],files[2])
