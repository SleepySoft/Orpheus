const { test, expect } = require('@playwright/test');

test('显式接入的正弦源由原图逐块生成，跨块保留相位且不录波', async ({ page }) => {
  test.skip(process.env.ORPHEUS_DEBUG_E2E !== '1', '需要 GraphSine/Harness 正弦源工程');
  test.setTimeout(210000);
  const opens = [];
  await page.route('**/api/devices', (route) => route.abort());
  await page.route('**/api/projects/**', (route) => {
    if (!route.request().url().endsWith('/debug/open')) return route.continue();
    const data = route.request().postDataJSON();
    opens.push(data);
    return data.source === 'graph' ? route.continue() : route.abort();
  });
  await page.goto('/');
  await page.getByLabel('当前工程', { exact: true }).selectOption('GraphSine/Harness');
  await page.getByRole('button', { name: '构建与运行' }).click();
  await page.getByRole('button', { name: '音频调试工作台', exact: true }).click();
  const panel = page.getByRole('dialog', { name: '音频调试工作台' });
  const btn = (label) => panel.getByRole('button', { name: label, exact: true });
  const block = panel.getByLabel('当前音频块');
  const stop = panel.getByRole('status', { name: '当前停点' });
  const statusAt = async (predicate) => (await page.waitForResponse(async (response) =>
    response.url().includes('/debug/status') && response.ok() && predicate(await response.json()))).json();
  const sineAt = (frame) => statusAt((s) => s.paused && s.current.kind === 'PUBLISH'
    && s.current.node === 'oscillator' && s.current.frame_index === frame);
  await btn('调试原输入').click();
  await expect(btn('启动原输入调试')).toBeVisible({ timeout: 180000 });
  expect(opens).toEqual([{ source: 'graph', waveforms_only: true }]);
  await btn('启动原输入调试').click();
  await expect(stop).toContainText('拍首');
  const firstResult = sineAt(0);
  await btn('下一处音频结果').click();
  const first = await firstResult;
  expect(first).not.toHaveProperty('capture');
  expect(first.current.inspection.outputs[0].samples[0]).toBe(0);
  expect(first.current.inspection.outputs[0].samples[1]).toBeCloseTo(0.5 * Math.sin(2 * Math.PI * 750 / 48000), 5);
  const held = await sineAt(0);
  expect(held.pause_id).toBe(first.pause_id);
  expect(held.next_source_frame).toBe(32);
  await btn('下一处音频结果').click();
  await expect(stop).toHaveText('停点：gain · 输出 out');
  await btn('下一处音频结果').click();
  await expect(stop).toHaveText('停点：sink · 调用完成');
  const nextResult = sineAt(32);
  await btn('下一处音频结果').click();
  const next = await nextResult;
  await expect(block).toHaveText('第 2 块');
  expect(next.current.inspection.outputs[0].samples[0]).toBeCloseTo(0.5 * Math.sin(2 * Math.PI * 750 * 32 / 48000), 5);
  expect(next.current.inspection.outputs[0].samples[1]).toBeCloseTo(0.5 * Math.sin(2 * Math.PI * 750 * 33 / 48000), 5);
  expect(next.next_source_frame).toBe(64);
  await btn('继续调试').click();
  await expect(panel.getByText('段末 · 已无下一块')).toBeVisible();
  await expect(btn('回到现场')).toHaveCount(0);
  await btn('停止调试').click();
  await btn('退出调试').click();
  await expect(panel).toHaveCount(0);
});
