import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import * as api from './api';
import useClockTimingPreview from './useClockTimingPreview';

jest.mock('./api', () => ({ getProjectTiming: jest.fn(), errorDetail: (error) => error.message }));

const a = { name: 'A', revision: '"a1"' };
const b = { name: 'B', revision: '"b1"' };
function Preview(props) {
  const { timing, error, refresh } = useClockTimingPreview(props);
  return <><span>{timing?.label || error || 'loading'}</span><button onClick={refresh}>Retry</button></>;
}

let root, el;
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  api.getProjectTiming.mockReset();
  el = document.createElement('div');
  root = createRoot(el);
});
afterEach(() => {
  act(() => root.unmount());
  delete global.IS_REACT_ACT_ENVIRONMENT;
});
const render = (props) => act(async () => root.render(<Preview open project="A" snapshot={a} draftKey={null} {...props} />));

test('已核对的版本关闭重开直接复用，变化后不能沿用', async () => {
  api.getProjectTiming.mockResolvedValueOnce({ project_revision: a.revision, label: 'saved' });
  await render();
  expect(el.querySelector('span').textContent).toBe('saved');
  await render({ open: false });
  await render({});
  expect(api.getProjectTiming).toHaveBeenCalledTimes(1);

  api.getProjectTiming.mockResolvedValueOnce({ label: 'draft' });
  await render({ draftKey: '{"graph":{}}' });
  expect(el.querySelector('span').textContent).toBe('draft');
  expect(api.getProjectTiming.mock.calls[1]).toEqual(['A', {
    document: { graph: {} }, signal: expect.anything(),
  }]);
});

test('切项目会作废前一请求；服务器返回错误版本不会成为有效缓存', async () => {
  let finishA;
  api.getProjectTiming.mockImplementationOnce(() => new Promise((resolve) => { finishA = resolve; }));
  api.getProjectTiming.mockResolvedValueOnce({ project_revision: '"b2"', label: 'stale B' });
  await render();
  const signal = api.getProjectTiming.mock.calls[0][1].signal;
  await render({ project: 'B', snapshot: b });
  expect(signal.aborted).toBe(true);
  await act(async () => finishA({ project_revision: a.revision, label: 'old A' }));
  expect(el.querySelector('span').textContent).toContain('磁盘版本已变化');

  api.getProjectTiming.mockResolvedValueOnce({ project_revision: b.revision, label: 'new B' });
  await act(async () => el.querySelector('button').click());
  expect(el.querySelector('span').textContent).toBe('new B');
});

test('关闭错误视图再打开会自动重试，不缓存失败', async () => {
  api.getProjectTiming.mockRejectedValueOnce(new Error('temporary'));
  await render();
  expect(el.querySelector('span').textContent).toBe('temporary');
  await render({ open: false });
  api.getProjectTiming.mockResolvedValueOnce({ project_revision: a.revision, label: 'recovered' });
  await render();
  expect(el.querySelector('span').textContent).toBe('recovered');
  expect(api.getProjectTiming).toHaveBeenCalledTimes(2);
});

test('同一工程在模型定义和环境间切换时重新请求对应的时序', async () => {
  for (const modelId of ['demo.one', 'demo.two', null]) {
    api.getProjectTiming.mockResolvedValueOnce({ label: modelId || 'env' });
    await render({ modelId });
    expect(el.querySelector('span').textContent).toBe(modelId || 'env');
    expect(api.getProjectTiming.mock.calls.at(-1)[1].modelId || null).toBe(modelId);
  }
});
