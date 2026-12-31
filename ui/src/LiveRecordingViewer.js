import React, { useEffect, useRef, useState } from 'react';
import Plot from './plot/Plot';
import * as api from './api';
import { t as $t } from './i18n';
import { trendSeries, rawScopeSeries, recordingBounds, latestBin, rmsDb } from './liveRecordingModel';
import './LiveRecordingViewer.css';

const fmt=n=>Number.isFinite(n)?n.toFixed(3):'—';
const statusText=status=>({ recording:$t('录制中'), complete:$t('已完成'), stopped:$t('已停止'),
  full:$t('记录容量已满'), truncated:$t('记录达到边界'), incomplete:$t('记录不完整'), error:$t('记录失败') }[status]||status||$t('等待采集'));
const colors=['#65d9ff','#f9c74f','#90be6d','#e879a9'];

// The file/adapter is the source of truth. The UI asks for a bounded published
// range, never accumulates rt/status waveform snapshots.
export default function LiveRecordingViewer({ project, recording, runtimeRunning, onStop, selection=[] }) {
  const id=recording?.run_id;
  const tracks=recording?.tracks?.length ? recording.tracks : selection;
  const tracksRef=useRef(tracks);tracksRef.current=tracks;
  const trackIdentity=JSON.stringify(tracks.map(t=>[t.node,t.kind,t.name]));
  const [seconds,setSeconds]=useState(5);
  const [follow,setFollow]=useState(true);
  const [historyEnd,setHistoryEnd]=useState(null);
  const [metric,setMetric]=useState('envelope');
  const [scopeTrack,setScopeTrack]=useState(0);
  const [trigger,setTrigger]=useState(false);
  const [channels,setChannels]=useState({});
  const [epochs,setEpochs]=useState({});
  const [views,setViews]=useState({});
  const [scope,setScope]=useState(null);
  const [error,setError]=useState('');
  const [updated,setUpdated]=useState(null);
  const viewsRef=useRef(views);viewsRef.current=views;
  const observedStatuses=Object.values(views).map(v=>v?.status).filter(Boolean);
  const terminal=['complete','stopped','full','truncated','incomplete','error'];
  const status=terminal.includes(recording?.status)?recording.status:observedStatuses.length&&observedStatuses.every(x=>terminal.includes(x))?observedStatuses.at(-1):recording?.status||observedStatuses.at(-1);
  const active=runtimeRunning && !terminal.includes(status);
  const bounds=Object.values(views).map(recordingBounds).filter(Boolean);
  const maxEnd=bounds.length?Math.max(...bounds.map(v=>v[1])):0;
  const minStart=bounds.length?Math.min(...bounds.map(v=>v[0])):0;
  const chosenEnd=historyEnd ?? maxEnd;
  useEffect(()=>{
    setViews({});setScope(null);setError('');setUpdated(null);setFollow(true);setHistoryEnd(null);setScopeTrack(0);setChannels({});setEpochs({});
  },[id,project]);

  useEffect(()=>{
    if(!id || !tracksRef.current.length || (!follow && historyEnd==null))return undefined;
    const abort=new AbortController();
    let timer;
    const share={ signal:abort.signal };
    const read=async()=>{
      // Bound the number of simultaneous IO requests. Each result represents
      // its own committed sample interval; do not imply synchronized HTTP reads.
      const requested=tracksRef.current.map((track,i)=>({
        index:i,channel:channels[i]||0,epoch:epochs[i],first:viewsRef.current[i]?.first_frame,last:viewsRef.current[i]?.available_end,rate:viewsRef.current[i]?.rate||track.rate||track.sample_rate,
      }));
      const params=(track,raw=false)=>{
        const span=raw?(Number.isFinite(track.rate)&&track.rate>0?Math.min(.08,8192/track.rate):.01):seconds;
        const desired=historyEnd==null||!Number.isFinite(track.rate)?undefined:Math.floor(historyEnd*track.rate);
        const end=desired===undefined?undefined:Math.max(track.first??0,Math.min(track.last??desired,desired));
        return {...(end===undefined?{seconds:span}:{start:Math.max(track.first??0,end-Math.min(raw?8192:Infinity,Math.ceil(span*track.rate))),end}),
          pixels:raw?1000:800,channel:track.channel,...(track.epoch==null?{}:{epoch:track.epoch}),...(raw?{raw:true}:{})};
      };
      try{
        const next={};
        for(const track of requested) {
          if(abort.signal.aborted)return;
          next[track.index]=await api.getLiveObservation(project,id,track.index,params(track),share);
        }
        const focus=requested[scopeTrack] || requested[0];
        const raw=await api.getLiveObservation(project,id,focus.index,params(focus,true),share);
        if(abort.signal.aborted)return;
        setViews(next);setScope(raw);setError('');setUpdated(Date.now());
      }catch(e){
        if(!abort.signal.aborted)setError(String(api.errorDetail(e)));
      }finally {
        if(active&&follow&&historyEnd==null&&!abort.signal.aborted)timer=setTimeout(read,750);
      }
    };
    read();
    return()=>{abort.abort();clearTimeout(timer)};
  },[project,id,trackIdentity,seconds,follow,historyEnd,channels,epochs,scopeTrack,active]); // stable identity/config, not polling metadata
  if(!id)return null;
  const frozen=!follow&&historyEnd==null;
  const scopeSeries=rawScopeSeries(scope,trigger);
  const download=recording.artifact || Object.values(views).find(v=>v.artifact)?.artifact;
  return <section className="live-recording" aria-label={$t('实时录波与示波')}>
    <div className="live-recording-heading">
      <b>{$t('实时录波与示波')}</b>
      <span className={active?'live-recording-state active':'live-recording-state'} data-recording-status={status||''}>
        {statusText(status)}
      </span>
      <span>{follow&&historyEnd==null?$t('跟随新采样'):$t('显示冻结或历史回看')}</span>
      {!active&&runtimeRunning&&<small>{$t('记录已结束；模型仍在运行')}</small>}
      <small>{recording.environment || ''}</small>{Number.isFinite(recording.lost_publications)&&recording.lost_publications>0&&<small>{ $t('录制丢失 {0} 次发布',[recording.lost_publications]) }</small>}
      <span>{updated?$t('最近读取 {0}',[new Date(updated).toLocaleTimeString()]):$t('等待读取')}</span>
    </div>
    <div className="live-recording-controls">
      <label>{$t('时域窗口')} <select aria-label={$t('录波时间窗口')} value={seconds} disabled={frozen} onChange={e=>setSeconds(Number(e.target.value))}>
        {[1,5,10,30,60].map(n=><option key={n} value={n}>{n} s</option>)}
      </select></label>
      <button aria-pressed={metric==='envelope'} onClick={()=>setMetric('envelope')}>{$t('峰值包络')}</button>
      <button aria-pressed={metric==='rms'} onClick={()=>setMetric('rms')}>{$t('RMS 趋势')}</button>
      <button disabled={!follow || !updated} onClick={()=>{setFollow(false);setHistoryEnd(null)}}>{$t('暂停显示')}</button>
      <button disabled={follow&&historyEnd==null} onClick={()=>{setHistoryEnd(null);setFollow(true)}}>{$t('回到最新采样')}</button>
      {runtimeRunning&&onStop&&<button className="live-recording-stop" onClick={onStop}>{$t('停止运行并结束录波')}</button>}
    </div>
    {bounds.length>0&&<div className="live-recording-history">
      <label>{$t('查看截至')} {fmt(chosenEnd)} s
        <input aria-label={$t('录波回看位置')} type="range" min={minStart} max={Math.max(minStart,maxEnd)}
          step="0.01" value={chosenEnd} onChange={e=>{setFollow(false);setHistoryEnd(Number(e.target.value));}}/>
      </label><span>{$t('已记录范围')} {fmt(minStart)}–{fmt(maxEnd)} s</span>
    </div>}
    {error&&<p role="alert">{$t('读取录波失败或宿主不支持实时录波：{0}',[error])}</p>}
    <div className="live-recording-tracks">
      {tracks.map((t,i)=>{
        const data=views[i], line=trendSeries(data,metric), last=latestBin(data);
        const rate=data?.rate||t.rate||t.sample_rate, count=data?.channels||t.channels||1;
        const hasValues=line.y.some(Number.isFinite);
        const left=Number.isFinite(data?.first_frame)&&data?.rate?Math.max(0,(data.end_frame||data.available_end)/data.rate-seconds):undefined;
        const end=data?.rate?(data.end_frame||data.available_end)/data.rate:undefined;
        return <div className="live-recording-track" key={i} data-recording-track={i}>
          <header><b>{t.label||t.node+':'+t.name}</b> <code>{t.node}:{t.name}</code>
            <small>{rate?rate+' Hz':'—'} · {count} ch{data?.epoch!=null?' · '+$t('代次')+' '+data.epoch:''}</small>
            {count>1&&<select aria-label={$t('录波通道 {0}',[i+1])} value={channels[i]||0} disabled={frozen}
              onChange={e=>setChannels(prev=>({...prev,[i]:Number(e.target.value)}))}>
              {Array.from({length:count},(_,c)=><option value={c} key={c}>CH{c+1}</option>)}</select>}
            {data?.epochs?.length>1&&<label>{$t('记录代次')} <select disabled={frozen} value={epochs[i] ?? ''} onChange={e=>setEpochs(prev=>({...prev,[i]:e.target.value===''?undefined:Number(e.target.value)}))}>
              <option value="">{$t('最新代次')}</option>{data.epochs.map(e=><option key={e.epoch} value={e.epoch}>{e.epoch}</option>)}
            </select></label>}
            <button disabled={frozen} aria-pressed={scopeTrack===i} onClick={()=>setScopeTrack(i)}>{$t('短时示波')}</button>
          </header>
          <div className="live-recording-plot">
            <Plot variant="panel" series={hasValues?[{id:'trend',type:'line',color:colors[i%colors.length],...line}]:[]}
              x={{label:$t('记录时间'),unit:'s',domain:Number.isFinite(end)&&end>left?[left,end]:undefined}}
              y={{label:metric==='rms'?'RMS':'Min / Max',unit:metric==='rms'?'dB re 1':''}} emptyText={$t('等待有效采样')}/>
          </div>
          <div className="live-recording-meta">
            <span>{last?$t('末端 RMS {0} dB re 1',[fmt(rmsDb(last.rms))]):'RMS —'}</span>
            <span>{last?'Min '+fmt(last.min)+' · Max '+fmt(last.max):''}</span>
            <span>{data?.truncated?$t('返回范围截断')+' · ':''}{data?.gaps?.length?$t('缺口 {0} 段',[data.gaps.length]):data?$t('返回窗无已报告缺口'):$t('尚未取得记录')}</span>
          </div>
        </div>;
      })}
    </div>
    <div className="live-recording-short">
      <header><b>{$t('同一录波的短时波形')} · {tracks[scopeTrack]?.node||'—'}</b>
        <button aria-pressed={!trigger} onClick={()=>setTrigger(false)}>{$t('最新')}</button>
        <button aria-pressed={trigger} onClick={()=>setTrigger(true)}>{$t('触发')}</button>
        <small>{scope?.rate&&scope?.segments?.length?fmt((scope.segments.at(-1).end_frame-scope.segments[0].start_frame)/scope.rate)+' s · ':''}{scopeSeries.triggered?$t('已触发'):trigger?$t('未触发，显示最新采样'):$t('真实连续段')}</small></header>
      <div className="live-recording-short-plot">
        <Plot variant="panel" series={scopeSeries.y.some(Number.isFinite)?[{id:'raw',type:'line',color:colors[scopeTrack%colors.length],x:scopeSeries.x,y:scopeSeries.y}]:[]}
          x={{label:scopeSeries.triggered?$t('相对触发'):$t('相对最新样本'),unit:'ms'}} y={{label:$t('幅值')}} emptyText={$t('等待有效采样')}/>
      </div>
    </div>
    <small>{$t('峰值包络与 RMS 来自实际记录的采样区间；缺口不补值或跨段连线。短时示波读取同一记录的真实连续段。暂停只冻结显示。')}</small>
    {!active&&download&&<div className="observation-links">
      <a href={api.projectFileUrl(project,download)} download>{$t('下载原始录波')}</a>
      {recording.request&&<a href={api.projectFileUrl(project,recording.request)} download>{$t('下载本次观测配置')}</a>}
    </div>}
  </section>
}
