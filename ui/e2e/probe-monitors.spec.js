const { test, expect } = require('./editor-test');

test.use({ viewport: { width: 1600, height: 1000 } });
async function openExample(page, request, example) {
  const name = 'e2e_probe_monitor_' + Date.now();
  const url = '/api/projects/' + name;
  const created = await request.post('/api/projects', { data: { name, from_example: example } });
  expect(created.ok(), await created.text()).toBeTruthy();
  if (example === 'test_fixtures/probe_waveform_scope') {
    // The older fixture uses 200px node spacing, narrower than the standard
    // 322px cards. Give the test a clear canvas instead of force-clicking
    // the monitor button underneath a neighboring output node.
    const doc = await (await request.get(url)).json();
    doc.graph.nodes.forEach((node, index) => { node.position = { x: 50 + 430*index, y: 100 }; });
    expect((await request.put(url,{data:doc})).ok()).toBeTruthy();
  }
  page.setDefaultTimeout(15000);
  await page.route('**/api/projects', route => route.fulfill({ json: [{ name }] }));
  await page.goto('/');
  return url;
}

async function paintedSignal(canvas) {
  return canvas.evaluate(c => {
    const { data } = c.getContext('2d').getImageData(0, 0, c.width, c.height);
    let count = 0, minY = c.height, maxY = -1;
    for (let y = 0; y < c.height; y++) for (let x = 0; x < c.width; x++) {
      const i = 4 * (y * c.width + x);
      if (data[i+2] > 150 && data[i+1] > 130 && data[i+1] - data[i] > 50) {
        count++; minY = Math.min(minY, y); maxY = Math.max(maxY, y);
      }
    }
    return { count, top: minY / c.height, bottom: maxY / c.height };
  });
}

for (const [example, id, fs, range] of [
  ['19_ehc_learning', 'mic_spectrum', '48 kHz', [-200, -140]],
  ['20_rnc_learning', 'spectrum', '2 kHz', [-200, -140]],
]) {
  test(`${example} 真实闭环残差频谱及量程`, async ({ page, request }) => {
    test.setTimeout(600000);
    const url = await openExample(page, request, example);
    try {
      const node = page.locator('.react-flow__node[data-id="'+id+'"]');
      const spectrum = node.locator('.spectrum-widget');
      await expect(spectrum.locator('.spectrum-meta')).toContainText(fs,{timeout:60000});
      await page.getByRole('button', { name:'▶ 运行', exact:true }).click();
      const status=page.locator('.editor-statusbar .status');
      await expect(status).toHaveText(/运行成功|运行失败/,{timeout:500000});
      expect(await status.textContent()).toContain('运行成功');
      // Native output, not a frontend mock. These converged residuals are much
      // quieter than the previous -80 dB display floor.
      const peak = async () => {
        const label = await spectrum.locator('.spectrum-peak').textContent();
        return Number(label.match(/(-?[0-9.]+) dB/)?.[1]);
      };
      await expect.poll(peak).toBeGreaterThan(range[0]);
      expect(await peak()).toBeLessThan(range[1]);
      await expect(spectrum.locator('.spectrum-meta')).toContainText('dB re 1');
      const ink = await paintedSignal(spectrum.locator('canvas'));
      expect(ink.count).toBeGreaterThan(20);
      expect(ink.top).toBeLessThan(0.4);
      await node.locator('.monitor-enlarge').click();
      const panel = page.locator('.monitor-panel .spectrum-widget-large');
      await expect(panel).toBeVisible();
      await page.screenshot({path:test.info().outputPath('actual-spectrum-auto.png')});
      await panel.getByLabel('幅度量程').selectOption('deep');
      await expect(panel.locator('.spectrum-peak')).toContainText('dB');
      await panel.getByLabel('频率坐标').selectOption('log');
      await expect(panel.locator('.spectrum-details')).toContainText('DC');
      await panel.getByLabel('频率范围').selectOption('full');
      await panel.getByRole('button', {name:'暂停频谱'}).click();
      await expect(panel.getByRole('button', {name:'继续实时更新'})).toHaveAttribute('aria-pressed','true');
      await page.screenshot({path:test.info().outputPath('actual-spectrum.png')});
      await page.locator('.monitor-panel .danger').click();
      await expect(spectrum.getByLabel('幅度量程')).toHaveValue('deep');
      await expect(spectrum.getByLabel('频率坐标')).toHaveValue('log');
      await expect(spectrum.getByRole('button',{name:'继续实时更新'})).toHaveAttribute('aria-pressed','true');
    } finally { await page.close(); await request.delete(url); }
  });
}

test('原生 440 Hz 连续波形窗口与触发示波器', async ({ page, request }) => {
  test.setTimeout(600000);
  const url = await openExample(page, request, 'test_fixtures/probe_waveform_scope');
  try {
    const node = page.locator('.react-flow__node[data-id="scope"]');
    const scope = node.locator('.scope-widget');
    await expect(scope).toBeVisible({timeout:60000});
    await page.getByRole('checkbox',{name:'实时',exact:true}).check();
    await page.getByRole('button',{name:'▶ 运行',exact:true}).click();
    const status=page.locator('.editor-statusbar .status');
    await expect(status).toHaveText(/离线实时播放中|运行失败/,{timeout:500000});
    expect(await status.textContent()).toContain('离线实时播放中');
    await expect(scope).toHaveAttribute('data-scope-state','latest');
    await scope.getByRole('button',{name:'触发',exact:true}).click();
    await expect(scope).toHaveAttribute('data-scope-state','triggered');
    await expect(scope.locator('.scope-summary-row')).toContainText('/1023');
    const ink = await paintedSignal(scope.locator('canvas'));
    expect(ink.count).toBeGreaterThan(30);
    expect(ink.top).toBeLessThan(0.4);
    expect(ink.bottom).toBeGreaterThan(0.6);
    await node.locator('.node-title').click({position:{x:8,y:8}});
    await node.locator('.monitor-enlarge').click();
    const panel=page.locator('.monitor-panel .scope-widget-large');
    await panel.getByLabel('显示跨度').selectOption('ms:5');
    await expect(panel.locator('.scope-summary-row')).toContainText('241/1023');
    await panel.getByLabel('触发方向').selectOption('falling');
    await expect(panel).toHaveAttribute('data-scope-state','triggered');
    await panel.getByRole('button',{name:'暂停',exact:true}).click();
    await expect(panel).toHaveAttribute('data-scope-state','paused');
    await expect(panel.getByLabel('显示跨度')).toBeDisabled();
    await page.screenshot({path:test.info().outputPath('actual-waveform.png')});
    await page.locator('.monitor-panel .danger').click();
    await expect(scope).toHaveAttribute('data-scope-state','paused');
    await expect(scope.locator('.scope-summary-row')).toContainText('241/1023');
  } finally { await page.close(); await request.post(url+'/rt/stop'); await request.delete(url); }
});
