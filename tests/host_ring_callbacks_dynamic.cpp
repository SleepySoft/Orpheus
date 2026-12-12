/* 只复用源码中的回调；原 main 不运行，不初始化真实声卡。 */
#define main orpheus_unused_device_main
#include "../orpheus_runtime/src/rt_host.cpp"
#undef main
#define CAPTURE rb_capture_callback
#define PLAYBACK rb_playback_callback
#include "host_ring_callbacks.inc"

int main(int argc,char** argv) {
    CHECK(argc==3);
    orpheus::Runtime runtime;
    orpheus::Plan plan=orpheus::Plan::load_from_file(argv[1]);
    CHECK(runtime.load_plan(plan,argv[2])==ORPHEUS_OK);
    HostContext host;
    host.runtime=&runtime;host.in_channels=host.out_channels=2;host.block_size=128;
    host.device_in_buf=runtime.get_output_buffer("input","out");
    host.device_out_buf=runtime.get_input_buffer("output","in");
    host.rb=NULL;
    CHECK(host.device_in_buf && host.device_out_buf);
    return check_callbacks(&host);
}
