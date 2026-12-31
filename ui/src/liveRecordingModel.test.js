import { defaultLiveTracks, trendSeries, rawScopeSeries, recordingBounds, rmsDb } from './liveRecordingModel';
const t = node=>({node,kind:'output',name:'out',signal_type:'audio',dtype:'f32',live_supported:true,modes:['publication'],channels:1,frames:6,sample_rate:12000});
test('default selects only real audio output publications, never waveform slot',()=>{
 const targets=['dry_observe_rate','mic_observe_rate','spk_observe_rate'].map(t);
 targets.push({node:'mic_waveform',kind:'slot',name:'waveform',signal_type:'bulk',modes:['block_end']});
 expect(defaultLiveTracks({targets}).map(x=>x.node)).toEqual(['dry_observe_rate','mic_observe_rate','spk_observe_rate']);
 expect(defaultLiveTracks({targets:[targets[3]],workbench:{tracks:[targets[3]]}})).toEqual([]);
 expect(defaultLiveTracks({targets:targets.slice(0,3).map(t=>({...t,live_supported:undefined}))})).toEqual([]);
});
test('peak-preserving minmax and actual gaps: no fabricated zeros or bridging',()=>{
 const data={rate:10,segments:[{epoch:0,bins:[{start:0,end:2,count:2,min:-5,max:8,rms:3}]},
   {epoch:1,bins:[{start:9,end:11,count:2,min:-1,max:2,rms:1}]}]};
 const env=trendSeries(data);expect(env.y.filter(Number.isFinite)).toEqual([-5,8,-1,2]);
 expect(env.x.filter(Number.isFinite)).toEqual([.05,.05,.95,.95]);
 expect(env.y.some(Number.isNaN)).toBe(true);
 const rms=trendSeries({...data,segments:[{bins:[...data.segments[0].bins,{start:2,end:4,count:1,rms:0}]}]},'rms');
 expect(rms.y.filter(Number.isFinite)).toEqual([rmsDb(3)]);
});
test('raw sample coordinates preserve a missing interval and a segment boundary',()=>{
 const d={rate:1000,segments:[{start_frame:3,end_frame:5,values:[.1,.2]},{start_frame:8,end_frame:10,values:[.3,.4]}]};
 const s=rawScopeSeries(d);expect(s.x.filter(Number.isFinite)).toEqual([-6,-5,-1,0]);
 expect(s.y.filter(Number.isFinite)).toEqual([.1,.2,.3,.4]);expect(s.y.some(Number.isNaN)).toBe(true);
 expect(recordingBounds({rate:1000,first_frame:3,available_end:10})).toEqual([.003,.01]);
});
test('trigger is derived from one segment and does not manufacture a crossing across gaps',()=>{
 const a={rate:1000,segments:[{start_frame:0,end_frame:3,values:[-.4,-.2,-.1]},{start_frame:10,end_frame:13,values:[.1,.2,.4]}]};
 expect(rawScopeSeries(a,true).triggered).toBe(false);
 const b={rate:1000,segments:[{start_frame:0,end_frame:100,values:Array.from({length:100},(_,i)=>Math.sin(2*Math.PI*i/20))}]};
 expect(rawScopeSeries(b,true).triggered).toBe(true);
});
