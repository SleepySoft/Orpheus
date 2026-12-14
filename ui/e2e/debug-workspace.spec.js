const { test, expect } = require('@playwright/test');

// 仅在专用的本机测试根运行。预置唯一的 DebugSuite/Harness 工程（win，单 Task，
// 48 kHz，32 帧，双声道 device_in src → gain gain → device_out out）。
// ORPHEUS_DEBUG_E2E=1，调试 API、构建器和宿主均真实；禁止枚举与启动物理设备。
test('合成输入：断点、原栈单步、缓存续拍、历史与新段', async ({ page, baseURL }) => {
  test.skip(process.env.ORPHEUS_DEBUG_E2E !== '1', '需要独立的本机调试夹具');
  test.setTimeout(210000);
  expect(new URL(baseURL).hostname).toBe('127.0.0.1');
  const errors = [];
  const commands = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await page.route('**/api/devices', (route) => route.abort());
  await page.route('**/api/projects/**', (route) => {
    const q = route.request();
    const path = new URL(q.url()).pathname;
    if (/\/(rt\/start|run|run_generated)$/.test(path)
        || (path.endsWith('/debug/open') && q.postDataJSON().source !== 'synthetic')) {
      errors.push('拒绝设备操作 ' + path);
      return route.abort();
    }
    if (path.endsWith('/debug/command')) commands.push(q.postDataJSON());
    return route.continue();
  });
  await page.setViewportSize({ width: 1280, height: 850 });
  await page.goto('/');
  await expect(page.getByLabel('当前工程', { exact: true })).toHaveValue('DebugSuite/Harness');
  await page.getByRole('button', { name: '构建与运行' }).click();
  await page.getByRole('button', { name: '音频调试工作台', exact: true }).click();
  const panel = page.getByRole('dialog', { name: '音频调试工作台' });
  const btn = (name) => panel.getByRole('button', { name, exact: true });
  const point = panel.getByRole('region', { name: '调试快照' });
  const state = panel.getByRole('region', { name: '运行状态' });
  await expect(btn('调试原输入')).toBeEnabled();
  await expect(btn('建立合成调试会话')).toBeHidden();
  await panel.getByText('使用测试输入', { exact: true }).click();
  await btn('建立合成调试会话').click();
  await expect(state).toContainText('就绪', { timeout: 180000 });
  await btn('高级调试').click();
  await panel.getByLabel('运行实例').selectOption('gain');
  await panel.getByLabel('观察端口').selectOption('out');
  await btn('应用观察').click();
  await btn('设置断点').click();
  await btn('启动合成调试').click();
  await expect(point).toContainText('PUBLISH gain:out');
  await expect(state).toContainText('下一源帧 32');
  await expect(state).toContainText('未连接声卡');
  await expect(point).toContainText('事件样本');
  await btn('读取录波').click();
  await expect(panel.getByRole('region', { name: '输入录波' })).toContainText('帧 0 · -0.5');
  await btn('上一事件').click();
  await expect(btn('逐拍')).toBeDisabled();
  await btn('回到执行点').click();
  await btn('进入').click();
  await expect(point).toContainText('ENTER out:in');
  await btn('跳出').click();
  await expect(point).toContainText('RESUME gain');
  await btn('越过').click();
  await expect(point).toContainText('RETURN gain');
  await btn('逐拍').click();
  await expect(point).toContainText('TICK_END');
  await expect(btn('下一次发布')).toBeDisabled();
  await btn('逐拍').click();
  await expect(state).toContainText('下一源帧 64');
  await expect(point).toContainText('PUBLISH gain:out');
  await btn('继续调试').click();
  await expect(state).toContainText('下一源帧 96');
  await btn('回到现场').click();
  await expect(state).toContainText('运行段 2');
  await expect(state).toContainText('下一源帧 32');
  await expect(point).toContainText('PUBLISH gain:out');
  await expect(panel.getByLabel('运行实例')).toHaveValue('gain');
  await panel.getByLabel('查看录段').selectOption('previous');
  await btn('读取录波').click();
  await expect(panel.getByRole('region', { name: '输入录波' })).toContainText('帧 0 · -0.5');
  expect(commands[commands.length - 1]).toMatchObject({ run_id: 2, capture_run_id: 1, op: 'history' });
  // 不重开会话，在运行中切换到另一个实例，并检查“下一次发布”没有跨拍。
  await btn('清除断点').click();
  await btn('回到现场').click();
  await expect(state).toContainText('运行段 3');
  await expect(state).toContainText('运行中');
  await panel.getByLabel('运行实例').selectOption('src');
  await panel.getByLabel('观察端口').selectOption('out');
  await btn('应用观察').click();
  await expect(panel).toContainText('观察：src:out');
  // 已下发不代表当前拍已采样，等下一 TICK_BEGIN 确认观察代次后再停。
  await expect(state).toContainText('观察代次 2');
  await btn('设置断点').click();
  await expect(state).toContainText('已暂停');
  await expect(point).toContainText('PUBLISH src:out');
  await expect(point).toContainText('事件样本');
  const tick = await point.getByText(/^拍 \d+ · 帧/).innerText();
  await btn('下一次发布').click();
  await expect(point).toContainText('PUBLISH gain:out');
  await expect(point).toContainText(tick);
  await btn('清除断点').click();
  await btn('回到现场').click();
  await expect(state).toContainText('运行段 4');
  await btn('暂停执行').click();
  await expect(state).toContainText('已暂停');
  await btn('停止调试').click();
  await expect(state).toContainText('已停止');
  await btn('退出调试').click();
  await expect(panel).toHaveCount(0);
  const actions = commands.filter((c) => c.op !== 'snapshot');
  expect(actions.map((c) => c.op)).toEqual([
    'watch', 'breakpoint', 'start', 'history', 'step_into', 'step_out', 'step_over',
    'step_tick', 'step_tick', 'continue', 'return_live', 'history',
    'breakpoint', 'return_live', 'watch', 'breakpoint', 'step_delivery',
    'breakpoint', 'return_live', 'pause', 'stop',
  ]);
  expect(new Set(actions.map((c) => c.command_id)).size).toBe(actions.length);
  expect(errors).toEqual([]);
});
