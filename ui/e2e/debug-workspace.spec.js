const { test, expect } = require('@playwright/test');

test('默认声卡图可选独立合成测试，图上点选查看增益前后的波形', async ({ page }) => {
  test.skip(process.env.ORPHEUS_DEBUG_E2E !== '1', '需要 DebugSuite/Harness 合成测试夹具');
  test.setTimeout(210000);
  const opens = [];
  await page.route('**/api/devices', (route) => route.abort());
  await page.route('**/api/projects/**', (route) => {
    if (!route.request().url().endsWith('/debug/open')) return route.continue();
    const data = route.request().postDataJSON();
    opens.push(data);
    return data.source === 'synthetic' ? route.continue() : route.abort();
  });
  await page.goto('/');
  await page.getByLabel('当前工程', { exact: true }).selectOption('DebugSuite/Harness');
  await page.getByRole('button', { name: '构建与运行' }).click();
  await page.getByRole('button', { name: '音频调试工作台', exact: true }).click();
  const panel = page.getByRole('dialog', { name: '音频调试工作台' });
  const btn = (name) => panel.getByRole('button', { name, exact: true });
  await expect(btn('调试原输入')).toBeEnabled();
  await panel.getByText('使用测试输入', { exact: true }).click();
  await btn('建立合成调试会话').click();
  await expect(btn('启动合成调试')).toBeVisible({ timeout: 180000 });
  expect(opens).toEqual([{ source: 'synthetic', capture_seconds: 10, waveforms_only: true }]);
  const gain = page.locator('.react-flow__node[data-id="gain"]');
  await gain.getByRole('button', { name: '设置入口断点：gain' }).click();
  await expect(gain).toHaveClass(/dbg-break-node/);
  await btn('启动合成调试').click();
  await expect(gain).toHaveClass(/dbg-stop-node/);
  await gain.click();
  await expect(panel.getByRole('region', { name: '输入' }).getByRole('img')).toHaveCount(2);
  await btn('下一处音频结果').click();
  await expect(panel.getByRole('region', { name: '输出' }).getByRole('img')).toHaveCount(2);
  await btn('下一处音频结果').click();
  await expect(panel.getByRole('status', { name: '当前停点' })).toHaveText('停点：out · 调用完成');
  await btn('停止调试').click();
  await btn('退出调试').click();
  await expect(panel).toHaveCount(0);
});
