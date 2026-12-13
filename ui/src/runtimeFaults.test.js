import { faultHex, nodeFaults, faultInstanceLabel, mergeRuntimeSnapshot } from './runtimeFaults';

test('停止先保留已见记录，缺少最终快照时明确不完整', () => {
  const previous={ running:true, sessionId:'a', faults:[{node:'gain',flags:1}], faultSupported:true, faultReady:true };
  const next=mergeRuntimeSnapshot(previous,{status:'stopped'},true);
  expect(next.faults).toEqual(previous.faults);
  expect(next.faultSupported && next.faultReady).toBe(true);
  expect(next.running).toBe(false);
  expect(next.faultFinalComplete).toBe(false);
  expect(next.faultFinalError).toContain('未取得最终快照');
  expect(mergeRuntimeSnapshot(previous,{faults:[],fault_ready:false,fault_final_complete:false},true).faults)
    .toEqual(previous.faults);
  const complete=mergeRuntimeSnapshot(previous,{session_id:'a',faults:[{node:'gain',flags:0,count:1}],fault_final_complete:true},true);
  expect(complete.faults[0].flags).toBe(0);
  expect(complete.faultFinalComplete).toBe(true);
});

test('新运行会话不得继承旧会话错误记录', () => {
  expect(mergeRuntimeSnapshot({sessionId:'a',faults:[{flags:1}]},{session_id:'b',running:true}).faults).toEqual([]);
});

test('uint32 高位与零值按固定八位十六进制显示', () => {
  expect(faultHex(0x80000000)).toBe('0x80000000');
  expect(faultHex(-1)).toBe('0xFFFFFFFF');
  expect(faultHex(0)).toBe('0x00000000');
});
test('按工程实例路径定位，不把共享定义中的其它实例标错', () => {
  const faults = [{node:'left__gain',flags:1}, {node:'right__gain',flags:2}, {node:'left__gain2',flags:0}];
  const path=[{viewKey:'main'},{viewKey:'sub:eq',nodeId:'left'}];
  expect(nodeFaults(faults,'gain','sub:eq',path)).toEqual([faults[0]]);
  expect(nodeFaults(faults,'left','main',[{viewKey:'main'}],true)).toEqual([faults[0]]);
  expect(nodeFaults(faults,'gain','sub:eq',[])).toEqual([]);
  expect(nodeFaults(faults,'gain2','sub:eq',path)).toEqual([]);
});

test('原子实例不因另一个含双下划线的ID而聚合故障', () => {
  expect(nodeFaults([{node:'gain__other',flags:1}], 'gain', 'main', [])).toEqual([]);
});

test('错误记录优先显示工程用途，复用定义按实例路径区分', () => {
  const views={main:{nodes:[{id:'left',data:{label:'前级均衡',component:'eq'}},{id:'right',data:{label:'后级均衡',component:'eq'}}]},
    'sub:eq':{nodes:[{id:'gain',data:{label:'输出音量'}}]}};
  expect(faultInstanceLabel(views,'left__gain')).toBe('前级均衡 / 输出音量');
  expect(faultInstanceLabel(views,'right__gain')).toBe('后级均衡 / 输出音量');
  expect(faultInstanceLabel(views,'unknown')).toBe('unknown');
});
