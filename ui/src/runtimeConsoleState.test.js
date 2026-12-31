import { emptyConsole, ingestRuntimeConsole, clearConsole, consoleRows, ringOverlap } from './runtimeConsoleState';
const wire = (start, lines, running=true, extra={}) => ({
  sessionId:'a', running, logs:lines, logStartSeq:start, logEndSeq:start+lines.length, ...extra,
});
const input = (s, rt) => ingestRuntimeConsole(s, 'p', rt, 1000);
const kinds = s => s.records.map(x=>x.kind);
const lines = s => s.records.filter(x=>x.kind==='line').map(x=>x.text);
test('真实序号保留同文重复而不重复轮询快照', () => {
  let s=input(emptyConsole('p'),wire(0,['same','same']));
  expect(kinds(s)).toEqual(['start','line','line']);
  s=input(s,wire(0,['same','same']));
  s=input(s,wire(1,['same','same','new']));
  expect(lines(s)).toEqual(['same','same','same','new']);
  expect(new Set(s.records.map(r=>r.key)).size).toEqual(s.records.length);
});
test('清屏保留已消费游标，环缺口和新会话不会复活或丢失', () => {
  let s=input(emptyConsole('p'),wire(0,['old']));
  s=clearConsole(s);
  s=input(s,wire(0,['old']));
  expect(s.records).toEqual([]);
  s=input(s,wire(5,['fresh']));
  expect(kinds(s)).toEqual(['gap','line']);
  expect(s.records[0].count).toBe(4);
  s=input(s,wire(5,['fresh'],false,{exitCode:0,execution:{stop_reason:'time_cap'}}));
  s=input(s,wire(5,['fresh'],false,{exitCode:0}));
  expect(kinds(s)).toEqual(['gap','line','end']);
  expect(s.records.at(-1).execution.stop_reason).toBe('time_cap');
  s=input(s,wire(0,['old'],true,{sessionId:'b'}));
  expect(lines(s)).toEqual(['fresh','old']);
  expect(s.records.at(-1).key).toBe('rt:2:seq:0');
  expect(ingestRuntimeConsole(s,'q',{running:false},2000).records).toEqual([]);
});
test('启动时真实计划时长晚到，清屏后不复活；手动结束携带退出状态', () => {
  let s=input(emptyConsole('p'),{running:true,logs:[]});
  s=input(s,wire(0,['ready'],true,{execution:{mode:'offline_live',planned_seconds:300}}));
  expect(s.records[0].execution.planned_seconds).toBe(300);
  s=clearConsole(s);
  s=input(s,wire(0,['ready','stop'],false,{execution:{stop_reason:'user_stop',elapsed_seconds:3},exitCode:0}));
  expect(kinds(s)).toEqual(['line','end']);
  expect(s.records.at(-1)).toMatchObject({exitCode:0,execution:{stop_reason:'user_stop',elapsed_seconds:3}});
});
test('旧server快照重叠按位置，不按文本set去重；真实退出仍单次', () => {
  expect(ringOverlap(['a','b','b'],['b','b','c'])).toBe(2);
  let s=input(emptyConsole('p'),{running:true,logs:['a','b','b']});
  s=input(s,{running:true,logs:['b','b','c']});
  expect(lines(s)).toEqual(['a','b','b','c']);
  s=clearConsole(s);
  s=input(s,{running:true,logs:['b','b','c']});
  expect(s.records).toEqual([]);
  s=input(s,{running:false,logs:['b','c','d']});
  expect(kinds(s)).toEqual(['line','end']);
  expect(s.records.at(-1).exitCode).toBeUndefined();
});
test('job与native以收到时间统一排序，保留实际重复', () => {
  const s=ingestRuntimeConsole(emptyConsole('p'),'p',wire(0,['ready']),2000);
  const rows=consoleRows([{id:1,title:'build',time:new Date(1000),lines:['same']},{id:2,title:'build',time:new Date(3000),lines:['same']}],s);
  expect(rows.map(x=>x.kind)).toEqual(['job','start','line','job']);
});
