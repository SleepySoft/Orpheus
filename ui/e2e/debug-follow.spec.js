const { test, expect } = require('@playwright/test');

test('同一份原生发布波形出现在上下游，默认两路、展开 30 路且不移动停点', async ({ page }) => {
  test.skip(process.env.ORPHEUS_BLOCK_E2E !== '1', '需要专用合成输入工程');
  test.setTimeout(280000);
  const requests = [];
  await page.route('**/api/devices', (route) => route.abort());
  await page.route('**/api/projects/**', (route) => {
    const request = route.request();
    if (request.url().endsWith('/debug/open') && request.postDataJSON().source !== 'host_replay') return route.abort();
    if (request.url().endsWith('/debug/command')) requests.push(request.postDataJSON());
    return route.continue();
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await page.getByLabel('当前工程', { exact: true }).selectOption('HostReplayDemo');
  const panel = page.getByRole('dialog', { name: '音频调试工作台' });
  const btn = (name) => panel.getByRole('button', { name, exact: true });
  const node = (id) => page.locator(`.react-flow__node[data-id="${id}"]`);
  const input = panel.getByRole('region', { name: '输入' });
  const output = panel.getByRole('region', { name: '输出' });
  await page.getByRole('button', { name: '构建与运行' }).click();
  await page.getByRole('button', { name: '音频调试工作台', exact: true }).click();
  await panel.getByText('使用测试输入', { exact: true }).click();
  await btn('用合成宿主输入调试').click();
  await expect(btn('启动宿主调试')).toBeVisible({ timeout: 180000 });
  await panel.getByText('停点设置', { exact: true }).click();
  const phases = panel.getByRole('group', { name: '节点断点' });
  await phases.getByLabel('绑定后／处理前').check();
  await phases.getByLabel('输出发布').uncheck();
  await page.getByRole('group', { name: 'select_ch0 的调试栏' })
    .getByRole('button', { name: '设置断点：select_ch0' }).click();
  await expect(node('select_ch0')).toHaveClass(/dbg-break-node/);
  const start = page.waitForResponse((response) =>
    response.url().endsWith('/debug/command') && response.request().postDataJSON().op === 'start');
  await btn('启动宿主调试').click();
  expect((await (await start).json()).ok).toBe(true);
  await expect(node('select_ch0')).toHaveClass(/dbg-stop-node/);
  const stop = panel.getByRole('status', { name: '当前停点' });
  await expect(stop).toHaveText('停点：select_ch0 · 入口 a');
  const status = await page.waitForResponse((response) => response.url().includes('/debug/status') && response.ok());
  const current = (await status.json()).current;
  expect(current.node).toBe('select_ch0');
  expect(current.inspection.inputs).toEqual(expect.arrayContaining([expect.objectContaining({
    port: 'a', signal_kind: 'audio', source: 'delivery',
  })]));
  expect(current.inspection.state).toEqual({});
  const count = requests.filter((q) => q.op !== 'snapshot').length;
  await node('select_ch0').click();
  await expect(input).toContainText('audio_in:out');
  await expect(input.getByRole('img')).toHaveCount(2);
  const firstWave = input.getByRole('img', { name: '声道 1 波形' });
  await expect(firstWave).toHaveCSS('height', '148px');
  await expect(firstWave.getByText('PCM（线性）', { exact: true })).toBeVisible();
  await btn('dBFS 电平').click();
  await expect(firstWave.getByText('幅值（dBFS）', { exact: true })).toBeVisible();
  await btn('线性波形').click();
  await expect(firstWave.getByText('采样点', { exact: true })).toBeVisible();
  await expect(firstWave.locator('g.dbg-ticks[text-anchor="middle"]').getByText('1', { exact: true })).toBeVisible();
  await expect(firstWave.getByText('32', { exact: true })).toBeVisible();
  await expect(output).toContainText('本拍无发布记录');
  await btn('显示全部声道').click();
  await expect(input.getByRole('img')).toHaveCount(30);
  const channel30 = await input.getByRole('img', { name: '声道 30 波形' }).locator('.dbg-signal').getAttribute('d');
  expect(channel30.match(/[ML]/g)).toHaveLength(32);
  await node('audio_in').click();
  await expect(output.getByRole('img')).toHaveCount(2);
  await btn('显示全部声道').click();
  await expect(output.getByRole('img', { name: '声道 30 波形' }).locator('.dbg-signal')).toHaveAttribute('d', channel30);
  const snapshots = requests.filter((q) => q.op === 'snapshot');
  expect(snapshots).toHaveLength(1);
  expect(snapshots[0]).toMatchObject({ node: 'audio_in', direction: 'output' });
  expect(requests.filter((q) => q.op !== 'snapshot')).toHaveLength(count);
  await expect(node('select_ch0')).toHaveClass(/dbg-stop-node/);
  await expect(stop).toHaveText('停点：select_ch0 · 入口 a');
  await node('select_ch0').click();
  await btn('下一停点').click();
  await expect(stop).toHaveText('停点：select_ch0 · 输出 out');
  await expect(output.getByRole('img')).toHaveCount(1);
  for (const name of ['内部状态', '调用与交付记录', '实例与断点', '输入录波']) {
    await expect(panel.getByRole('region', { name, exact: true })).toHaveCount(0);
  }
  await btn('停止调试').click();
  await btn('退出调试').click();
  await expect(panel).toHaveCount(0);
});
