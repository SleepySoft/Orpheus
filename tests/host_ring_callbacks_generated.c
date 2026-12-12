#define main orpheus_unused_device_main
#include "host_win.c"
#undef main
#define CAPTURE host_rb_capture_callback
#define PLAYBACK host_rb_playback_callback
#include "host_ring_callbacks.inc"

int main(void) {
    HostContext host;
    memset(&host,0,sizeof(host));
    CHECK(orpheus_generated_init(HOST_SR,HOST_BS)==ORPHEUS_OK);
    host.in_buf=orpheus_host_device_in_buffer();host.out_buf=orpheus_host_device_out_buffer();
    CHECK(host.in_buf && host.out_buf);
    int result=check_callbacks(&host);
    orpheus_generated_teardown();
    return result;
}
