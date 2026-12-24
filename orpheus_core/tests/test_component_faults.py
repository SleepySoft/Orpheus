"""组件返回错误与主动报告在动态/生成、全局/Task路径统一由Bridge读取。"""
from pathlib import Path
import subprocess

import pytest

from orpheus_core.compiler import GraphCompiler
from orpheus_core.project import Project, Graph, Node, Connection, PortRef, Task
from orpheus_core.registry import Registry
from test_interface_delivery import create_component, scalar, compile_delivery_backends

HARNESS = r'''
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include "orpheus_bridge_endpoint.h"
#ifdef DYNAMIC
#include "orpheus_runtime/runtime_bridge.h"
static orpheus::Runtime runtime;
static std::atomic<bool> running(true);
static std::atomic<bool> completed(false);
static orpheus::RuntimeBridgeEndpoint* endpoint;
#define PROCESS(mode) ((mode)?runtime.process_task("task_source",8):runtime.process_block(8))
#define BRIDGE(req,n,res,len) orpheus_bridge_endpoint_process(endpoint->endpoint(),req,n,res,sizeof(res),len)
#else
#include "orpheus_graph.h"
#include "orpheus_bridge_generated.h"
#define PROCESS(mode) ((mode)?orpheus_generated_process_task_task_source(8):orpheus_generated_process(8))
#define BRIDGE(req,n,res,len) orpheus_generated_bridge_process(req,n,res,sizeof(res),len)
#endif
#define CHECK(x) do { if(!(x)) { fprintf(stderr,"断言行%d: %s\n",__LINE__,#x); return 1; } } while(0)
static int query(OrpheusFaultRecord* records) {
    uint8_t request[16]={0},response[512]={0};size_t length=0;
    OrpheusMessageHeader header={ORPHEUS_BRIDGE_ROUTE_FAULTS,ORPHEUS_MSG_MAKE(ORPHEUS_MSG_CALL,0,1,2)};
    uint32_t count=0;
    memcpy(request,&header,8);
    if(BRIDGE(request,sizeof(request),response,&length) || length!=24+3*sizeof(*records)) return 1;
    memcpy(&count,response+16,4);if(count!=3) return 2;
    memcpy(records,response+24,3*sizeof(*records));return 0;
}
static int clear_fault(uint32_t generation) {
    uint8_t request[24]={0},response[512]={0};size_t length=0;
    OrpheusMessageHeader header={ORPHEUS_BRIDGE_ROUTE_FAULTS,ORPHEUS_MSG_MAKE(ORPHEUS_MSG_CALL,0,2,4)};
    uint32_t args[4]={0,generation,UINT32_MAX,0};
    memcpy(request,&header,8);memcpy(request+8,args,16);
    if(BRIDGE(request,sizeof(request),response,&length) || length!=8) return 1;
    memcpy(&header,response,8);return (ORPHEUS_MSG_FLAGS(&header)&ORPHEUS_MSG_FLAG_ERROR)!=0;
}
int main(int argc,char** argv) {
    int mode=atoi(argv[argc-1]);OrpheusFaultRecord records[3];
#ifdef DYNAMIC
    const auto plan=orpheus::Plan::load_from_file(argv[1]);
    CHECK(runtime.load_plan(plan,argv[2])==0);
    endpoint=new orpheus::RuntimeBridgeEndpoint(runtime,plan,running,&completed);
#else
    CHECK(orpheus_generated_init(48000,8)==0);
#endif
    CHECK(PROCESS(mode)==ORPHEUS_ERR_PROCESSING);
    CHECK(query(records)==0);
    CHECK(records[0].instance_index==0 && records[0].flags==@FLAGS@);
    CHECK(records[0].count==1 && records[0].frame_low==0);
    CHECK(records[1].flags==0 && records[2].flags==0);
    if(mode==2) {
#ifdef DYNAMIC
        int result=endpoint->serve_stdio();delete endpoint;return result;
#else
        return orpheus_generated_bridge_serve_stdio();
#endif
    }
    CHECK(clear_fault(records[0].generation+1)==0);
    CHECK(PROCESS(mode)==ORPHEUS_ERR_PROCESSING);
    CHECK(query(records)==0 && records[0].flags==@FLAGS@);
    CHECK(clear_fault(records[0].generation)==0);
    CHECK(PROCESS(mode)==0);
    CHECK(query(records)==0 && records[0].flags==0 && records[0].count==1 && records[0].last_flags==@FLAGS@);
    OrpheusValue value={ORPHEUS_VALUE_INT};
#ifdef DYNAMIC
    CHECK(runtime.get_parameter("good","calls",&value)==0);
#else
    CHECK(orpheus_control_get_value("good","calls",&value)==0);
#endif
    CHECK(value.value.i32==3);
    if(mode==3) {
#ifdef DYNAMIC
        completed=true;
        int result=endpoint->serve_stdio();delete endpoint;return result;
#else
        orpheus_generated_bridge_mark_complete();
        return orpheus_generated_bridge_serve_stdio();
#endif
    }
    /* 真实 Endpoint 关闭处理入口后，全局与 Task 入口均不得继续执行健康支路。 */
    {
        uint8_t request[12]={0},response[512]={0};size_t length=0;uint32_t command=1,state=0;
        OrpheusMessageHeader header={ORPHEUS_BRIDGE_ROUTE_EXECUTION,ORPHEUS_MSG_MAKE(ORPHEUS_MSG_CALL,0,9,1)};
        memcpy(request,&header,8);memcpy(request+8,&command,4);
        CHECK(BRIDGE(request,sizeof(request),response,&length)==0 && length==12);
        memcpy(&state,response+8,4);CHECK(state==3);
        CHECK(PROCESS(mode)==0);
#ifdef DYNAMIC
        CHECK(runtime.get_parameter("good","calls",&value)==0);
#else
        CHECK(orpheus_control_get_value("good","calls",&value)==0);
#endif
        CHECK(value.value.i32==3);
        CHECK(query(records)==0 && records[0].count==1 && records[0].flags==0);
    }
#ifdef DYNAMIC
    delete endpoint;
#else
    orpheus_generated_teardown();
#endif
    return 0;
}
'''


@pytest.mark.parametrize("active", [False, True, "silent"])
def test_fault_origin_map_clear_and_independent_sibling(tmp_path, active):
    source=create_component(tmp_path,"fault_source",{
        "out":{"direction":"output","type":"trigger","drive_port_no":1},
    }, r'''
#include "component_state.h"
#include "component_api.h"
int orpheus_test_fault_source_algorithm(orpheus_test_fault_source_State* s,orpheus_test_fault_source_IO* io,const OrpheusProcessContext* ctx) {
    return orpheus_test_fault_source_emit_out(ctx,&io->out);
}
''',source=True)
    bad=create_component(tmp_path,"fault_bad",{
        "in":{"direction":"input","type":"trigger","process":True},
    }, r'''
#include "component_state.h"
#include "orpheus_fault.h"
int orpheus_test_fault_bad_algorithm(orpheus_test_fault_bad_State* s,orpheus_test_fault_bad_IO* io,const OrpheusProcessContext* ctx) {
    if(ctx->frame_index==0) {
        @REPORT@
        return ORPHEUS_ERR_PROCESSING;
    }
    return ORPHEUS_OK;
}
'''.replace("@REPORT@", "if(orpheus_report_fault(ctx,1u,0)) return ORPHEUS_ERR_INVALID_ARG;" if active else "").replace("return ORPHEUS_ERR_PROCESSING;", "return ORPHEUS_OK;" if active == "silent" else "return ORPHEUS_ERR_PROCESSING;"))
    good=create_component(tmp_path,"fault_good",{
        "in":{"direction":"input","type":"trigger","process":True},"calls":scalar("int",0),
    }, r'''
#include "component_state.h"
int orpheus_test_fault_good_algorithm(orpheus_test_fault_good_State* s,orpheus_test_fault_good_IO* io,const OrpheusProcessContext* ctx) { s->calls++;return ORPHEUS_OK; }
''')
    registry=Registry()
    for manifest in (source,bad,good):registry.add_manifest(manifest)
    project=Project(flow_mode="task_sequence",block_size=8,tasks={"task_source":Task("task_source",sample_rate=48000,block_size=8)},graph=Graph(
        nodes={name:Node(name,"orpheus.test.fault_"+kind,task="task_source") for name,kind in [("source","source"),("bad","bad"),("good","good")]},
        connections=[Connection(PortRef("source","out"),PortRef(name,"in")) for name in ("bad","good")]))
    plan=GraphCompiler(registry).compile(project)
    harness=HARNESS.replace("@FLAGS@","1u" if active else "ORPHEUS_FAULT_PROCESS")
    harness=harness.replace('#include "orpheus_graph.h"','#include "orpheus_graph.h"\n#include "orpheus_control.h"')
    directory,plan_path,*_=compile_delivery_backends(tmp_path,registry,project,[source,bad,good],harness)
    for backend in ("dynamic","generated_backend"):
        for mode in (0,1):
            result=subprocess.run([str(directory/"build"/(backend+".exe")),str(plan_path),str(directory/"build/components"),str(mode)],capture_output=True,text=True,encoding="utf-8")
            assert result.returncode==0,(backend,mode,result.stdout,result.stderr)

    # 真正经过进程Transport、Codec、Endpoint；健康实例不占错误数据帧。
    from orpheus_core.server.bridge_process_session import ProcessBridgeSession
    from orpheus_core.link import message
    import struct
    for backend in ("dynamic", "generated_backend"):
        for server_mode in (2,3):
            session=ProcessBridgeSession([str(directory/"build"/(backend+".exe")),str(plan_path),str(directory/"build/components"),str(server_mode)],
                directory,plan.id_map,expected_graph_hash=plan.bridge_identity["graph_hash"], expected_id_map_hash=plan.bridge_identity["id_map_hash"],
                log_path=directory/(backend+str(server_mode)+".log"),probe_interval=0)
            try:
                assert session.execution_state()==(1 if server_mode==3 else 0)
                faults=session.poll_faults()
                assert [entry["node"] for entry in faults]==["bad","good","source"]
                expected=(1 if active else 0x80000000) if server_mode==2 else 0
                assert faults[0]["flags"]==expected and faults[0]["count"]==1
                assert session.snapshot()["fault_ready"]
                response=session.call(message.ROUTE_FAULTS,struct.pack("<2I",0,64|message.FAULT_SPARSE))
                page=message.decode_fault_page(response["payload"])
                assert len(page["entries"])==1 and page["next"]==3
                assert page["entries"][0]["flags"]==expected
                if server_mode==2:
                    session.clear_fault(0,faults[0]["generation"])
                    # 处理已停在通信循环，清除只排队；查询仍然可用。
                    assert session.poll_faults()[0]["flags"]==faults[0]["flags"]
            finally:
                session.stop()
            assert session.snapshot()["fault_final_complete"]
            assert session.snapshot()["faults"][0]["count"]==1


@pytest.mark.parametrize("short_delivery", [False, True])
def test_real_device_callbacks_do_not_replay_failed_block(tmp_path, short_delivery):
    source=create_component(tmp_path,"fault_audio",{
        "out":{"direction":"output","type":"audio","sample_format":"f32","channels":2,"block_size":"task:block_size","drive_port_no":1},
        "tick":{"direction":"output","type":"trigger","drive_port_no":2},
    }, (r'''
#include "component_state.h"
#include "component_api.h"
#include "orpheus_fault.h"
int orpheus_test_fault_audio_algorithm(orpheus_test_fault_audio_State* s,orpheus_test_fault_audio_IO* io,const OrpheusProcessContext* ctx) {
    if(ctx->frame_index) { orpheus_report_fault(ctx,1,0);return ORPHEUS_ERR_PROCESSING; }
    for(unsigned i=0;i<ctx->frame_count*2;i++) io->out.samples[i]=.25f;
    io->out.buffer->frame_count=ctx->frame_count;
    int rc=orpheus_test_fault_audio_emit_out(ctx,&io->out);
    if(rc) return rc;
    rc=orpheus_test_fault_audio_emit_tick(ctx,&io->tick);
    /* 故意改写已借出的上游缓冲但不再发布：设备只能读成功交付的快照。 */
    for(unsigned i=0;i<ctx->frame_count*2;i++) io->out.samples[i]=.75f;
    return rc;
}
'''.replace('if(ctx->frame_index) { orpheus_report_fault(ctx,1,0);return ORPHEUS_ERR_PROCESSING; }',
    'unsigned delivered=ctx->frame_index?64:128;' if short_delivery else
    'if(ctx->frame_index) { orpheus_report_fault(ctx,1,0);return ORPHEUS_ERR_PROCESSING; }')
    .replace('for(unsigned i=0;i<ctx->frame_count*2;i++) io->out.samples[i]=.25f;',
             'for(unsigned i=0;i<delivered*2;i++) io->out.samples[i]=ctx->frame_index?.5f:.25f;' if short_delivery else
             'for(unsigned i=0;i<ctx->frame_count*2;i++) io->out.samples[i]=.25f;')
    .replace('io->out.buffer->frame_count=ctx->frame_count;',
             'io->out.buffer->frame_count=delivered;' if short_delivery else 'io->out.buffer->frame_count=ctx->frame_count;')),source=True)
    bad=create_component(tmp_path,"fault_side",{
        "in":{"direction":"input","type":"trigger","process":True},
    }, r'''
#include "component_state.h"
int orpheus_test_fault_side_algorithm(orpheus_test_fault_side_State* s,orpheus_test_fault_side_IO* io,const OrpheusProcessContext* ctx) { return ORPHEUS_ERR_PROCESSING; }
''')
    from test_interface_delivery import ROOT
    registry=Registry()
    registry.add_manifest(source)
    registry.add_manifest(bad)
    sink=ROOT/"components/orpheus/builtin/device_out/component.yaml"
    registry.add_manifest(sink)
    project=Project(flow_mode="task_sequence",target="win",block_size=128,graph=Graph(nodes={
        "source":Node("source","orpheus.test.fault_audio"),
        "output":Node("output","orpheus.builtin.device_out",params={"channels":2}),
        "bad":Node("bad","orpheus.test.fault_side"),
    },connections=[Connection(PortRef("source","out"),PortRef("output","in")),
                   Connection(PortRef("source","tick"),PortRef("bad","in"))]))
    harness=r'''
#ifdef _MSC_VER
#pragma comment(lib,"ole32.lib")
#pragma comment(lib,"oleaut32.lib")
#pragma comment(lib,"uuid.lib")
#pragma comment(lib,"winmm.lib")
#endif
#define main unused_original_main
#ifdef DYNAMIC
#include "@ROOT@/orpheus_runtime/src/rt_host.cpp"
#else
#include "@DIR@/generated/src/host_win.c"
#endif
#undef main
int main(int argc,char** argv) {
    ma_device device;float samples[256];
    memset(&device,0,sizeof(device));
#ifdef DYNAMIC
    orpheus::Runtime runtime;
    if(runtime.load_plan(orpheus::Plan::load_from_file(argv[1]),argv[2])) return 1;
    HostContext host;
    host.runtime=&runtime;host.block_size=128;host.in_channels=host.out_channels=2;
    host.device_in_buf=NULL;host.device_out_buf=runtime.device_output_buffer("output");
    host.output_status=runtime.output_status("output");
    device.pUserData=&host;
    data_callback(&device,samples,NULL,128);
#else
    if(orpheus_generated_init(48000,128)) return 1;
    HostContext host;memset(&host,0,sizeof(host));host.out_buf=orpheus_host_device_out_buffer();
    device.pUserData=&host;
    host_data_callback(&device,samples,NULL,128);
#endif
    for(unsigned i=0;i<256;i++) if(samples[i]!=.25f) return 2;
#ifdef DYNAMIC
    data_callback(&device,samples,NULL,128);
#else
    host_data_callback(&device,samples,NULL,128);
#endif
    for(unsigned i=0;i<256;i++) if(samples[i]!=0) return 3;
    return 0;
}
'''.replace("@ROOT@",ROOT.as_posix()).replace("@DIR@",tmp_path.as_posix())
    if short_delivery:
        harness=harness.replace('for(unsigned i=0;i<256;i++) if(samples[i]!=0) return 3;',
            'for(unsigned i=0;i<256;i++) if(samples[i]!=(i<128?.5f:0)) return 3;')
    directory,plan_path,*_=compile_delivery_backends(tmp_path,registry,project,[source,sink,bad],harness,
        extra_cmake=[f'target_include_directories(dynamic PRIVATE "{ROOT.as_posix()}/third_party")'])
    for backend in ("dynamic","generated_backend"):
        result=subprocess.run([str(directory/"build"/(backend+".exe")),str(plan_path),str(directory/"build/components")],capture_output=True,text=True,encoding="utf-8")
        assert result.returncode==0,(backend,result.stdout,result.stderr)


@pytest.mark.parametrize("device",[False,True])
def test_prepare_failure_keeps_bridge_diagnostics_without_starting_device(tmp_path,device):
    from test_interface_delivery import ROOT
    from orpheus_core.server.bridge_process_session import ProcessBridgeSession
    registry=Registry()
    manifests=[ROOT/"components/orpheus/builtin"/name/"component.yaml" for name in ("wav_in","device_out" if device else "null_sink")]
    for manifest in manifests:registry.add_manifest(manifest)
    project=Project(flow_mode="task_sequence",target="win" if device else "auto",block_size=128,graph=Graph(nodes={
        "source":Node("source","orpheus.builtin.wav_in",params={"file_path":str(tmp_path/"missing.wav"),"channels":2}),
        "output":Node("output","orpheus.builtin."+("device_out" if device else "null_sink"),params={"channels":2}),
    },connections=[Connection(PortRef("source","out"),PortRef("output","in"))]))
    directory,plan_path,plan,*_=compile_delivery_backends(tmp_path,registry,project,manifests,"int main(void) { return 0; }")
    commands=[[str(ROOT/"build/orpheus_runtime.exe"),str(plan_path),str(directory/"build/components"),"--bridge-stdio"]]
    if device:
        commands.append([str(ROOT/"build/orpheus_rt_host.exe"),str(plan_path),str(directory/"build/components")])
    commands.append([str(directory/("build/generated/orpheus_generated_app.exe" if device else "build/generated/orpheus_generated_cli.exe")),"--bridge-stdio"] if not device else [str(directory/"build/generated/orpheus_generated_app.exe")])
    for index,command in enumerate(commands):
        session=ProcessBridgeSession(command,directory,plan.id_map,expected_graph_hash=plan.bridge_identity["graph_hash"], expected_id_map_hash=plan.bridge_identity["id_map_hash"],log_path=directory/f"prepare-{index}.log",probe_interval=0)
        try:
            faults=session.poll_faults()
            source=next(entry for entry in faults if entry["node"]=="source")
            assert source["flags"]==0x20000000
            assert source["code"]==-6
            assert session.snapshot()["endpoint_faulted"]
            assert session.execution_state()==2
            with pytest.raises(RuntimeError,match="只读"):
                session.clear_fault(source["index"],source["generation"])
        finally:
            session.stop()
        assert session.snapshot()["fault_final_complete"]
