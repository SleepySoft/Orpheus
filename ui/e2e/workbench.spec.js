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
  } finally {
    await request.delete('/api/projects/' + name);
  }
});
