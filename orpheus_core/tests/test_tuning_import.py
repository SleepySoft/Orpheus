from pathlib import Path
import json
import pytest
from click.testing import CliRunner
from orpheus_core.cli import cli
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from orpheus_core.tuning_import import inspect_model, preflight, startup_plan, TuningImportError
from orpheus_core.tuning_package import parse_package, encode_json, encode_binary

ROOT=Path(__file__).resolve().parents[2]
SAMPLE=ROOT/'examples/04_speaker_management/recipe_crossover_lr4.yaml'
NESTED=ROOT/'examples/11_host_multitask/task_release/project.yaml'


def load(path=SAMPLE):
    registry=Registry([ROOT/'components']); registry.scan()
    project=ProjectLoader(registry).load(path)
    return project, registry


def entry(binding,path,key,value):
    slot=next(s for s in binding.slots if s['instance_path']==path and s['slot']==key)
    return dict(instance_path=path,slot=key,dtype=slot['dtype'],shape=slot['shape'],value=value)


def pkg(binding,*entries):
    return parse_package(dict(version=1,compatibility=binding.compatibility,groups=[dict(id='one',name='One',metadata={},entries=list(entries))]))


def test_model_port_tuning_startup_preserves_adapter_identity():
    project, registry = load(ROOT / 'examples/model_ports/project.yaml')
    binding = inspect_model(project, registry)
    update = entry(binding, ['amp', 'gain'], 'gain_db', -6.0)
    report = preflight(binding, encode_json(pkg(binding, update)))
    updated = startup_plan(binding, report)
    assert updated.node_configs['amp__gain']['params']['gain_db'] == -6.0
    assert updated.model_port_sources == binding.plan.model_port_sources
    assert binding.plan.node_configs['amp__gain']['params']['gain_db'] == 0.0


def test_real_crossover_equal_forms_and_isolated_startup():
    original=SAMPLE.read_bytes(); p,r=load(); b=inspect_model(p,r)
    package=pkg(b,entry(b,['peq'],'processing_enabled',0),entry(b,['lr4'],'processing_enabled',0))
    a=preflight(b,encode_json(package)); same=preflight(b,encode_binary(package))
    assert a==same and not a['applied'] and a['arena_bytes']==8
    assert [(x['offset'],x['byte_length']) for x in a['operations']]==[(0,4),(4,4)]
    plan=startup_plan(b,a)
    assert plan.node_configs['peq']['params']['processing_enabled']==0
    assert b.plan.node_configs['peq']['params']['processing_enabled']==1
    assert SAMPLE.read_bytes()==original
    assert 'processing_enabled' not in p.graph.nodes['peq'].params


def test_refuse_bad_path_structural_range_and_mode_unproven():
    p,r=load(); b=inspect_model(p,r); good=entry(b,['peq'],'processing_enabled',0)
    for bad in ({**good,'instance_path':['main','peq']}, {**good,'value':2},
                {**good,'dtype':'f32','value':0.0},entry(b,['peq'],'num_stages',2)):
        with pytest.raises(TuningImportError): preflight(b,encode_json(pkg(b,bad)))
    for node, active in [('peq', 'coefs'), ('lr4', 'coefs_per_channel')]:
        points = [s for s in b.slots if s['instance_path'] == [node]
                  and s['slot'] in ('coefs', 'coefs_per_channel')]
        assert [s['slot'] for s in points] == [active]
        assert not points[0]['eligible'], points[0]
    p.graph.nodes['peq'].params['num_stages']=2
    newer=inspect_model(p,r)
    assert newer.compatibility!=b.compatibility
    report=preflight(newer,encode_json(pkg(b,good)))
    assert report['match']['matched']==1 and not report['match']['fingerprint_matches']


def test_real_nested_instance_and_cli(tmp_path):
    p,r=load(NESTED); b=inspect_model(p,r)
    good=entry(b,['analysis','times_two'],'gain_linear',3.0)
    package=pkg(b,good); report=preflight(b,encode_binary(package))
    assert report['operations'][0]['node']=='analysis__times_two'
    assert startup_plan(b,report).node_configs['analysis__times_two']['params']['gain_linear']==3.0
    bad={**good,'instance_path':['analysis__times_two']}
    with pytest.raises(TuningImportError):preflight(b,encode_json(pkg(b,bad)))
    source=tmp_path/'tuning.json'; source.write_bytes(encode_json(package)); output=tmp_path/'output.plan.json'
    runner=CliRunner(); result=runner.invoke(cli,['--project-root',str(ROOT),'tuning-preflight',str(NESTED),str(source),'--plan-output',str(output)])
    assert result.exit_code==0, (result.output,result.exception)
    assert json.loads(output.read_text(encoding="utf-8"))['node_configs']['analysis__times_two']['params']['gain_linear']==3.0
    original=output.read_bytes()
    result=runner.invoke(cli,['--project-root',str(ROOT),'tuning-preflight',str(NESTED),str(source),'--plan-output',str(output)])
    assert result.exit_code!=0 and output.read_bytes()==original


def test_cli_file_ops_and_host_binding(tmp_path):
    from orpheus_core.tuning_package import decode_package
    p,r=load(); b=inspect_model(p,r)
    groups=[dict(id='coefficients',name='EQ',metadata={'author':'example'},entries=[entry(b,['peq'],'coefs',[1,0,0,0,0]*16)]),
            dict(id='settings',name='RTC',metadata={},entries=[entry(b,['lr4'],'processing_enabled',0)])]
    package=parse_package(dict(version=1,compatibility=b.compatibility,groups=groups))
    runner=CliRunner(); source=tmp_path/'source.json'; source.write_bytes(encode_json(package))
    binary=tmp_path/'converted.bin'; back=tmp_path/'back.json'; split1=tmp_path/'eq.bin'; split2=tmp_path/'rtc.json'; combined=tmp_path/'combined.bin'
    def run(*args, ok=True):
        result=runner.invoke(cli,[str(a) for a in args]); assert (result.exit_code==0)==ok,(result.output,result.exception)
        return result
    run('tuning-convert',source,binary,'--format','binary')
    run('tuning-convert',binary,back,'--format','json')
    assert decode_package(back.read_bytes()).to_dict()==package.to_dict()
    run('tuning-select',binary,split1,'--group','coefficients','--format','binary')
    run('tuning-select',source,split2,'--group','settings','--format','json')
    run('tuning-compose',split1,split2,'--output',combined,'--format','binary')
    assert combined.read_bytes()==binary.read_bytes()
    saved=combined.read_bytes()
    run('tuning-convert',source,combined,'--format','json',ok=False)
    assert combined.read_bytes()==saved
    run('tuning-compose',split1,split1,'--output',tmp_path/'duplicate.bin','--format','binary',ok=False)
    assert not (tmp_path/'duplicate.bin').exists()
    host=tmp_path/'host.plan.json'
    run('--project-root',ROOT,'tuning-inspect',SAMPLE,'--host-plan-output',host)
    plan=json.loads(host.read_text(encoding='utf-8')); binding=plan.pop('tuning_binding')
    assert plan==b.plan.__dict__
    assert binding['compatibility']==b.compatibility
    coefs=next(s for s in binding['slots'] if s['instance_path']==['peq'] and s['slot']=='coefs')
    assert coefs['category']=='tuning' and coefs['host_candidate'] and coefs['requires_runtime_discovery'] and not coefs['eligible']
    row=next(r for r in plan['id_map'] if r['node']=='peq' and r['key']=='coefs')
    assert row['id']==coefs['data_id'] and row['count']==coefs['count']
    rtc=next(s for s in binding['slots'] if s['instance_path']==['lr4'] and s['slot']=='processing_enabled')
    assert rtc['category']=='runtime' and rtc['eligible']
    before=host.read_bytes();run('--project-root',ROOT,'tuning-inspect',SAMPLE,'--host-plan-output',host,ok=False)
    assert host.read_bytes()==before


def test_packed_dump_conversion_and_rejection(tmp_path):
    import struct
    import zlib
    from orpheus_core.tuning_dump import decode_runtime_dump
    from orpheus_core.tuning_package import decode_package
    p,r=load(); b=inspect_model(p,r); plan=b.host_plan()
    coefs=next(s for s in b.slots if s['instance_path']==['peq'] and s['slot']=='coefs')
    rtc=next(s for s in b.slots if s['instance_path']==['lr4'] and s['slot']=='processing_enabled')
    vals=[1,0,0,0,0]*16; arena=struct.pack('<80fi',*vals,0)
    def string(x):
        raw=x.encode();return struct.pack('<I',len(raw))+raw
    prefix=b''.join(bytes.fromhex(b.compatibility[k]) for k in ('graph_sha256','plan_sha256','id_map_sha256'))
    prefix+=string('runtime-dump')+string('Runtime numeric snapshot')+string('{"category":"all"}')+struct.pack('<II',2,len(arena))
    def make(offset=320,id_=rtc['data_id'],prefix=prefix):
        payload=prefix+struct.pack('<IBBHIII',coefs['data_id'],1,1,0,80,0,320)+struct.pack('<IBBHIII',id_,2,0,0,1,offset,4)+arena
        return struct.pack('<8sHHII',b'ORPHDUMP',1,0,len(payload),zlib.crc32(payload))+payload
    data=make(); package=decode_runtime_dump(data,plan)
    assert package.groups[0].entries[0].value==tuple(vals)
    assert package.groups[0].entries[1].value==0
    with pytest.raises(TuningImportError): decode_runtime_dump(make(offset=319),plan)
    with pytest.raises(TuningImportError): decode_runtime_dump(make(id_=coefs['data_id']),plan)
    with pytest.raises(TuningImportError): decode_runtime_dump(data[:-1],plan)
    with pytest.raises(TuningImportError): decode_runtime_dump(make(prefix=b'\x01'+prefix[1:]),plan)
    hp=tmp_path/'host.json';hp.write_text(json.dumps(plan),encoding='utf-8');dump=tmp_path/'capture.dump';dump.write_bytes(data);out=tmp_path/'converted.bin'
    result=CliRunner().invoke(cli,['tuning-dump-convert',str(hp),str(dump),str(out),'--format','binary'])
    assert result.exit_code==0,(result.output,result.exception)
    assert decode_package(out.read_bytes()).to_dict()==package.to_dict()


def test_replay_configuration_gate_preserves_existing_v1_package():
    stereo=ROOT/'examples/16_stereo_clarity/recipe_offline.yaml'
    p,r=load(stereo); b=inspect_model(p,r)
    fc=next(s for s in b.slots if s['node']=='core__air' and s['slot']=='fc')
    assert not fc['host_candidate'] and 'prepare-time' in fc['reason']
    package=stereo.parent/'validation/presets/dry_reference.ophtune'
    assert preflight(b,package.read_bytes())['operations']
    p,r=load(NESTED); b=inspect_model(p,r)
    rows={s['slot']:s for s in b.slots if s['instance_path']==['analysis','times_two']}
    assert rows['gain_linear']['host_candidate'] and rows['gain_linear']['replay_when']=={'gain_mode':1}
    assert not rows['gain_db']['host_candidate'] and rows['gain_db']['replay_when']=={'gain_mode':0}
    with pytest.raises(TuningImportError,match='inactive scalar'):
        preflight(b,encode_json(pkg(b,entry(b,['analysis','times_two'],'gain_db',1.0))))

def test_portable_intersection_rebinds_actual_compiler_ids_after_graph_edit(tmp_path):
    import yaml
    from orpheus_core.tuning_import import bind_package
    from orpheus_core.tuning_package import decode_package
    p,r=load(); old=inspect_model(p,r)
    good=entry(old,['lr4'],'processing_enabled',0)
    removed=entry(old,['peq'],'processing_enabled',0)
    changed_shape=entry(old,['lr4'],'coefs_per_channel',[1,0,0,0,0]*256)
    # Use actual original count but an incompatible portable shape. It must
    # not be mislabeled as file-only when the same slot still exists.
    changed_shape.update(shape=[1],value=[1.0])
    package=pkg(old,good,removed,changed_shape)
    original=encode_binary(package)
    graph=yaml.safe_load(SAMPLE.read_text(encoding='utf8'))
    graph['graph']['nodes'][1]['id']='peq_replacement'
    graph['graph']['nodes'].insert(1,dict(id='added_gain',component='orpheus.builtin.gain',
                                         params=dict(channels=2,gain_mode=1,gain_linear=1)))
    edges=graph['graph']['connections']
    edges[0]['to']='added_gain:in'
    edges.insert(1,{'from':'added_gain:out','to':'peq_replacement:in'})
    edges[2]['from']='peq_replacement:out'
    changed=tmp_path/'modified.yaml';changed.write_text(yaml.safe_dump(graph,allow_unicode=True),encoding='utf8')
    new=inspect_model(ProjectLoader(r).load(changed),r)
    old_id=next(s['data_id'] for s in old.slots if s['node']=='lr4' and s['slot']=='processing_enabled')
    report=preflight(new,original,allow_runtime_discovery=True)
    assert not report['match']['fingerprint_matches']
    assert report['match']['matched']==report['match']['file_only']==report['match']['incompatible']==1
    assert report['match']['model_only']>0 and not report['applied']
    assert report['operations'][0]['node']=='lr4' and report['operations'][0]['data_id']!=old_id
    bound=bind_package(package,report)
    assert dict(bound.compatibility)==new.compatibility
    assert len(bound.groups[0].entries)==1 and bound.groups[0].entries[0].value==0
    assert encode_binary(package)==original and len(decode_package(original).groups[0].entries)==3
    preview=preflight(new,encode_binary(pkg(old,removed)),allow_empty=True,allow_runtime_discovery=True)
    assert preview['status']=='no_match' and not preview['startup_plan_supported'] and preview['match']['file_only']==1
    with pytest.raises(TuningImportError,match='no compatible entries'):
        preflight(new,encode_binary(pkg(old,removed)),allow_runtime_discovery=True)
    assert startup_plan(new,report).node_configs['lr4']['params']['processing_enabled']==0
