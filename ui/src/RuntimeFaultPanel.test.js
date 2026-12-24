import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import RuntimeFaultPanel from './RuntimeFaultPanel';

test('停止后最终读取失败保留记录并显示不完整提示', () => {
  const html=renderToStaticMarkup(<RuntimeFaultPanel supported ready connected={false} startFailed finalComplete={false}
    finalError="端点不支持边界停止" faults={[{index:0,node:'gain',flags:1,count:1}]} />);
  expect(html).toContain('最终记录不完整');
  expect(html).toContain('离线记录');
  expect(html.indexOf('最终记录不完整')).toBeLessThan(html.indexOf('启动失败'));
  expect(html).toContain('gain');
  expect(html).not.toContain('请求清除');
});

test('未获得快照时不显示零错误，读取失败保留已有故障', () => {
  const loading = renderToStaticMarkup(<RuntimeFaultPanel supported ready={false} />);
  expect(loading).toContain('正在读取');
  expect(loading).not.toContain('0 个实例');
  const fault = {index:0,node:'播放器__增益',flags:0x80000000,last_flags:0x80000000,code:-5,count:3,frame_index:128};
  const html=renderToStaticMarkup(<RuntimeFaultPanel supported ready error="连接超时" faults={[fault]} onClear={() => {}} />);
  expect(html).toContain('播放器__增益');
  expect(html).toContain('0x80000000');
  expect(html).toContain('连接超时');
  expect(html).toContain('请求清除');
});
test('恢复后保留历史；只读会话不提供清除按钮', () => {
  const fault={index:0,node:'gain',flags:0,last_flags:1,code:0,count:1,frame_index:0};
  const html=renderToStaticMarkup(<RuntimeFaultPanel supported ready faults={[fault]} />);
  expect(html).toContain('历史错误');
  expect(html).toContain('0x00000001');
  expect(html).not.toContain('<button');
});
