"""Mixed inferred/explicit calls use the same per-outlet sequence at runtime.

The native test is opt-in and builds a public-only tree under pytest tmp_path;
no existing workspace, host or normal build is used.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import struct
import wave

import pytest

from orpheus_core.compiler import GraphCompiler
from orpheus_core.project import ProjectLoader, DriveConnection
from orpheus_core.registry import Registry
from orpheus_core.subgraph import flatten_project

ROOT = Path(__file__).resolve().parents[2]
EHC = ROOT / 'examples/19_ehc_learning/project.yaml'


def _registry(root=ROOT):
    registry = Registry([root/'components']); registry.scan()
    return registry


def _compile(project, registry, backend='dynamic'):
    return GraphCompiler(project.registry or registry).compile(flatten_project(project), backend=backend)


def _mix_ehc(project):
    model = next(sub for sub in project.subcomponents if any(
        str(c.from_ref)=='entry:out' and str(c.to_ref)=='weights:read' for c in sub.graph.connections))
    read = next(c for c in model.graph.connections if str(c.from_ref)=='entry:out' and str(c.to_ref)=='weights:read')
    reference = next(c for c in model.graph.connections if str(c.from_ref)=='entry:out' and str(c.to_ref)=='reference:run')
    model.graph.connections.remove(read)
    model.graph.drive_connections.append(DriveConnection(read.from_ref,read.to_ref,call_order=0))
    reference.call_order=1
    return project


def _actual_calls(plan, source):
    return [(e.get('source_interface'),e['node'],e.get('target_interface')) for e in plan.call_graph[source]]


@pytest.mark.parametrize('backend',['dynamic','generated'])
def test_ehc_ranked_mixed_is_same_actual_call_graph(backend):
    reg=_registry(); loader=ProjectLoader(reg)
    original=loader.load(EHC)
    before=_compile(original,reg,backend)
    mixed=_mix_ehc(loader.load(EHC))
    after=_compile(mixed,reg,backend)
    assert before.call_graph == after.call_graph
    assert before.execution_order == after.execution_order
    assert before.bridge_identity == after.bridge_identity
    assert _actual_calls(after,'anc__entry') == [
        ('out','anc__weights','read'),('out','anc__reference','run')]
    # Separate outlet publication order remains the component contract.
    assert _actual_calls(before,'anc__reference')==_actual_calls(after,'anc__reference')
    assert {e.get('source_interface') for e in after.call_graph['anc__reference']} == {'out','tick'}


def latch_document(*, mixed, reversed_calls=False):
    """Actual same-output fanout plus latest data; read before commit required."""
    nodes=[
        dict(id='clock',component='orpheus.builtin.task_source',params={'period_frames':32,'duration_s':0.004}),
        dict(id='source',component='orpheus.builtin.state_array_source',params={'channels':1,'elements':32,'initial_values':','.join(['0.25']*32)}),
        dict(id='latch',component='orpheus.builtin.audio_block_latch',params={'channels':1,'frames':32}),
        dict(id='rms',component='orpheus.builtin.probe_rms',params={'channels':1}),
        dict(id='wav',component='orpheus.builtin.wav_out',params={'channels':1,'file_path':'outputs/latch.wav'}),
    ]
    edges=[dict(**{'from':'clock:out','to':'source:tick'}),
           dict(**{'from':'source:out','to':'latch:in'}),
           dict(**{'from':'clock:out','to':'latch:read'}),
           dict(**{'from':'clock:out','to':'latch:commit'}),
           dict(**{'from':'latch:out','to':'rms:in'}),
           dict(**{'from':'rms:out','to':'wav:in'})]
    doc=dict(version="1.0.0",sample_rate=48000,block_size=32,target='win',flow_mode='task_sequence',graph=dict(nodes=nodes,connections=edges))
    if mixed:
        edges[0]['call_order']=0
        read=edges.pop(2)
        read['call_order']=2 if reversed_calls else 1
        edges[2]['call_order']=1 if reversed_calls else 2
        doc['drive_connections']=[read]
    return doc


def test_mixed_same_outlet_and_distinct_entries_preserve_rank(tmp_path):
    reg=_registry(); loader=ProjectLoader(reg)
    base=loader.load_document(latch_document(mixed=False),tmp_path/'baseline.yaml')
    ranked=loader.load_document(latch_document(mixed=True),tmp_path/'ranked.yaml')
    old=_compile(base,reg); new=_compile(ranked,reg)
    assert _actual_calls(old,'clock')==_actual_calls(new,'clock')==[
        ('out','source','tick'),('out','latch','read'),('out','latch','commit')]
    assert old.call_graph==new.call_graph
    assert old.bridge_identity==new.bridge_identity
    reversed_plan=_compile(loader.load_document(latch_document(mixed=True,reversed_calls=True),tmp_path/'reverse.yaml'),reg)
    assert reversed_plan.bridge_identity['graph_hash']!=new.bridge_identity['graph_hash']
    assert reversed_plan.bridge_identity['id_map_hash']==new.bridge_identity['id_map_hash']
    assert _actual_calls(reversed_plan,'clock')==[
        ('out','source','tick'),('out','latch','commit'),('out','latch','read')]


@pytest.mark.skipif(os.environ.get('ORPHEUS_CALL_ORDER_NATIVE_TEST')!='1',reason='opt-in isolated native builds')
def test_real_native_mixed_call_order(tmp_path):
    from editor_client import EditorClient
    from orpheus_core.server.app import create_app
    root=tmp_path/'public';root.mkdir();shutil.copy2(ROOT/'CMakeLists.txt',root)
    for folder in ('cmake','orpheus_abi','orpheus_runtime','components','third_party','tests'):
        shutil.copytree(ROOT/folder,root/folder,ignore=shutil.ignore_patterns('build','__pycache__'))
    shutil.copytree(ROOT/'orpheus_core/orpheus_core',root/'orpheus_core/orpheus_core',ignore=shutil.ignore_patterns('__pycache__'))
    with EditorClient(create_app(root)) as client:
        name='order_test';base=f'/api/projects/{name}'
        assert client.post('/api/projects',json={'name':name}).status_code==201
        expected=None
        for variant in ('baseline','ranked','swapped'):
            doc=latch_document(mixed=variant!='baseline',reversed_calls=variant=='swapped')
            put=client.put(base,json=doc);assert put.is_success,put.text
            for route in ('/run','/run_generated'):
                response=client.post(base+route)
                assert response.is_success,response.text
                result=response.json()
                if variant=='swapped':
                    assert result['returncode']!=0 and result['status']=='error',result
                    # Native component actively rejects commit before read.
                    continue
                assert result['returncode']==0 and result['status']=='ok',result
                with wave.open(str(root/'workspace'/name/'outputs/latch.wav'),'rb') as pcm:
                    samples=struct.unpack(f'<{pcm.getnframes()}h',pcm.readframes(pcm.getnframes()))
                assert len(samples)>=64 and samples[:32]==(0,)*32
                assert max(abs(s-8192) for s in samples[32:])<=1
                if expected is None: expected=samples[:192]
                # Generated default host may extend the run to 1000 blocks.
                assert samples[:192]==expected
