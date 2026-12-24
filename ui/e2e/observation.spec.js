const { test, expect } = require('./editor-test');
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');
const root = path.resolve(__dirname, '../..');
const name = 'e2e_observation_' + Date.now();
const python = process.env.ORPHEUS_PYTHON || 'python';

test.beforeAll(async () => {
  execFileSync(python, [path.join(root, 'scripts/materialize_example_recipe.py'),
    '16_stereo_clarity/recipe_offline.yaml', path.join(root, 'workspace', name)], { cwd: root, windowsHide: true });
});
test.afterAll(async ({ request }) => { await request.delete('/api/projects/' + name); });

test('editor continuous observation selects exact nested targets, runs offline and downloads typed evidence', async ({ page }, testInfo) => {
  test.setTimeout(300000);
  await page.goto('/');
  await page.getByLabel('当前工程',{exact:true}).selectOption(name);
  await expect(page.locator('.react-flow__node[data-id="core"]')).toBeVisible();
  await page.getByRole('button',{ name:'构建与运行', exact:true }).click();
  await page.getByRole('button',{ name:'连续观测', exact:true }).click();
  const dialog = page.getByRole('dialog',{name:'连续观测'});
  const search = dialog.getByLabel('搜索目标');
  await search.fill('core__mud');
  await expect(dialog.getByRole('button',{name:'加入 core__mud:out',exact:true})).toBeEnabled({timeout:30000});
  await dialog.getByRole('button',{name:'加入 core__mud:out',exact:true}).click();
  await dialog.getByLabel('目标类型').selectOption('slot');
  await dialog.getByRole('button',{name:'加入 core__mud:gain_db',exact:true}).click();
  await dialog.getByLabel('时长（秒）').fill('0.04');
  await dialog.getByRole('button',{name:'运行并记录',exact:true}).click();
  await expect(dialog.getByText(/状态: complete/)).toBeVisible({timeout:240000});
  const [download] = await Promise.all([page.waitForEvent('download'), dialog.getByRole('link',{name:'下载时序记录 JSONL'}).click()]);
  const dst = testInfo.outputPath('observation.jsonl');
  await download.saveAs(dst);
  const parsed = fs.readFileSync(dst,'utf8').trim().split('\n').map(x=>JSON.parse(x));
  expect(parsed[0].record).toBe('header');
  expect(parsed[0].tracks.map(t=>[t.node,t.name,t.dtype])).toEqual([
    ['core__mud','out','f32'],['core__mud','gain_db','f32']]);
  expect(parsed.at(-1)).toMatchObject({record:'footer', status:'complete', processed_frames:1920});
  expect(parsed.slice(1,-1).filter(r=>r.track===1).every(r=>r.boundary==='block_end' && r.valid && r.values.length===1)).toBeTruthy();
});
