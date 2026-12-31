const { test, expect } = require('./editor-test');

test.use({ viewport: { width: 1600, height: 1000 } });

const audioPorts = [
  { id: 'in', type: 'audio', direction: 'input', channels: 'param:channels' },
  { id: 'out', type: 'audio', direction: 'output', channels: 'param:channels' },
];
const components = [
  { id: 'orpheus.builtin.task_source', name: '纯任务驱动源', clock_source: true,
    ports: [], parameters: [{ id: 'frequency_hz', type: 'int', default: 1500 }] },
  { id: 'orpheus.builtin.host_audio', name: '宿主音频缓冲接口', ports: audioPorts,
    parameters: [{ id: 'channels', type: 'int', default: 2 }, { id: 'mode', type: 'int', default: 0 }] },
  { id: 'orpheus.builtin.gain', name: '增益', ports: audioPorts,
    parameters: [{ id: 'channels', type: 'int', default: 2 }] },
];

const triggerIn = { id: 'in', type: 'trigger', direction: 'input', process: true };
const triggerOut = { id: 'out', type: 'trigger', direction: 'output', drive_port_no: 1 };
const document = {
  version: '1.0.0', metadata: { name: 'drive-buffer-preview' },
  flow_mode: 'task_sequence', block_size: 32, sample_rate: 48000,
  graph: {
    nodes: [
      { id: 'clock', component: 'orpheus.builtin.task_source',
        params: { frequency_hz: 1500 }, position: { x: 100, y: 100 } },
      { id: 'host_in', component: 'orpheus.builtin.host_audio',
        params: { channels: 30, mode: 0 }, position: { x: 470, y: 100 } },
      { id: 'gain', component: 'orpheus.builtin.gain',
        params: { channels: 30 }, position: { x: 880, y: 100 } },
      { id: 'host_out', component: 'orpheus.builtin.host_audio',
        params: { channels: 22, mode: 1 }, position: { x: 600, y: 400 } },
    ],
    connections: [],
  },
  drive_connections: [],
};

async function dragBetween(page, source, target) {
  await source.hover();
  const from = await source.boundingBox();
  const to = await target.boundingBox();
  expect(from).not.toBeNull();
  expect(to).not.toBeNull();
  await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
  await page.mouse.down();
  await page.mouse.move(to.x + to.width / 2, to.y + to.height / 2, { steps: 20 });
  await page.mouse.up();
}

test('隐藏时仍可连接旧式驱动和 PCM，切换显示不改两种独立声明', async ({ page }) => {
  let saved;
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.route('**/api/**', async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path.startsWith('/api/editor/')) return route.continue();
    if (request.method() === 'PUT' && path === '/api/projects/drive-buffer-preview') {
      saved = request.postDataJSON();
      await route.fulfill({ json: { revision: '"fixture"' } });
      return;
    }
    if (request.method() === 'POST' && path === '/api/projects/drive-buffer-preview/interfaces') {
      const nodes = Object.fromEntries(document.graph.nodes.map((node) => {
        const component = components.find(({ id }) => id === node.component);
        return [node.id, { status: 'resolved', ports: component.ports.map((port) => ({
          ...port, channels: node.params.channels, frames: document.block_size,
          sample_format: 'f32', sample_rate: document.sample_rate, resolution: { status: 'declared' },
        })) }];
      }));
      return route.fulfill({ json: { nodes, connections: [] } });
    }
    if (request.method() !== 'GET') {
      await route.abort();
      return;
    }
    let data;
    if (path === '/api/projects') data = [{ name: 'drive-buffer-preview' }];
    else if (path === '/api/components' || path.endsWith('/components')) data = components;
    else if (path === '/api/examples') data = [];
    else if (path === '/api/devices') data = { capture: [], playback: [] };
    else if (path.endsWith('/node_notes')) data = { notes: {} };
    else if (path.endsWith('/revision')) data = { revision: '"fixture"' };
    else if (path.endsWith('/rt/status')) data = { running: false, logs: [], probes: {} };
    else if (path === '/api/projects/drive-buffer-preview') data = document;
    else {
      await route.fulfill({ status: 404, json: { detail: `未模拟的请求：${path}` } });
      return;
    }
    await route.fulfill({ json: data, headers: { etag: '"fixture"' } });
  });
  await page.goto('/');
  await expect(page.getByRole('dialog', { name: '正在载入工程' })).toHaveCount(0);
  await page.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();
  const clock = page.locator('.react-flow__node[data-id="clock"]');
  const input = page.locator('.react-flow__node[data-id="host_in"]');
  const output = page.locator('.react-flow__node[data-id="host_out"]');
  const gain = page.locator('.react-flow__node[data-id="gain"]');
  await expect(clock).toContainText('从紫色驱动出口连接目标驱动入口');
  await expect(input.locator('.audio-port-row')).toHaveCount(0);
  await input.locator('.node-title').click();
  await page.getByRole('checkbox', { name: '显露 exposedPorts:out', exact: true }).check();
  await output.locator('.node-title').click();
  await page.getByRole('checkbox', { name: '显露 exposedPorts:in', exact: true }).check();
  await gain.locator('.node-title').click();
  await page.getByRole('checkbox', { name: '显露 exposedPorts:in', exact: true }).check();
  await expect(input.locator('.source-buffer-summary')).toContainText('输入 Buffer');
  await expect(input.locator('.source-buffer-summary')).toContainText('30ch × 32帧');
  await expect(output.locator('.source-buffer-summary')).toContainText('输出 Buffer');
  await expect(output.locator('.source-buffer-summary')).toContainText('22ch × 32帧');
  await expect(input).toContainText('独立驱动');
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect.poll(() => saved).toBeTruthy();
  await expect(page.locator('.status')).toContainText('已保存 drive-buffer-preview');
  saved = undefined;

  await page.getByRole('button', { name: '收起 »', exact: true }).click();
  await page.getByRole('button', { name: 'fit view' }).click();
  const display = page.getByRole('combobox', { name: '驱动连线显示' });
  const setDisplay = async (value) => {
    await page.getByRole('button', { name: '视图', exact: true }).click();
    await display.selectOption(value);
    await page.keyboard.press('Escape');
  };
  await setDisplay('hidden');
  await dragBetween(page, clock.locator('[data-handleid="drv:out"]'), input.locator('[data-handleid="drv:in"]'));
  await dragBetween(page, input.locator('[data-handleid="out"]'), gain.locator('[data-handleid="in"]'));
  await expect(page.locator('.react-flow__edge-audio')).toHaveCount(1);
  await expect(page.locator('.react-flow__edge-drive')).toHaveCount(0);
  await expect(input.locator('.drive-domain-dot')).toHaveCount(0);
  await setDisplay('wires');
  await expect(page.locator('.react-flow__edge-drive .react-flow__edge-path')).toHaveCount(1);
  await setDisplay('labels');
  await expect(page.locator('.react-flow__edge-drive')).toHaveCount(1);
  await expect(page.locator('.drive-label-source')).toHaveText('驱动 1');
  await expect(page.locator('.drive-label-target')).toHaveText('驱动 1');
  await page.getByRole('button', { name: '驱动 1', exact: true }).click();
  await page.getByRole('spinbutton', { name: '驱动周期' }).fill('3');
  await page.locator('.drive-timing-editor').getByRole('button', { name: '保存' }).click();
  await expect(gain.locator('.drive-domain-dot')).toHaveCount(1);
  await setDisplay('hidden');
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect.poll(() => saved).toBeTruthy();
  expect(saved.drive_connections).toEqual([{ from: 'clock:out', to: 'host_in:in', every: 3, phase: 0 }]);
  expect(saved.graph.connections).toEqual([{ from: 'host_in:out', to: 'gain:in' }]);
  expect(errors).toEqual([]);
});

test('真实出口调用在两端显示局部顺序，Alt 连接、改接、重排并保存', async ({ page }, testInfo) => {
  const name = 'drive-sequence-preview';
  const catalog = [...components,
    { id: 'orpheus.builtin.trigger_divider', name: '触发分频器', declared_interfaces: true,
      ports: [triggerIn, triggerOut], parameters: [{ id: 'factor', default: 2, type: 'int' }] },
    { id: 'test.step', name: '处理', project_local: true, declared_interfaces: true, ports: [triggerIn], parameters: [] },
    { id: 'test.pulse', name: '触发', user_owned: true, declared_interfaces: true, ports: [triggerOut], parameters: [] }];
  const call = (node) => ({ from: 'sequence:out', to: `${node}:in` });
  const pulse = { from: 'pulse:out', to: 'echo:in' };
  let persisted = { ...document, metadata: { name },
    graph: { connections: [pulse], nodes: [
      { id: 'sequence', component: 'orpheus.builtin.trigger_divider',
        params: { factor: 1 }, position: { x: 0, y: 0 } },
      ...['alpha', 'bravo', 'charlie', 'delta'].map((id, i) => ({
        id, label: id, component: 'test.step', position: { x: 500, y: 50 + i * 150 },
      })),
      { id: 'pulse', component: 'test.pulse', position: { x: 0, y: 640 } },
      { id: 'echo', component: 'test.step', position: { x: 500, y: 640 } },
    ] },
    drive_connections: [call('alpha'), call('bravo')] };
  await page.route('**/api/**', async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path.startsWith('/api/editor/')) return route.continue();
    if (request.method() === 'PUT' && path === `/api/projects/${name}`) {
      persisted = request.postDataJSON();
      return route.fulfill({ json: { revision: '"fixture"' } });
    }
    let result;
    if (path === '/api/projects') result = [{ name }];
    else if (path === `/api/projects/${name}`) result = persisted;
    else if (path === '/api/components' || path.endsWith('/components')) result = catalog;
    else if (path.endsWith('/interfaces')) result={nodes:Object.fromEntries(persisted.graph.nodes.map(n=>[n.id,{status:'resolved',
      ports:(catalog.find(c=>c.id===n.component)?.ports||[]).map(p=>({...p,resolution:{status:'resolved'}}))}])),connections:[]};
    else if (path.endsWith('/revision')) result = { revision: '"fixture"' };
    else if (path.endsWith('/node_notes')) result = { notes: {} };
    else if (path.endsWith('/rt/status')) result = { running: false, logs: [], probes: {} };
    else if (path === '/api/examples') result = [];
    else if (path === '/api/devices') result = { capture: [], playback: [] };
    else return route.fulfill({ status: 404, json: { detail: path } });
    return route.fulfill({ json: result, headers: { etag: '"fixture"' } });
  });
  await page.goto('/');
  const sequence=page.locator('[data-id="sequence"]');
  const pin=sequence.locator('[data-handleid="out"]');
  await expect(pin).toBeVisible();
  await expect(page.getByRole('region',{name:'顺序调用',exact:true})).toHaveCount(0);
  await expect(sequence.locator('[data-handleid^="sequence:"]')).toHaveCount(0);
  const badge=(target,side='target')=>page.locator('.drive-label-'+side+' button[data-edge-id="ed-sequence:out-'+target+':in"]');
  await expect(badge('alpha','source')).toHaveText('#1');await expect(badge('alpha')).toHaveText('#1');
  await expect(badge('bravo','source')).toHaveText('#2');await expect(badge('bravo')).toHaveText('#2');
  const inputPosition=async id=>{const box=await page.locator('[data-id="'+id+'"] [data-handleid="in"]').boundingBox();return box.y+box.height/2;};
  const targetPosition=async id=>{const box=await badge(id).locator('..').boundingBox();return box.y+box.height/2;};
  expect(Math.abs(await targetPosition('alpha')-await inputPosition('alpha'))).toBeLessThan(2);
  expect(Math.abs(await targetPosition('bravo')-await inputPosition('bravo'))).toBeLessThan(2);
  const display=page.getByRole('combobox',{name:'驱动连线显示'});
  const setDisplay=async value=>{await page.getByRole('button',{name:'视图',exact:true}).click();await display.selectOption(value);await page.keyboard.press('Escape');};
  const wires=page.locator('.react-flow__edge-drive .react-flow__edge-path[marker-end]');
  await expect(wires).toHaveCount(0);
  await setDisplay('wires');await expect(wires).toHaveCount(3);
  await setDisplay('hidden');await expect(page.locator('.react-flow__edge-drive')).toHaveCount(0);
  await expect(page.locator('.drive-label-source')).toHaveCount(0);
  await expect(page.getByRole('button',{name:'保存',exact:true})).toBeDisabled();
  await page.getByRole('checkbox',{name:'自动保存',exact:true}).uncheck();
  await setDisplay('labels');
  // Real outlet, with explicit call-only gesture (old sequence target list
  // behavior retained: available processing input becomes visible).
  const from=await pin.boundingBox();await page.keyboard.down('Alt');
  try{
    await page.mouse.move(from.x+from.width/2,from.y+from.height/2);await page.mouse.down();
    await page.mouse.move(from.x+from.width+10,from.y+from.height/2);
    const candidate=page.locator('[data-id="charlie"] .drive-step-candidate');await expect(candidate).toBeVisible();
    const to=await candidate.boundingBox();await page.mouse.move(to.x+to.width/2,to.y+to.height/2,{steps:10});await page.mouse.up();
  }finally{await page.keyboard.up('Alt')}
  await expect(badge('charlie')).toHaveText('#3');
  // Reconnect actual named explicit edge with the ordinary React Flow edge
  // updater (not a node-side Step handle).
  await setDisplay('wires');
  const edge=id=>page.locator('.react-flow__edge[data-testid="rf__edge-ed-sequence:out-'+id+':in"]');
  const select=async id=>{
    const path=edge(id).locator('.react-flow__edge-path[marker-end]');
    const center=await path.evaluate(el=>{const pt=el.getPointAtLength(el.getTotalLength()/2).matrixTransform(el.getScreenCTM());return {x:pt.x,y:pt.y}});
    await page.mouse.click(center.x,center.y);
  };
  await select('charlie');
  const updater=edge('charlie').locator('.react-flow__edgeupdater-target');
  await expect(updater).toBeVisible();
  const dest=page.locator('[data-id="delta"] [data-handleid="in"]');
  await dragBetween(page,updater,dest);
  await setDisplay('labels');await expect(badge('delta')).toHaveText('#3');
  await badge('delta','source').click();
  const panel=page.getByRole('region',{name:'出口调用顺序',exact:true});
  await expect(panel).toBeVisible();
  await panel.getByRole('button',{name:'前移 delta:in',exact:true}).click();
  await expect(badge('delta')).toHaveText('#2');
  await panel.getByRole('button',{name:'前移 delta:in',exact:true}).click();
  await expect(badge('delta')).toHaveText('#1');
  await expect(badge('bravo')).toHaveText('#3');
  await setDisplay('wires');await select('alpha');await page.keyboard.press('Delete');
  await expect(edge('alpha')).toHaveCount(0);
  await page.getByRole('button',{name:'保存',exact:true}).click();
  await expect.poll(()=>persisted.drive_connections).toEqual([{...call('bravo'),call_order:2},{...call('delta'),call_order:0}]);
  expect(persisted.graph.connections).toEqual([pulse]);
  await page.reload();
  await setDisplay('labels');
  await expect(badge('delta')).toHaveText('#1');await expect(badge('bravo')).toHaveText('#2');
  expect(Math.abs(await targetPosition('delta')-await inputPosition('delta'))).toBeLessThan(2);
  const common = page.locator('[data-id="sequence"] .orpheus-node');
  const custom = page.locator('[data-id="alpha"] .orpheus-node');
  await expect(common).toHaveClass(/component-common/);
  await expect(custom).toHaveClass(/component-project/);
  for (const style of ['compact', 'classic']) {
    await page.getByRole('combobox', { name: '画布图形风格' }).selectOption(style);
    await expect(common.locator('.node-header')).toHaveCSS('background-color', 'rgb(234, 241, 247)');
    await expect(custom.locator('.node-header')).toHaveCSS('background-color', 'rgb(225, 244, 236)');
  }
  await page.getByPlaceholder('搜索组件（中/英文模糊）').fill('test.step');
  await expect(page.locator('.palette-item.component-project')).toHaveCSS('background-color', 'rgb(238, 249, 244)');
  await page.getByPlaceholder('搜索组件（中/英文模糊）').clear();
  // The normal node label remains draggable after deleting the artificial panel.
  const before=await common.boundingBox(),handle=await common.locator('.node-header').boundingBox();
  await page.mouse.move(handle.x+handle.width/2,handle.y+handle.height/2);await page.mouse.down();
  await page.mouse.move(handle.x+handle.width/2+30,handle.y+handle.height/2+20,{steps:8});await page.mouse.up();
  await expect.poll(async()=> (await common.boundingBox()).x-before.x).toBeCloseTo(30,0);
  await expect(badge('delta')).toHaveText('#1');await expect(badge('bravo')).toHaveText('#2');
  await page.screenshot({ path: testInfo.outputPath('component-origin-and-drive-drag.png') });
});
