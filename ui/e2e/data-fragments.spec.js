const { test, expect } = require('./editor-test');
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');
const root = path.resolve(__dirname, '../..');
const name = 'e2e_fragments_' + Date.now();
const python = process.env.ORPHEUS_PYTHON || 'python';

test.beforeAll(async () => {
  execFileSync(python, [path.join(root, 'scripts/materialize_example_recipe.py'),
    '16_stereo_clarity/recipe_offline.yaml', path.join(root, 'workspace', name)], { cwd: root, windowsHide: true });
});
test.afterAll(async ({request}) => { await request.delete('/api/projects/' + name); });

test('真实编辑器参数总览：三个不相邻数据ID的可移植片段，默认值独立，导入只改变选中项', async ({page,request}) => {
  test.setTimeout(360000);
  await page.goto('/');
  await page.getByLabel('当前工程',{exact:true}).selectOption(name);
  await expect(page.locator('.react-flow__node[data-id="core"]')).toBeVisible();
  await page.getByRole('button',{name:'参数总览',exact:true}).first().click();
  const parameter = page.locator('.param-browser');
  await parameter.getByRole('button',{name:'数据片段…',exact:true}).click();
  const dialog = page.getByRole('dialog',{name:'数据片段',exact:true});
  await expect(dialog.getByText(/暂无此来源的实际快照/)).toBeVisible();
  await dialog.getByLabel('数据片段快照来源').selectOption('default');
  await dialog.getByRole('button',{name:'准备模型默认值'}).click();
  await expect(dialog.getByText(/独立默认值准备（未加载调音包）/)).toBeVisible({timeout:240000});
  const paths = ['core/mud.gain_db','core/side_high.gain_db','core/air.gain_db'];
  for(const key of paths) await dialog.getByRole('checkbox',{name:key,exact:true}).check();
  await expect(dialog.getByText('已勾选 3 个数据ID',{exact:true})).toBeVisible();
  const download = async () => {
    const [file] = await Promise.all([page.waitForEvent('download'),dialog.getByRole('button',{name:'导出所选数据片段'}).click()]);
    return fs.readFileSync(await file.path());
  };
  const original=JSON.parse((await download()).toString('utf8'));
  expect(original.groups[0].entries).toHaveLength(3);
  expect(original.groups[0].entries.map(e=>e.instance_path.join('/')+'.'+e.slot).sort()).toEqual([...paths].sort());
  const modified=structuredClone(original);
  for(const entry of modified.groups[0].entries) entry.value+=0.5;
  await dialog.getByRole('button',{name:'导入 / 应用数据片段'}).click();
  const tuning=page.getByRole('dialog',{name:'调音数据'});
  await expect(tuning.getByText('未导入文件',{exact:true})).toBeVisible();
  await tuning.getByLabel('选择调音文件').setInputFiles({name:'modified-fragment.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(modified))});
  await expect(tuning.getByText(/已选组，待支持的启动应用/)).toBeVisible({timeout:60000});
  await expect(tuning.getByTestId('tuning-match-counts').first()).toContainText('匹配 3 项');
  await tuning.getByRole('button',{name:'准备并读取调音数据'}).click();
  await expect(tuning.getByText(/准备后读取（未执行音频）/)).toBeVisible({timeout:240000});
  await tuning.getByRole('button',{name:'完成'}).click();
  await parameter.getByRole('button',{name:'数据片段…',exact:true}).click();
  await expect(dialog.getByText(/准备后读取（未推进音频）/)).toBeVisible();
  for(const key of paths) await dialog.getByRole('checkbox',{name:key,exact:true}).check();
  const current=JSON.parse((await download()).toString('utf8'));
  expect(current.groups[0].entries).toHaveLength(3);
  for(const e of current.groups[0].entries) {
    const old=original.groups[0].entries.find(x=>x.instance_path.join('/')===e.instance_path.join('/')&&x.slot===e.slot);
    expect(e.value).toBeCloseTo(old.value+0.5,5);
  }
  await dialog.getByRole('button',{name:'关闭数据片段'}).click();
  // Independent default capture, selected portable package applied to the actual
  // runtime only. Other slots remain byte-value equal to defaults on fresh run.
  const base='/api/projects/'+name+'/tuning/export?format=json&category=all';
  const a=await request.get(base+'&source=default');
  const b=await request.get(base);
  expect(a.ok()).toBeTruthy();expect(b.ok()).toBeTruthy();
  const defaults=(await a.json()).groups[0].entries;
  const actual=(await b.json()).groups[0].entries;
  const key=e=>e.instance_path.join('/')+'.'+e.slot;
  const unaffected=defaults.filter(e=>!paths.includes(key(e)));
  expect(unaffected.length).toBeGreaterThan(0);
  for(const e of unaffected) expect(actual.find(x=>key(x)===key(e)).value).toEqual(e.value);
});
