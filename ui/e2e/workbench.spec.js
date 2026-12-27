const { test, expect } = require('./editor-test');

test('工作台按根拍回放实际执行的两级任务', async ({ page, request }) => {
  test.setTimeout(240000);
  const name = 'e2e_workbench_' + Date.now();
  const created = await request.post('/api/projects', { data: { name, from_example: '18_task_release' } });
  expect(created.ok(), await created.text()).toBeTruthy();
  try {
    await page.route('**/api/projects', route => route.fulfill({ json: [{ name }] }));
    await page.goto('/');
    await expect(page.locator('.mp-toggle')).toBeVisible({ timeout: 60000 });
    await page.getByRole('button', { name: '构建与运行', exact: true }).click();
    await page.getByRole('button', { name: '模型工作台', exact: true }).click();
    const dialog = page.locator('.observation-dialog');
    await expect(dialog.locator('.bench-intro')).toBeVisible({ timeout: 60000 });
    await dialog.getByRole('button', { name: '运行并记录', exact: true }).click();
    await expect(dialog.locator('.bench-replay')).toBeVisible({ timeout: 120000 });
    await expect(dialog.getByText('engine:B · 执行 8 次')).toBeVisible();
    await expect(dialog.getByText('engine:C · 执行 2 次')).toBeVisible();
    await dialog.getByRole('button', { name: '第 7 拍', exact: true }).last().click();
    await expect(dialog.getByText('根拍 7 / 15')).toBeVisible();

    // 移除每拍都有值的任务轨。每六拍采样，末次记录在第 12 拍，仍应能走到第 15 拍。
    const remove = dialog.getByRole('button', { name: '移除', exact: true });
    await remove.first().click();
    await remove.first().click();
    await dialog.getByRole('button', { name: '加入 engine__work:a_default', exact: true }).click();
    await dialog.locator('.observation-selected input[type=number]').fill('6');
    await dialog.getByRole('button', { name: '运行并记录', exact: true }).click();
    await expect(dialog.getByText('根拍 15 / 15')).toBeVisible({ timeout: 120000 });
    await expect(dialog.locator('.bench-row')).toContainText('无采样');
    await expect(dialog.locator('.bench-row')).toContainText('快照 · 3 拍');
  } finally {
    await request.delete('/api/projects/' + name);
  }
});
