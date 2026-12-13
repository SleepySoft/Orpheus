"""错误地图整次刷新、图身份、边界停止与最终快照回归，无真实设备。"""
import struct
import threading

import pytest

from orpheus_core.bridge import BridgeSession, OlinkCodec
from orpheus_core.link import message
from test_serial_session import PipeTransport, FakeDevice, ID_MAP, ID_MAP_HASH


def test_control_table_digest_does_not_stand_in_for_graph_identity():
    from pathlib import Path
    from orpheus_core.compiler import GraphCompiler
    from orpheus_core.project import Project, Graph, Node, Connection, PortRef
    from orpheus_core.registry import Registry
    root=Path(__file__).resolve().parents[2]
    registry=Registry()
    for name in ('signal_gen','gain'):
        registry.add_manifest(root/'components/orpheus/builtin'/name/'component.yaml')
    identities=[]
    for rate in (48000,44100):
        project=Project(sample_rate=rate,block_size=128,graph=Graph(nodes={
            'source':Node('source','orpheus.builtin.signal_gen',params={'channels':2}),
            'gain':Node('gain','orpheus.builtin.gain',params={'channels':2}),
        },connections=[Connection(PortRef('source','out'),PortRef('gain','in'))]))
        identities.append(GraphCompiler(registry).compile(project).bridge_identity)
    assert identities[0]['id_map_hash']==identities[1]['id_map_hash']
    assert identities[0]['graph_hash']!=identities[1]['graph_hash']


class FaultDevice(FakeDevice):
    def __init__(self,transport,quiesce=True):
        super().__init__(transport)
        self.generation=1
        self.routes=[]
        self.quiesce=quiesce
        self.quiescing=False
        self.state_reads=0
        self.fail_faults=False

    def _handle(self,frame):
        parsed=message.parse_frame(frame)
        route=parsed['route'];self.routes.append(route)
        payload=None;flags=0
        if route==message.ROUTE_HELLO:
            capabilities=message.CAP_HALF_DUPLEX|message.CAP_FAULTS|message.CAP_STOP
            if self.quiesce:capabilities|=message.CAP_QUIESCE
            payload=struct.pack('<6I',message.BRIDGE_PROTOCOL_VERSION,4,capabilities,4100,0,0)
        elif route==message.ROUTE_EXECUTION:
            if parsed['payload']:
                assert parsed['payload']==struct.pack('<I',1)
                self.quiescing=True
            self.state_reads+=1
            stopped=self.quiescing and self.state_reads>=3
            if stopped:self.generation=2
            payload=struct.pack('<I',3 if stopped else 0)
        elif route==message.ROUTE_FAULT_NAMES:
            payload=struct.pack('<4I',0,1,1,0)+struct.pack('<2I',0,4)+b'gain'
        elif route==message.ROUTE_FAULTS:
            payload=struct.pack('<4I',0,1,1,1)+struct.pack('<10I',0,1,1,0,self.generation,self.generation,0,0,1,0)
            if self.fail_faults:flags=message.FLAG_ERROR
        if payload is None:return super()._handle(frame)
        return message.make_frame(route,parsed['call_id'],message.RESPONSE,payload,flags)


def connected(quiesce=True):
    transport=PipeTransport();device=FaultDevice(transport,quiesce)
    session=BridgeSession(transport,OlinkCodec(),ID_MAP,call_timeout=.1,call_retries=0)
    session.connect(expected_id_map_hash=ID_MAP_HASH,expected_graph_hash=0x11)
    session.poll_faults()
    return session,device


def test_rehandshake_rotates_session_and_rejects_old_clear_before_send():
    session,device=connected()
    try:
        old=session.snapshot()['session_id']
        session.connect(expected_id_map_hash=ID_MAP_HASH,expected_graph_hash=0x11)
        assert session.session_id!=old
        assert not session.snapshot()['fault_ready'] and not session.snapshot()['faults']
        device.routes=[]
        with pytest.raises(RuntimeError,match='会话已更换'):
            session.clear_fault(0,1,session_id=old)
        assert not device.routes
    finally:session.close()


@pytest.mark.parametrize('graph', [None,0x22])
def test_same_control_table_without_matching_graph_is_readonly(graph):
    transport=PipeTransport();FakeDevice(transport)
    session=BridgeSession(transport,OlinkCodec(),ID_MAP)
    try:
        session.connect(expected_id_map_hash=ID_MAP_HASH,expected_graph_hash=graph)
        assert not session.identity_verified
        with pytest.raises(RuntimeError,match='hash'):
            session.set_parameter('front__trim','gain_db',1)
        with pytest.raises(RuntimeError,match='身份'):
            session.poll_faults()
    finally:session.close()


@pytest.mark.parametrize('failure', ['none','read','unsupported'])
def test_stop_waits_for_quiescence_then_snapshot_before_disconnect(failure):
    session,device=connected(failure!='unsupported')
    device.fail_faults=failure=='read'
    device.routes=[]
    session.stop(timeout=1)
    snapshot=session.snapshot()
    assert not snapshot['running']
    assert snapshot['fault_final_complete']==(failure=='none')
    assert snapshot['faults'][0]['generation']==(2 if failure=='none' else 1)
    assert device.routes[-1]==message.ROUTE_STOP
    if failure=='none':
        assert device.state_reads>=3
        assert device.routes.index(message.ROUTE_FAULTS)>device.routes.index(message.ROUTE_EXECUTION)
        assert not snapshot['fault_final_error']
    else:
        assert snapshot['fault_final_error']
    with pytest.raises(RuntimeError,match='停止'):
        session.clear_fault(0,1)


def test_fault_refresh_serializes_all_pages_and_identity_cache():
    session,device=connected()
    session._fault_names=['a','b']
    paused=threading.Event();release=threading.Event();new_call=threading.Event()
    original_decode=message.decode_fault_page
    errors=[]
    def call(route,payload=b'',**kwargs):
        start,_=struct.unpack('<2I',payload)
        old=threading.current_thread().name=='old-query'
        if not old:new_call.set()
        generation=1 if old else 2
        record=struct.pack('<10I',start,1,1,0,generation,generation,0,0,1,0)
        return {'error':False,'flags':0,'payload':struct.pack('<4I',start,2,1,start+1)+record}
    def decode(payload):
        page=original_decode(payload)
        if threading.current_thread().name=='old-query' and page['start']==1:
            paused.set();assert release.wait(3)
        return page
    def refresh():
        try:session.poll_faults()
        except Exception as exc:errors.append(exc)
    session.call=call
    message.decode_fault_page=decode
    old=threading.Thread(target=refresh,name='old-query')
    new=threading.Thread(target=refresh,name='new-query')
    try:
        old.start();assert paused.wait(3)
        new.start();assert not new_call.wait(.05)
        release.set();old.join(3);new.join(3)
        assert not old.is_alive() and not new.is_alive() and not errors
        assert [e['generation'] for e in session.snapshot()['faults']]==[2,2]
    finally:
        release.set();old.join(3)
        if new.ident:new.join(3)
        message.decode_fault_page=original_decode;session.close()
