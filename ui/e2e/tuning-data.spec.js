const { test, expect } = require('./editor-test');
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');
const root = path.resolve(__dirname, '../..');
const name = `e2e_tuning_${Date.now()}`;
const other = `${name}_other`;
const python = process.env.ORPHEUS_PYTHON || 'python';

test.beforeAll(async ({ request }) => {
  execFileSync(python, [path.join(root, 'scripts/materialize_example_recipe.py'),
    '16_stereo_clarity/recipe_offline.yaml', path.join(root, 'workspace', name)], { cwd: root, windowsHide: true });
  expect((await request.post('/api/projects', { data: { name: other } })).ok()).toBeTruthy();
});
test.afterAll(async ({request}) => { await request.delete(`/api/projects/${name}`); await request.delete(`/api/projects/${other}`); });
test('真实编辑器：准备快照、三格式下载、选组、启动应用、跨工程拒绝', async ({ page }, testInfo) => {
  test.setTimeout(360000);
  await page.goto('/');
  await page.getByLabel('当前工程',{exact:true}).selectOption(name);
  await expect(page.locator('.react-flow__node[data-id="core"]')).toBeVisible();
  const open = async () => { await page.getByRole('button',{name:'调音数据',exact:true}).click(); return page.getByRole('dialog',{name:'调音数据'}); };
  let dialog = await open();
  await expect(dialog.getByText('未导入文件',{exact:true})).toBeVisible();
  await expect(dialog.getByText(/暂无实际快照/)).toBeVisible();
  await dialog.getByRole('button',{name:'准备并读取调音数据'}).click();
  await expect(dialog.getByText(/准备后读取（未执行音频）/)).toBeVisible({ timeout: 240000 });
  await expect(dialog.getByText(/暂无实际加载记录/)).toBeVisible();
  const formats=dialog.getByLabel('调音导出格式');
  const category=dialog.getByLabel('调音导出类别');
  await category.selectOption('runtime');
  const download = async (format) => {
    await formats.selectOption(format); const [file] = await Promise.all([page.waitForEvent('download'),dialog.getByRole('button',{name:'导出实际快照'}).click()]);
    const dst=testInfo.outputPath(file.suggestedFilename()); await file.saveAs(dst); return fs.readFileSync(dst);
  };
  const readable=JSON.parse((await download('json')).toString('utf8'));
  expect((await download('binary')).subarray(0,8).toString()).toBe('ORPHTUNE');
  expect((await download('dump')).subarray(0,8).toString()).toBe('ORPHDUMP');
  const target=readable.groups.flatMap(g=>g.entries).find(e=>e.instance_path.join('/')==='core/ab'&&e.slot==='select');
  expect(target).toBeTruthy();
  const pkg={version:1,compatibility:readable.compatibility,groups:[
    {id:'dry',name:'安全参考',metadata:{note:'from actual editor snapshot'},entries:[{...target,value:1}]},
    {id:'wet',name:'增强',metadata:{},entries:[{...target,value:2}]},
  ]};
  const upload={name:'ab-candidates.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(pkg))};
  await dialog.getByLabel('选择调音文件').setInputFiles(upload);
  await expect(dialog.getByText('已导入，未选组',{exact:true})).toBeVisible({timeout:60000});
  await dialog.getByRole('checkbox',{name:/安全参考/}).check();
  await expect(dialog.getByText(/勾选尚未确认/)).toBeVisible();
  await dialog.getByRole('button',{name:'确认选择'}).click();
  await expect(dialog.getByText(/已选组，待支持的启动应用/)).toBeVisible({timeout:60000});
  await dialog.getByRole('button',{name:'完成'}).click();
  // Run through the permanent editor button, not an injected API call.
  await page.getByRole('button',{name:'▶ 运行',exact:true}).click();
  await expect(page.locator('.editor-statusbar .status')).toContainText('运行成功',{timeout:240000});
  dialog=await open();
  await expect(dialog.getByText(/已在该次启动加载/)).toBeVisible({timeout:30000});
  await dialog.getByRole('button',{name:'完成'}).click();
  await page.getByLabel('当前工程',{exact:true}).selectOption(other);
  await expect(page.getByLabel('当前工程',{exact:true})).toHaveValue(other);
  dialog=await open();
  await expect(dialog.getByText('未导入文件',{exact:true})).toBeVisible();
  await dialog.getByLabel('选择调音文件').setInputFiles(upload);
  await expect(dialog.locator('.tuning-error').first()).toBeVisible({timeout:60000});
  await expect(dialog.getByText(/已选组，待支持的启动应用/)).toHaveCount(0);
});
