/** Pure transformations of producer-indexed recording data. Never concatenate
 * probe polling windows or infer missing samples. */
import { findScopeTrigger, scopeWindowCount } from './waveformScope';

export const liveTrackKey = target => JSON.stringify([target.node, target.kind, target.name]);
export const liveEligible = target => target.kind === 'output' && target.signal_type === 'audio' && target.dtype === 'f32' && target.logical_type !== 'complex<f32>' && !target.logical_layout && target.live_supported === true
  && target.modes?.includes('publication');
export function defaultLiveTracks(catalog) {
  const eligible = (catalog?.targets || []).filter(liveEligible);
  const preferred = ['dry_observe_rate','mic_observe_rate','spk_observe_rate'].map(node =>
    eligible.find(t => t.node === node && t.name === 'out'));
  if (preferred.every(Boolean)) return preferred.map(t => ({ ...t, mode:'publication',every:1,channel:0 }));
  return (catalog?.workbench?.tracks || []).flatMap(t => {
    const resolved = eligible.find(item => liveTrackKey(t) === liveTrackKey(item));
    return resolved ? [{ ...resolved, mode:'publication', every:1, channel:t.channel || 0 }] : [];
  }).filter((t,i,a) => a.findIndex(x => liveTrackKey(x) === liveTrackKey(t)) === i).slice(0, 32);
}

const finite = Number.isFinite;
const validIndex = n => Number.isSafeInteger(n) && n >= 0;
function validBin(b) {
  return validIndex(b.start) && validIndex(b.end) && b.end > b.start
    && Number.isSafeInteger(b.count) && b.count > 0 && b.count <= b.end-b.start;
}
export const rmsDb = n => finite(n) && n >= 0 ? 20*Math.log10(Math.max(n,1e-12)) : NaN;

export function trendSeries(data, metric='envelope') {
  const rate = data?.rate;
  const x=[], y=[];
  if (!finite(rate) || rate <= 0) return { x,y };
  let previousEnd = null;
  const gap = () => { x.push(NaN); y.push(NaN); previousEnd=null; };
  for (const segment of data.segments || []) {
    gap();
    for (const b of segment.bins || []) {
      if (!validBin(b)) {gap();continue;}
      // A partial/invalid bin may still contain a true peak, but cannot connect
      // an RMS trend across missing source samples.
      if (previousEnd !== null && b.start !== previousEnd) gap();
      const centre=(b.start+b.end-1)/(2*rate);
      if (metric==='rms') {
        if (b.count !== b.end-b.start || !finite(b.rms)) {gap();continue;}
        x.push(centre);y.push(rmsDb(b.rms));previousEnd=b.end;
      } else {
        if (finite(b.min)&&finite(b.max)&&b.max>=b.min) {
          x.push(centre,centre,NaN);y.push(b.min,b.max,NaN);
        }
        previousEnd=b.end;
      }
    }
  }
  return { x,y };
}

/** Display exactly the raw producer samples at their sample indexes. Trigger
 * on a single contiguous segment only; fall back to latest if none qualifies. */
export function rawScopeSeries(data, triggerMode=false) {
  const rate=data?.rate;
  const x=[],y=[];
  if (!finite(rate)||rate<=0) return {x,y,triggered:false};
  const segments=(data.segments||[]).filter(s => validIndex(s.start_frame)&&validIndex(s.end_frame)
    && s.end_frame>s.start_frame && Array.isArray(s.values)&&s.values.length===s.end_frame-s.start_frame);
  if (!segments.length) return {x,y,triggered:false};
  if (triggerMode) {
    for (let i=segments.length-1;i>=0;i--) {
      const s=segments[i], count=scopeWindowCount(s.values.length,rate,'auto');
      const values=s.values.map(v=>finite(v)?v:NaN);
      const t=findScopeTrigger(values,count);
      if (t) return {
        x:values.slice(t.start,t.start+t.count).map((_,j)=>(t.start+j-t.index)*1000/rate),
        y:values.slice(t.start,t.start+t.count),triggered:true,
      };
    }
  }
  const end=segments.at(-1).end_frame;
  for (const s of segments) {
    x.push(NaN);y.push(NaN);
    s.values.forEach((v,i)=>{ x.push((s.start_frame+i-end+1)*1000/rate);y.push(finite(v)?v:NaN); });
  }
  return {x,y,triggered:false};
}

export function recordingBounds(data) {
  if (!finite(data?.rate)||data.rate<=0) return null;
  const first=data.first_frame, last=data.available_end;
  return validIndex(first)&&validIndex(last)&&last>=first
    ? [first/data.rate,last/data.rate] : null;
}
export function latestBin(data) {
  for (const segment of (data?.segments||[]).slice().reverse()) {
    const b=(segment.bins||[]).filter(validBin).at(-1);
    if(b)return b;
  }
  return null;
}
