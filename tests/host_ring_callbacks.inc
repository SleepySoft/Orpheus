/* 动态/生成宿主包含同一组无设备测试；直接调用各自真实回调。 */
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"回调断言失败，行 %d：%s\n",__LINE__,#x); return 1; } } while(0)

static void fill_audio(float* data,unsigned frames,unsigned start) {
    for(unsigned n=0;n<frames;++n) {
        data[n*2]=(float)(start+n+1)/8192.0f;
        data[n*2+1]=-data[n*2];
    }
}

static int check_callbacks(HostContext* host) {
    ma_pcm_rb rb;
    ma_device device;
    float input[1500*2],output[1500*2];
    /* 48 kHz、128 帧的图不能收到 480 帧回调切出的 96 帧尾块。 */
    const unsigned period = orpheus_device_period_frames(48000, 128);
    CHECK(period == 512);
    memset(&device,0,sizeof(device));device.pUserData=host;
    CHECK(ma_pcm_rb_init(ma_format_f32,2,1024,NULL,NULL,&rb)==MA_SUCCESS);
    host->rb=&rb;
    /* 环为空且游标在 960：逻辑空位 1024，物理尾段只有 64 帧。 */
    CHECK(ma_pcm_rb_seek_write(&rb,960)==MA_SUCCESS);
    CHECK(ma_pcm_rb_seek_read(&rb,960)==MA_SUCCESS);
    fill_audio(input,period,0);
    CAPTURE(&device,NULL,input,period);
    CHECK(ma_pcm_rb_available_read(&rb)==period && host->overruns==0);
    PLAYBACK(&device,output,NULL,period);
    CHECK(!memcmp(input,output,period*2*sizeof(float)) && host->underruns==0);
    CHECK(ma_pcm_rb_available_read(&rb)==0);

    const unsigned batches[]={17,511,129,1,700,23,480};
    unsigned position=period;
    for(unsigned i=0;i<sizeof(batches)/sizeof(batches[0]);++i) {
        unsigned count=batches[i];fill_audio(input,count,position);position+=count;
        CAPTURE(&device,NULL,input,count);
        CHECK(ma_pcm_rb_available_read(&rb)==count);
        PLAYBACK(&device,output,NULL,count);
        CHECK(!memcmp(input,output,count*2*sizeof(float)));
        CHECK(host->overruns==0 && host->underruns==0);
    }
    /* 真溢出只写入可用容量，保留输入前缀；不把绕回当作溢出。 */
    fill_audio(input,1500,0);
    CAPTURE(&device,NULL,input,1500);
    CHECK(ma_pcm_rb_available_read(&rb)==1024 && host->overruns==1);
    PLAYBACK(&device,output,NULL,1024);
    CHECK(!memcmp(input,output,1024*2*sizeof(float)) && host->underruns==0);

    /* 真欠载：现有 60 帧不能丢，缺少的后 68 帧才补零。 */
    fill_audio(input,60,3000);
    CAPTURE(&device,NULL,input,60);
    PLAYBACK(&device,output,NULL,128);
    CHECK(!memcmp(input,output,60*2*sizeof(float)) && host->underruns==1);
    for(unsigned n=60*2;n<128*2;++n) CHECK(output[n]==0.0f);
    CAPTURE(&device,NULL,input,0);
    CHECK(host->overruns==1);
    ma_pcm_rb_uninit(&rb);host->rb=NULL;
    return 0;
}
