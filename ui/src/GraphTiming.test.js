import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import GraphTiming, { EmitOrder, SourceTiming, timingEdgeIndex, timingForView } from './GraphTiming';

const order = { kind: 'declared', ports: ['out', 'tick'], may_skip: true };
const makeEdge = (to, ordinal) => ({ from_port: 'out', to_node: to,
  to_path: ['pilot', to], to_port: 'in', kind: 'audio', ordinal });
const timing = {
  tasks: [{ id: 'main', sample_rate: 48000, tick_frames: 32,
    source: { node: 'clock', source_path: ['clock'] },
    entries: [{ node: 'clock', source_path: ['clock'] }] }],
  nodes: [
    { id: 'clock', source_path: ['clock'], task: 'main' },
    { id: 'pilot__beat', source_path: ['pilot', 'beat'], task: 'main', emission: order, dispatch: [
      makeEdge('first', 1), makeEdge('second', 2),
      { ...makeEdge('outside', 3), to_path: ['different', 'outside'] },
      { from_port: 'tick', to_node: 'logic', to_path: ['pilot', 'logic'], to_port: 'tick', kind: 'trigger', ordinal: 1 },
    ] },
    { id: 'other__beat', source_path: ['other', 'beat'], task: 'main', emission: { kind: 'unknown' } },
  ],
};

test('时序跟随真实实例路径；只在可唯一映射的选中节点连线上显示同出口派发序', () => {
  const nodes = timingForView(timing, [{ nodeId: 'pilot' }]);
  expect(nodes.get('beat').id).toBe('pilot__beat');
  expect(timingForView(timing, [{ nodeId: 'other' }]).get('beat').emission.kind).toBe('unknown');
  expect(timingForView(timing, null).size).toBe(0);
  expect(timingEdgeIndex(nodes, 'beat').size).toBe(2);
  expect(timingEdgeIndex(nodes, 'beat').get(JSON.stringify(['beat', 'out', 'second', 'in'])).ordinal).toBe(2);
  expect(timingEdgeIndex(nodes, 'other').size).toBe(0);
  expect(timingEdgeIndex(nodes).size).toBe(3);
  expect(timingEdgeIndex(nodes).get(JSON.stringify(['beat','tick','logic','tick'])).ordinal).toBe(1);
});

test('发口号、派发序和时钟身份分开展示；未知不猜先后或同步', () => {
  const source = timingForView(timing, []).get('clock');
  const beat = timingForView(timing, [{ nodeId: 'pilot' }]).get('beat');
  expect(renderToStaticMarkup(<SourceTiming node={source} />)).toContain('48000 Hz · 每拍 32 帧');
  expect(renderToStaticMarkup(<EmitOrder node={beat} port="tick" />)).toContain('发 2');
  expect(renderToStaticMarkup(<EmitOrder node={{ emission: { kind: 'unknown' } }} port="tick" />)).toBe('');
  const audit = renderToStaticMarkup(<GraphTiming timing={timing} node={beat} />);
  expect(audit).toContain('out → tick');
  expect(audit).toContain('未标注时钟域');
  expect(audit).toContain('纯触发');
  expect(audit).toContain('采样率相同不等于共用时钟');
});


test('编译角色按当前实例显示，分频本身不是子 Task', () => {
  const base = { taskInfo: { sample_rate: 48000, tick_frames: 32 } };
  const markup = (node) => renderToStaticMarkup(<SourceTiming node={{ ...base, ...node }} />);
  expect(markup({ source_role: 'drive_root', isSource: true })).toContain('驱动根 · 48000 Hz');
  expect(markup({ source_role: 'task_entry', isSource: true, taskInfo: { activation: { kind: 'manual_task_entry' } } })).toContain('子 Task 入口 · 未绑定');
  expect(markup({ source_role: 'data_only' })).toContain('仅供数');
  const divider = markup({ clockNode: { role: 'divider', divider: { every: 8, phase: 0 } } });
  expect(divider).toContain('分频 · ÷8');
  expect(divider).not.toContain('Task 入口');
});
