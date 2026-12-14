const { test, expect } = require('@playwright/test');

// 只对隔离根开放：真实项目 HostReplayDemo = 13、HostReplayFifo = 14，真实调试宿主。
// 仅按本机合成输入；不伪造会话、事件、整块、编辑权或画布响应。
test('跟块到实际入口，图上回看整块与同拍两次 FIFO 调用，不移动停点', async ({ page, baseURL }) => {
  test.skip(process.env.ORPHEUS_BLOCK_E2E !== '1', '需要专用合成输入工程');
  test.setTimeout(280000);
  expect(new URL(baseURL).hostname).toBe('127.0.0.1');
  await page.setViewportSize({ width: 1280, height: 800 });
  const commands = [];
  const errors = [];
  page.on('pageerror', (err) => errors.push(err.message));
  await page.route('**/api/devices', (r) => r.abort());
  await page.route('**/api/projects**', (r) => {
    const q = r.request();
    const path = new URL(q.url()).pathname;
    if (['PATCH', 'PUT', 'DELETE'].includes(q.method()) || /\/(rt\/start|run|run_generated)$/.test(path)
      || (path.endsWith('/debug/open') && q.postDataJSON().source !== 'host_replay')) {
      errors.push(path);
      return r.abort();
    }
    if (path.endsWith('/debug/command')) commands.push(q.postDataJSON());
    return r.continue();
  });
  await page.goto('/');
  const project = page.getByLabel('当前工程', { exact: true });
  const panel = page.getByRole('dialog', { name: '音频调试工作台' });
  const control = panel.getByRole('region', { name: '运行状态' });
  const point = panel.getByRole('region', { name: '调试快照' });
  const input = point.getByRole('region', { name: '调用输入' });
  const output = point.getByRole('region', { name: '本次输出' });
  const state = point.getByRole('region', { name: '内部状态' });
  const node = (id) => page.locator('.react-flow__node[data-id="' + id + '"]');
  const btn = (name) => panel.getByRole('button', { name, exact: true });
  const open = async (name) => {
    await project.selectOption(name);
    await expect(project).toHaveValue(name);
    await page.getByRole('button', { name: '构建与运行' }).click();
    await page.getByRole('button', { name: '音频调试工作台', exact: true }).click();
    await expect(panel.getByLabel('输入来源')).toHaveValue('host_replay');
    await btn('建立宿主调试会话').click();
    await expect(control).toContainText('跟块单步', { timeout: 180000 });
    await expect(btn('越过')).toHaveCount(0);
  };
  const close = async () => {
    await btn('停止调试').click();
    await expect(control).toContainText('已停止');
    await btn('退出调试').click();
    await expect(panel).toHaveCount(0);
  };
  const advance = async (where) => {
    await btn('到下一节点').click();
    await expect(point).toContainText(where);
  };
  await open('HostReplayDemo');
  await btn('启动宿主调试').click();
  await expect(point).toContainText('TICK_BEGIN');
  for (const id of ['program_clock', 'vehicle:tick', 'vehicle_out:in', 'audio_in:tick', 'select_ch0:a']) {
    await advance('ENTER ' + id);
  }
  await expect(input).toContainText('整块');
  await input.getByLabel('输入样本声道').selectOption('29');
  await input.getByLabel('输入样本游标').press('End');
  await expect(input).toContainText('帧 31 · 0.04492188');
  await btn('下一次发布').click();
  await expect(point).toContainText('PUBLISH select_ch0:out');
  await expect(output).toContainText('帧 0 · -0.4667969');
  await advance('ENTER delay_program:in');
  await expect(node('delay_program')).toHaveClass(/dbg-stop-node/);
  await expect(page.locator('.dbg-live-edge')).toHaveCount(1);
  await expect(output).toContainText('尚未发布');
  const paused = await control.locator('summary').innerText();
  const n = commands.filter((q) => q.op !== 'snapshot').length;
  await btn('全图').click();
  await node('audio_in').click();
  await expect(point).toContainText('PUBLISH audio_in:out');
  await expect(node('audio_in')).toHaveClass(/dbg-history-node/);
  await expect(node('delay_program')).toHaveClass(/dbg-stop-node/);
  await expect(input).toContainText('不含样本');
  await expect(output).toContainText('整块');
  const ch = output.getByLabel('事件样本声道');
  await ch.selectOption('29');
  await output.getByLabel('事件样本游标').press('End');
  await expect(output).toContainText('帧 31 · 0.04492188');
  await ch.selectOption('0');
  await expect(output).toContainText('帧 31 · -0.4365234');
  const captured = commands.filter((q) => q.op === 'snapshot' && q.node === 'audio_in' && q.direction === 'output');
  expect(captured).toHaveLength(1);
  expect(Object.keys(captured[0]).sort()).toEqual(['direction', 'node', 'op', 'port', 'run_id', 'seq', 'session_id', 'snapshot_id']);
  await expect(btn('到下一节点')).toHaveCount(0);
  await btn('回到执行点').click();
  await expect(point).toContainText('ENTER delay_program:in');
  await expect(control.locator('summary')).toHaveText(paused);
  const edge = page.locator('.dbg-live-edge .react-flow__edge-interaction');
  // 默认自动排版下，大卡片可能盖住短连线。使用真实手势展开空隙，等到路径可点。
  const target = node('delay_program');
  await target.hover();
  const box = await target.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + 22);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2 + 126, box.y + 72, { steps: 10 });
  await page.mouse.up();
  await expect.poll(() => edge.evaluate((el) => {
    const pt = el.getPointAtLength(el.getTotalLength() / 2);
    const xy = new DOMPoint(pt.x, pt.y).matrixTransform(el.getScreenCTM());
    return !!document.elementFromPoint(xy.x, xy.y)?.closest('.dbg-live-edge');
  })).toBe(true);
  const center = await edge.evaluate((el) => {
    const pt = el.getPointAtLength(el.getTotalLength() / 2);
    const xy = new DOMPoint(pt.x, pt.y).matrixTransform(el.getScreenCTM());
    return { x: xy.x, y: xy.y };
  });
  await page.mouse.click(center.x, center.y);
  await expect(point).toContainText('select_ch0:out → delay_program:in');
  await expect(point.getByRole('region', { name: '源端发布' })).toContainText('源端发布样本');
  await expect(point.getByRole('region', { name: '下游实收' })).toContainText('同一次发布触发的入口');
  await expect(point.getByRole('region', { name: '下游实收' })).toContainText('下游实收样本');
  await btn('回到执行点').click();
  await expect(control.locator('summary')).toHaveText(paused);
  expect(commands.filter((q) => q.op !== 'snapshot')).toHaveLength(n);
  await advance('ENTER audio_out:in');
  await input.getByRole('button', { name: /看上游 · delay_program:out/ }).click();
  await expect(state).toContainText('0 → 32');
  await expect(state).toContainText('不是延迟量或水位');
  await btn('回到执行点').click();
  await advance('TICK_END');
  await expect(btn('到下一节点')).toHaveCount(0);
  await btn('执行下一拍').click();
  await expect(point).toContainText('帧 32');
  await close();

  await open('HostReplayFifo');
  await node('fifo_program').getByRole('button', { name: '设置入口断点：fifo_program' }).click();
  await expect(node('fifo_program')).toHaveClass(/dbg-break-node/);
  await btn('启动宿主调试').click();
  await expect(point).toContainText('ENTER fifo_program:in');
  await expect(state).toContainText('水位 0 / 64');
  await advance('ENTER fifo_program:tick');
  await expect(input).toContainText('看上游 · program_clock:out');
  await expect(state).toContainText('水位 32 / 64');
  await advance('ENTER audio_out:in');
  await input.getByRole('button', { name: /看上游 · fifo_program:out/ }).click();
  await expect(state).toContainText('水位 32 → 0 / 64');
  await expect(state).toContainText('读出 32 帧');
  await expect(state).toContainText('读位置 32');
  await panel.getByText(/^调用顺序 ·/).click();
  await panel.getByRole('region', { name: '调用与交付记录' }).getByRole('button')
    .filter({ hasText: 'fifo_program' }).filter({ hasText: '调用返回' }).click();
  await expect(state).toContainText('水位 0 → 32 / 64');
  await expect(state).toContainText('写入 32 帧');
  await expect(output).toContainText('没有发布');
  await expect(node('audio_out')).toHaveClass(/dbg-stop-node/);
  await close();
  expect(errors).toEqual([]);
});
