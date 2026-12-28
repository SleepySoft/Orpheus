import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import ProjectTree from './ProjectTree';

test('节点页可按组件名称搜索并保留实例定位路径', () => {
  const container = document.createElement('div');
  const root = createRoot(container);
  global.IS_REACT_ACT_ENVIRONMENT = true;
  const path = [{ viewKey: 'sub:demo.model' }];
  const locate = jest.fn();
  try {
    act(() => root.render(<ProjectTree page={{ name: 'Demo model' }} activeView="sub:demo.model" activePath={path}
      views={{ 'sub:demo.model': { nodes: [
        { id: 'volume', selected: true, data: { label: '前级', component: 'gain' } },
        { id: 'tick', data: { component: 'sub:clock' } },
      ] } }} catalogById={{ gain: { name: '增益' } }} subsMeta={[{ id: 'clock', name: '时钟' }]}
      onLocate={locate} />));
    expect(container.querySelectorAll('button')).toHaveLength(2);
    const input = container.querySelector('input');
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, '增益');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(container.querySelectorAll('button')).toHaveLength(1);
    expect(container.textContent).toContain('前级');
    act(() => container.querySelector('button[aria-pressed=true]').click());
    expect(locate).toHaveBeenCalledWith('sub:demo.model', 'volume', path);
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, '时钟');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(container.querySelectorAll('button')).toHaveLength(1);
    expect(container.textContent).toContain('时钟');
    act(() => container.querySelector('button').click());
    expect(locate).toHaveBeenLastCalledWith('sub:demo.model', 'tick', path);
  } finally {
    act(() => root.unmount());
    delete global.IS_REACT_ACT_ENVIRONMENT;
  }
});
