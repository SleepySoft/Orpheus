from pathlib import Path
import copy
import pytest
from orpheus_core.compiler import GraphCompiler, CompileError
from orpheus_core.project import Node, Project, Graph, PortRef, Connection, ProjectLoader, project_to_dict, Subcomponent, SubPort
from orpheus_core.registry import Registry
from orpheus_core.subgraph import flatten_project_with_sources, flatten_project
from orpheus_core.interfaces import preview_interfaces
from orpheus_core.server.static_timing import preview_static_timing

ROOT = Path(__file__).resolve().parents[2]

@pytest.fixture(scope="module")
def registry():
    r=Registry([ROOT/"components"]);r.scan();return r

def edge(a,b): return Connection(PortRef.parse(a), PortRef.parse(b))

def make():
    nodes=[Node("tone_normal","orpheus.builtin.signal_gen",params={"frequency":100},compile_condition="!TEST"),
           Node("tone_test","orpheus.builtin.signal_gen",params={"frequency":300},compile_condition="TEST"),
           Node("gain","orpheus.builtin.gain"),Node("sink","orpheus.builtin.wav_out",params={"file_path":"out.wav"})]
    return Project(graph=Graph(nodes={n.id:n for n in nodes}, connections=[edge("tone_normal:out","gain:in"),edge("tone_test:out","gain:in"),edge("gain:out","sink:in")]),
                   extra={"compile_macros":{"TEST":{}}, "compile_configs":{"normal":{"defines":[]},"lab":{"defines":["TEST"]}}, "active_compile_config":"normal"})

def test_selection_roundtrip_compile_and_preview(registry,tmp_path):
    p=make();original=copy.deepcopy(project_to_dict(p));plans=[]
    for config,active,disabled in [('normal','tone_normal','tone_test'),('lab','tone_test','tone_normal')]:
        p.extra["active_compile_config"]=config
        baseline=copy.deepcopy(project_to_dict(p))
        path=tmp_path/"project.yaml"
        ProjectLoader(registry).save(p,path)
        loaded=ProjectLoader(registry).load(path)
        assert loaded.graph.nodes[active].compile_condition==p.graph.nodes[active].compile_condition
        flat,paths=flatten_project_with_sources(loaded)
        assert active in paths and disabled not in paths
        for backend in ['dynamic','generated']:
            plan=GraphCompiler(registry).compile(flatten_project(loaded),target='win',backend=backend)
            assert set(plan.node_configs)=={active,'gain','sink'}
            assert plan.compile_selection['name']==config
            assert plan.compile_selection['excluded_instance_paths']==[[disabled]]
            assert all(row['node'] != disabled for row in plan.id_map)
            assert len(plan.connections)==2
            if backend=='dynamic':plans.append(plan)
        assert project_to_dict(p)==baseline
        assert set(preview_interfaces(loaded,registry)['nodes'])=={active,'gain','sink'}
        timing=preview_static_timing(loaded,registry)
        assert timing['compile_selection']['name']==config
        assert set(n['id'] for n in timing['nodes'])=={active,'gain','sink'}
    assert plans[0].bridge_identity!=plans[1].bridge_identity
    assert len(p.graph.nodes)==4 and len(p.graph.connections)==3
    assert original['graph']==project_to_dict(p)['graph']

def test_conflicts_and_disabled_isolation(registry):
    p=make()
    p.graph.nodes['tone_normal'].compile_condition=''
    p.extra['active_compile_config']='lab'
    with pytest.raises(CompileError,match='multiple sources'):
        GraphCompiler(registry).compile(flatten_project(p),target='win')
    p=make()
    p.graph.nodes['tone_test'].compile_condition='UNKNOWN'
    with pytest.raises(CompileError,match='unknown or invalid'):
        flatten_project(p)
    p=make()
    p.graph.nodes['gain'].compile_condition='TEST'
    flat=flatten_project(p)
    assert 'sink' in flat.graph.nodes and not flat.graph.connections
    assert len(p.graph.connections)==3

def test_composite_filter_and_no_rewire(registry):
    p=make()
    p.subcomponents=[Subcomponent(id='inner',ports=[SubPort('in','input','body:in'),SubPort('out','output','body:out')],
        graph=Graph(nodes={'body':Node('body','orpheus.builtin.gain'), 'optional_sink':Node('optional_sink','orpheus.builtin.wav_out',params={'file_path':'tap.wav'},compile_condition='TEST')},
                    connections=[edge('body:out','optional_sink:in')]))]
    p.graph.nodes['gain'].component='inner'
    plan=GraphCompiler(registry).compile(flatten_project(p),target='win')
    assert 'gain__body' in plan.node_configs and 'gain__optional_sink' not in plan.node_configs
    p.extra["active_compile_config"]="lab"
    plan=GraphCompiler(registry).compile(flatten_project(p),target='win')
    assert 'gain__optional_sink' in plan.node_configs
    p.subcomponents[0].graph.nodes['body'].compile_condition='!TEST'
    with pytest.raises(CompileError,match='maps to unknown node'):
        flatten_project(p)

def test_old_projects_identical_no_macro_metadata(registry):
    p=make();del p.graph.nodes['tone_test'];p.graph.nodes['tone_normal'].compile_condition=''
    p.graph.connections=p.graph.connections[::2];p.extra={}
    flat=flatten_project(p);plan=GraphCompiler(registry).compile(flat,target='win')
    assert not hasattr(plan,'compile_selection')


def test_component_debug_disallows_macro_disabled(registry):
    from types import SimpleNamespace
    from fastapi import HTTPException
    from orpheus_core.server.debug_session import _component_fixture
    p=make()
    with pytest.raises(HTTPException):
        _component_fixture(SimpleNamespace(project=p),registry,'tone_test')
