import { tracePort, traceName } from './portTrace';
const n=(id,component,ports)=>({id,data:{component,ports:ports.map(id=>({id}))}});
const e=(source,sourceHandle,target,targetHandle,data)=>({source,sourceHandle,target,targetHandle,data});
const m=(id,maps_to,direction,propagate_drive)=>({id,maps_to,direction,propagate_drive});
const views={main:{nodes:[n('example','sub:example',[])],edges:[]},
 'sub:example':{nodes:[n('road','sub:road',[])],edges:[]},
 'sub:road':{nodes:[n('sequence','sequence',['out']),n('sensors','sub:sensors',['mic_tick','accel_tick'])],edges:[e('sequence','out','sensors','mic_tick'), e('sequence','out','sensors','accel_tick')]},
 'sub:sensors':{nodes:[n('gather_mic','bulk',['tick','in0']),n('gather_accel','bulk',['tick']),n('sample','sampler',['out'])],edges:[e('sample','out','gather_mic','in0',{propagate_drive:false})]}};
const subs=[{id:'example',ports:[]},{id:'road',ports:[]},{id:'sensors',ports:[m('mic_tick','gather_mic:tick','input'),m('accel_tick','gather_accel:tick','input')]}];
const road=[{viewKey:'main'},{viewKey:'sub:example',nodeId:'example'},{viewKey:'sub:road',nodeId:'road'}];
const sensors=[...road,{viewKey:'sub:sensors',nodeId:'sensors'}];
test('Example-like input traces up through explicit mapping to exact sequence port',()=>{
 const [r]=tracePort(views,subs,sensors,'gather_mic','tick','input');
 expect(traceName(r.endpoint)).toBe('example / road / sequence.out');
 expect(r.steps.map(s=>s.kind)).toEqual(['mapping','wire']);
 expect(r.complete).toBe(true);
});
test('fanout resolves both real leaves and preserves full instance identity',()=>{
 expect(tracePort(views,subs,road,'sequence','out','output').map(r=>traceName(r.endpoint))).toEqual([
 'example / road / sensors / gather_mic.tick','example / road / sensors / gather_accel.tick']);
});
test('bind-only is not a trigger and invalid instance path never guesses',()=>{
 expect(tracePort(views,subs,sensors,'gather_mic','in0','input')[0].bindOnly).toBe(true);
 expect(tracePort(views,subs,[...road,{viewKey:'sub:sensors',nodeId:'wrong'}],'gather_mic','tick','input')).toEqual([]);
});
test('extra levels preserve mapping chain and independent reused instance',()=>{
 const v={...views,'sub:road':{nodes:[n('sequence','sequence',['out']),n('outer','sub:outer',['tick']),n('other','sub:outer',['tick'])],edges:[e('sequence','out','outer','tick'),e('sequence','out','other','tick')]},
 'sub:outer':{nodes:[n('sensors','sub:sensors',['mic_tick'])],edges:[]}};
 const s=[...subs,{id:'outer',ports:[m('tick','sensors:mic_tick','input')]}];
 expect(tracePort(v,s,road,'sequence','out','output').map(r=>traceName(r.endpoint))).toEqual([
 'example / road / outer / sensors / gather_mic.tick','example / road / other / sensors / gather_mic.tick']);
 const t=[...road,{viewKey:'sub:outer',nodeId:'other'},{viewKey:'sub:sensors',nodeId:'sensors'}];
 expect(tracePort(v,s,t,'gather_mic','tick','input')[0].steps.map(s=>s.kind)).toEqual(['mapping','mapping','wire']);
});
