const { test, expect } = require('./editor-test');
const name = `e2e_devices_refresh_${Date.now()}`;
const document = {version:'0.1.0',metadata:{name},sample_rate:48000,block_size:128,
  graph:{nodes:[
    {id:'input',component:'orpheus.builtin.device_in',params:{device:'Mic',source:'microphone',channels:2},position:{x:100,y:100}},
    {id:'output',component:'orpheus.builtin.device_out',params:{device:'Speaker',channels:2},position:{x:500,y:100}},
  ],connections:[]}};
test.beforeAll(async ({request})=>{
  expect((await request.post('/api/projects',{data:{name}})).ok()).toBeTruthy();
  expect((await request.put(`/api/projects/${name}`,{data:document})).ok()).toBeTruthy();
});
test.afterAll(async ({request})=>{await request.delete(`/api/projects/${name}`);});
test('actual editor refresh filters endpoint types, keeps old selection, reports failure and retries', async ({page})=>{
  let refreshes=0;
  await page.route(/\/api\/devices(?:\?|$)/, async route=>{
    const url=new URL(route.request().url());
    if(!url.searchParams.has('refresh')) return route.fulfill({json:{capture:[{name:'Mic'}],playback:[{name:'Speaker'}]}});
    expect(url.searchParams.get('refresh')).toBe('1');
    refreshes++;
    if(refreshes===1) return route.fulfill({status:500,json:{detail:'enumeration unavailable'}});
    return route.fulfill({json:{capture:[],playback:[{name:'New speaker'}]}});
  });
  await page.goto('/');
  await page.getByLabel('当前工程',{exact:true}).selectOption(name);
  await expect(page.locator('.react-flow__node[data-id="input"]')).toBeVisible();
  await page.getByRole('checkbox',{name:'自动保存',exact:true}).uncheck();
  await page.locator('.react-flow__node[data-id="input"] .node-title').click();
  const field=page.locator('.sidebar [data-interface="parameter:device"]');
  const select=field.locator('select');
  await expect(select).toHaveValue('Mic');
  await expect(select.locator('option')).toHaveCount(2);
  await expect(select.locator('option[value="Speaker"]')).toHaveCount(0);
  await field.getByRole('button',{name:'刷新音频设备'}).click();
  await expect(field.getByRole('alert')).toContainText('enumeration unavailable');
  await expect(select).toHaveValue('Mic');
  await field.getByRole('button',{name:'刷新音频设备'}).click();
  await expect(field.getByRole('alert')).toHaveCount(0);
  await expect(select.locator('option[value="Mic"]')).toBeDisabled();
  await expect(select).toHaveValue('Mic');
  await page.locator('.sidebar [data-interface="parameter:source"] select').selectOption('loopback');
  await expect(select.locator('option[value="New speaker"]')).toHaveCount(1);
  await expect(select).toHaveValue('Mic');
  await page.locator('.react-flow__node[data-id="output"] .node-title').click();
  await expect(select).toHaveValue('Speaker');
  await expect(select.locator('option[value="New speaker"]')).toHaveCount(1);
  await expect(select.locator('option[value="Mic"]')).toHaveCount(0);
  expect(refreshes).toBe(2);
});

test('long endpoint names stay inside inspector and parameter overview with visible refresh', async ({page})=>{
  const longMic='Microphone '+ 'LongDeviceName'.repeat(30);
  const longSpeaker='Speaker '+ 'LongDeviceName'.repeat(30);
  let requests=0;
  await page.route(/\/api\/devices(?:\?|$)/, async route=>{
    if(new URL(route.request().url()).searchParams.has('refresh')) requests++;
    return route.fulfill({json:{capture:[{name:'Mic'},{name:longMic}],playback:[{name:'Speaker'},{name:longSpeaker}]}});
  });
  const contained=async field=>{
    const select=field.locator('select').first();
    const refresh=field.getByRole('button',{name:'刷新音频设备'});
    await expect(refresh).toBeVisible();
    await expect(refresh).toBeEnabled();
    await expect(refresh).toHaveText('↻ 刷新');
    const boxes=await field.evaluate(el=>{
      const field=el.getBoundingClientRect(), select=el.querySelector('select').getBoundingClientRect(),
        button=el.querySelector('.device-refresh').getBoundingClientRect();
      return {field:field.right, select:select.right, button:button.right, buttonLeft:button.left, selectWidth:select.width};
    });
    expect(boxes.selectWidth).toBeGreaterThan(35);
    expect(boxes.select).toBeLessThanOrEqual(boxes.buttonLeft);
    expect(boxes.button).toBeLessThanOrEqual(boxes.field+1);
    expect(boxes.selectWidth).toBeLessThan(800);
    return select;
  };
  await page.goto('/');
  await page.getByLabel('当前工程',{exact:true}).selectOption(name);
  await expect(page.locator('.react-flow__node[data-id="input"]')).toBeVisible();
  await page.getByRole('checkbox',{name:'自动保存',exact:true}).uncheck();
  await page.locator('.react-flow__node[data-id="input"] .node-title').click();
  const input=page.locator('.sidebar [data-interface="parameter:device"]');
  await expect(input.locator('option')).toHaveCount(3);
  let select=await contained(input);
  await select.selectOption(longMic);
  await expect(select).toHaveAttribute('title', new RegExp(longMic+'$'));
  await input.getByRole('button',{name:'刷新音频设备'}).click();
  await expect(select).toHaveValue(longMic);
  await page.getByRole('button',{name:'参数总览',exact:true}).click();
  const browser=page.locator('.param-browser');
  await expect(browser).toBeVisible();
  const entries=browser.locator('.pb-entry');
  const capture=entries.filter({has:page.locator('.pb-breadcrumb[title="input"]')}).locator('.device-param-field');
  const playback=entries.filter({has:page.locator('.pb-breadcrumb[title="output"]')}).locator('.device-param-field');
  await expect(capture.locator('option')).toHaveCount(3);
  await expect(playback.locator('option')).toHaveCount(3);
  expect(await capture.locator('option').evaluateAll(els=>els.map(el=>el.value))).toEqual(['','Mic',longMic]);
  expect(await playback.locator('option').evaluateAll(els=>els.map(el=>el.value))).toEqual(['','Speaker',longSpeaker]);
  await contained(capture);
  await contained(playback);
  await page.setViewportSize({width:600,height:760});
  await contained(capture);
  await contained(playback);
  await playback.getByRole('button',{name:'刷新音频设备'}).click();
  expect(requests).toBe(2);
});
