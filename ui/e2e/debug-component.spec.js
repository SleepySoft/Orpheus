const { test, expect } = require('@playwright/test');

test('单组件调试用临时图和原参数，退出后原工程未改变', async ({ page }) => {
  test.skip(process.env.ORPHEUS_DEBUG_E2E !== '1', '需要 DebugSuite/Harness 合成测试夹具');
  test.setTimeout(210000);
  const writes = [];
  await page.route('**/api/devices', (route) => route.abort());
  await page.route('**/api/projects/**', (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (['PUT', 'PATCH', 'DELETE'].includes(request.method()) || /\/(run|rt\/start)$/.test(path)
      || (path.endsWith('/debug/open') && request.postDataJSON().source !== 'graph')) {
      writes.push(path);
      return route.abort();
    }
    return route.continue();
  });
  await page.goto('/');
  await page.getByLabel('当前工程', { exact: true }).selectOption('DebugSuite/Harness');
  const node = (id) => page.locator(`.react-flow__node[data-id="${id}"]`);
  const panel = page.getByRole('dialog', { name: '音频调试工作台' });
  const btn = (label) => panel.getByRole('button', { name: label, exact: true });
  await node('gain').click();
  await page.getByRole('button', { name: '构建与运行' }).click();
  await page.getByRole('button', { name: '单组件调试', exact: true }).click();
  await expect(node('gain')).toHaveCount(0);
  await expect(node('test_input')).toContainText('正弦测试输入');
  await expect(node('test_output')).toContainText('观测终点');
  const subject = node('component_under_test');
  await expect(subject).toBeVisible();
  const opened = page.waitForResponse((response) => response.url().endsWith('/debug/open') && response.ok());
  await btn('建立单组件调试会话').click();
  const ready = await (await opened).json();
  expect(ready.component_node).toBe('gain');
  expect(ready.nodes.find((item) => item.id === 'test_input').component).toBe('orpheus.builtin.signal_gen');
  expect(ready.nodes.find((item) => item.id === 'test_output').component).toBe('orpheus.builtin.null_sink');
  expect(ready.breakpoint).toMatchObject({ node: 'component_under_test', kind: 'ENTER' });
  await btn('启动原输入调试').click();
  await expect(subject).toHaveClass(/dbg-stop-node/);
  const input = panel.getByRole('region', { name: '输入' });
  const output = panel.getByRole('region', { name: '输出' });
  await expect(input.getByRole('img')).toHaveCount(2);
  await expect(output.getByRole('img')).toHaveCount(0);
  await btn('下一处音频结果').click();
  await expect(output.getByRole('img')).toHaveCount(2);
  await btn('停止调试').click();
  await btn('退出调试').click();
  await expect(panel).toHaveCount(0);
  await expect(node('gain')).toBeVisible();
  await expect(node('component_under_test')).toHaveCount(0);
  expect(writes).toEqual([]);
});
