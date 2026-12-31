const { test, expect } = require('./editor-test');

test('RNC 示例可从工程导航打开并在 2 kHz 工作台观察真实闭环', async ({ page, request }) => {
  test.setTimeout(300000);
  page.setDefaultTimeout(15000);
  const name = 'e2e_rnc_learning_' + Date.now();
  const url = '/api/projects/' + name;
  const created = await request.post('/api/projects', { data: { name, from_example: '20_rnc_learning' } });
  expect(created.ok(), await created.text()).toBeTruthy();
  try {
    await page.route('**/api/projects', route => route.fulfill({ json: [{ name }] }));
    await page.goto('/');
    await expect(page.locator('.react-flow__node[data-id="anc"]')).toBeVisible({ timeout: 60000 });
    await page.getByRole('button', {name:'工程导航', exact:true}).click();
    await page.getByRole('button', {name:'打开模型 RNC · 双通道归一化学习', exact:true}).click();
    for (const id of ['history','adjoint','weights','synth']) await expect(page.locator('.react-flow__node[data-id="'+id+'"]')).toBeVisible();
    await page.getByRole('button', {name:'打开环境 匹配次路 · 双通道', exact:true}).click();
    await page.getByRole('button', {name:'构建与运行', exact:true}).click();
    await page.getByRole('button', {name:'模型工作台', exact:true}).click();
    const dialog=page.locator('.observation-dialog');
    await expect(dialog.locator('.bench-intro')).toContainText('2000 Hz', {timeout:60000});
    await expect(dialog.locator('.bench-intro')).toContainText('15');
    await dialog.locator('.bench-intro input[type=number]').fill('2000');
    await dialog.getByRole('button', {name:'运行并记录', exact:true}).click();
    await expect(dialog.locator('.bench-replay')).toBeVisible({timeout:240000});
    await expect(dialog.locator('.bench-replay')).toContainText('误差投影 q');
    await expect(dialog.locator('.bench-replay')).toContainText('权值范数');
  } finally {
    await page.close();
    await request.delete(url);
  }
});
