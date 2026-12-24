import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import OrpheusNode from './OrpheusNode';

jest.mock('reactflow', () => ({
  Handle: () => null,
  NodeResizer: () => null,
  Position: { Left: 'left', Right: 'right', Top: 'top' },
  useUpdateNodeInternals: () => jest.fn(),
}));

test('纯驱动节点显示声明的整数帧拍长，旧配置仍显示频率', () => {
  const source = { label: '驱动源', component: 'orpheus.builtin.task_source', flowMode: 'task_sequence' };
  const render = (params) => renderToStaticMarkup(<OrpheusNode id="clock" data={{ ...source, params }} />);
  expect(render({ period_frames: 2048, frequency_hz: 100 })).toContain('纯触发 · 2048 帧/拍');
  expect(render({ period_frames: 2048, frequency_hz: 100 })).not.toContain('纯触发 · 100 Hz');
  expect(render({ period_frames: 0, frequency_hz: 25 })).toContain('纯触发 · 25 Hz');
});
