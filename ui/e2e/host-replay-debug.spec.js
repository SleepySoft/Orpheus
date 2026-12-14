const { test, expect } = require('@playwright/test');

// 仅限显式指定的临时根：含 DebugSuite/Harness 夹具、13 号示例、真实 API 和调试宿主。
// 从编辑器导入示例，测试工程只创建在该根内；不枚举设备，不允许普通运行或真实采集。
test('双路宿主：从示例进入调试，验证同拍输入、17 帧延迟和有界段末', async ({ page, baseURL }) => {
  test.skip(process.env.ORPHEUS_HOST_REPLAY_E2E !== '1', '需要独立临时根与宿主调试示例');
  test.setTimeout(210000);
  page.setDefaultTimeout(10000);
  expect(new URL(baseURL).hostname).toBe('127.0.0.1');
  const demo = '13_host_replay_debug';
  const name = 'HostReplayCheck/Run' + Date.now();
  const errors = [];
  const opens = [];
  const commands = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await page.route('**/api/devices', (route) => route.abort());
  await page.route('**/api/projects**', (route) => {
    const q = route.request();
    const path = new URL(q.url()).pathname;
    if (/\/(rt\/start|run|run_generated)$/.test(path) ||
        (path.endsWith('/debug/open') && q.postDataJSON().source !== 'host_replay')) {
      errors.push('拒绝设备操作 ' + path);
      return route.abort();
    }
    if (path.endsWith('/debug/open')) opens.push(q.postDataJSON());
    if (path.endsWith('/debug/command')) commands.push(q.postDataJSON());
    return route.continue();
  });
  await page.goto('/');
  await expect(page.getByLabel('当前工程', { exact: true })).toHaveValue('DebugSuite/Harness');
  await page.getByRole('button', { name: '工程', exact: true }).click();
  page.once('dialog', (d) => d.type() === 'prompt' && d.defaultValue() === demo ? d.accept(name) : d.dismiss());
  await page.getByLabel('导入示例', { exact: true }).selectOption(demo);
  await expect(page.getByLabel('当前工程', { exact: true })).toHaveValue(name);
  await page.getByRole('button', { name: '构建与运行' }).click();
  await page.getByRole('button', { name: '音频调试工作台', exact: true }).click();
  const panel = page.getByRole('dialog', { name: '音频调试工作台' });
  const btn = (label) => panel.getByRole('button', { name: label, exact: true });
  const point = panel.getByRole('region', { name: '调试快照' });
  const state = panel.getByRole('region', { name: '运行状态' });
  const timeline = panel.getByRole('region', { name: '调用与交付记录' });
  const inputs = panel.getByRole('region', { name: '输入录波' });
  const entry = point.getByRole('region', { name: '调用输入' });
  const output = point.getByRole('region', { name: '本次输出' });
  const internal = point.getByRole('region', { name: '内部状态' });
  await expect(btn('调试原输入')).toBeDisabled();
  await expect(panel.getByText('当前任务时钟入口没有原输入调试适配器')).toBeVisible();
  await expect(btn('建立双路合成演示')).toBeHidden();
  await panel.getByText('使用测试输入', { exact: true }).click();
  expect(opens).toHaveLength(0);
  await btn('建立双路合成演示').click();
  await expect(state).toContainText('就绪', { timeout: 180000 });
  await btn('高级调试').click();
  expect(opens).toEqual([{ source: 'host_replay', capture_seconds: 1 }]);
  await expect(state).toContainText('未连接声卡');
  await expect(state).toContainText('待提交 1500 个完整块');
  await expect(state).toContainText('vehicle（2 路） + audio_in（30 路）');
  await expect(btn('回到现场')).toHaveCount(0);
  await expect(panel.getByLabel('运行实例')).toHaveValue('select_ch0');
  await expect(panel.getByLabel('观察端口')).toHaveValue('out');
  await btn('观察全部').click();
  await btn('设置断点').click();
  await btn('启动宿主调试').click();
  await expect(point).toContainText('PUBLISH select_ch0:out');
  await expect(state).toContainText('下一源帧 32');
  await expect(point).toContainText('帧 0 · -0.4667969');
  const eventAt = (node, frame) => timeline.getByRole('button')
    .filter({ hasText: node + ':out' }).filter({ hasText: '发布' })
    .filter({ has: page.locator('span:last-child', { hasText: new RegExp('^' + frame + '$') }) });
  for (const node of ['vehicle', 'audio_in']) await expect(eventAt(node, 0)).toHaveCount(1);
  await eventAt('audio_in', 0).click();
  await expect(entry).toContainText('tick');
  await expect(entry).toContainText('不含样本');
  await expect(entry).toContainText('宿主供数');
  await expect(entry).toContainText('30 路 × 32 帧');
  await expect(entry).toContainText('帧 0 · -0.4667969');
  await expect(output).toContainText('整块');
  await eventAt('vehicle', 0).click();
  await expect(point).toContainText('帧 0 · -0.5');
  await btn('回到执行点').click();
  await btn('下一次发布').click();
  await expect(point).toContainText('PUBLISH delay_program:out');
  const cursor = point.getByRole('slider', { name: '事件样本游标', exact: true });
  await expect(cursor).toBeVisible();
  await cursor.press('Home');
  for (let i = 0; i < 16; ++i) await cursor.press('ArrowRight');
  await expect(point).toContainText('帧 16 · 0');
  await cursor.press('ArrowRight');
  await expect(output).toContainText('帧 17 · -0.4667969');
  await expect(internal).toContainText('0 → 32');
  await btn('清除断点').click();
  await btn('逐拍').click();
  await expect(point).toContainText('TICK_END');
  await btn('逐拍').click();
  await expect(state).toContainText('下一源帧 64');
  await expect(point).toContainText('TICK_END');
  for (const node of ['vehicle', 'audio_in']) await expect(eventAt(node, 32)).toHaveCount(1);
  await eventAt('delay_program', 32).click();
  await cursor.press('Home');
  await expect(output).toContainText('帧 32 · -0.4521484');
  await expect(internal).toContainText('32 → 64');
  await eventAt('delay_program', 0).click();
  await expect(internal).toContainText('0 → 32');
  await expect(internal).not.toContainText('32 → 64');
  await expect(output).toContainText('帧 0 · 0');
  await btn('回到执行点').click();
  await btn('继续调试').click();
  await expect(state).toContainText('合成记录已读完');
  await expect(state).toContainText('下一源帧 48000');
  await expect(btn('逐拍')).toBeDisabled();
  await expect(btn('继续调试')).toBeDisabled();
  await btn('读取录波').click();
  await expect(inputs).toContainText('帧 0 · -0.5');
  await inputs.getByLabel('历史输入声道').selectOption({ label: '声道 3 · audio_in 第 1 路' });
  await expect(inputs).toContainText('帧 0 · -0.4667969');
  await btn('停止调试').click();
  await expect(state).toContainText('已停止');
  await btn('退出调试').click();
  await expect(panel).toHaveCount(0);
  expect(commands.filter((c) => c.op !== 'snapshot').map((c) => c.op)).toEqual([
    'watch', 'breakpoint', 'start', 'step_delivery', 'breakpoint',
    'step_tick', 'step_tick', 'continue', 'history', 'stop',
  ]);
  expect(errors).toEqual([]);
});
