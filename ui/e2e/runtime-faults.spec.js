const { test, expect } = require('./editor-test');
const name = `e2e_runtime_faults_${Date.now()}`;

test.beforeAll(async ({ request }) => {
  expect((await request.post('/api/projects', { data: { name } })).ok()).toBeTruthy();
  expect((await request.put(`/api/projects/${name}`, { data: {
    version:'0.1.0', metadata:{name}, sample_rate:48000, block_size:128,
    graph:{nodes:[
      {id:'source',component:'orpheus.builtin.signal_gen',label:'测试信号',params:{channels:2},position:{x:0,y:0}},
      {id:'gain',component:'orpheus.builtin.gain',label:'输出音量',params:{channels:2},position:{x:400,y:0}},
    ],connections:[{from:'source:out',to:'gain:in'}]},
  } })).ok()).toBeTruthy();
});
test.afterAll(async ({request}) => { await request.delete(`/api/projects/${name}`); });

for (const finalComplete of [false,true]) {
test(`Bridge故障标记、历史、停止保留记录和固定布局，最终快照${finalComplete ? '完整' : '不完整'}`, async ({page,request},testInfo) => {
  let running=false, flags=0, count=0, clearRequest, holdStatus=false, lateStatus;
  await page.setViewportSize({width:1024,height:800});
  await page.route('**/api/devices',route=>route.fulfill({json:{capture:[],playback:[]}}));
  await page.route('**/api/projects',route=>route.request().method()==='GET' ? route.fulfill({json:[{name}]}) : route.continue());
  await page.route('**/api/link/ports',route=>route.fulfill({json:{ports:[{device:'FAULT_TEST'}]}}));
  await page.route('**/compile',route=>route.fulfill({json:{nodes:2,buffers:1,execution_order:['source','gain']}}));
  await page.route('**/rt/start',route=>{running=true;return route.fulfill({json:{}});});
  const snapshot=()=>({running,session_id:'run-a',logs:[],probes:{},fault_supported:true,fault_ready:true,
    faults:[{index:0,node:'gain',instance_index:0,flags,last_flags:0x80000000,code:-5,count,generation:3,frame_index:128}]});
  await page.route('**/rt/stop',route=>{running=false;return route.fulfill({json:finalComplete ? {...snapshot(),fault_final_complete:true} : {}});});
  await page.route('**/rt/status',route=>{
    if(holdStatus){lateStatus=route;return;}
    return route.fulfill({json:snapshot()});
  });
  await page.route('**/rt/faults/clear',route=>{clearRequest=route.request().postDataJSON();flags=0;return route.fulfill({json:{status:'queued'}});});
  await page.goto('/');
  await expect(page.locator('.status')).toContainText(`已打开工程 ${name}`);
  await page.getByRole('checkbox',{name:'自动保存',exact:true}).uncheck();
  await page.getByRole('button',{name:'构建与运行',exact:true}).click();
  await page.getByRole('region',{name:'构建与运行菜单',exact:true}).getByRole('button',{name:'检查图',exact:true}).click();
  await expect(page.locator('.status')).toContainText('图检查通过');
  await page.getByRole('combobox',{name:'访问端点',exact:true}).selectOption('serial:FAULT_TEST');
  await page.getByRole('button',{name:'▶ 运行',exact:true}).click();
  const panel=page.getByRole('region',{name:'组件错误地图'});
  const badge=page.getByRole('button',{name:/组件故障/});
  await expect(badge).toContainText('0');
  await expect(panel).toHaveCount(0);
  await page.locator('.react-flow__controls-fitview').click();
  await page.waitForTimeout(300);
  const canvas=page.locator('.canvas');
  const node=page.locator('.react-flow__node[data-id="gain"] .audio-node');
  const canvasBefore=await canvas.boundingBox();
  const consoleBefore=await page.locator(".runtime-console").boundingBox();
  const nodeBefore=await node.boundingBox();
  flags=0x80000000;count=1;
  await expect(node).toHaveClass(/runtime-node-fault/);
  await expect(panel).toContainText('0x80000000');
  await expect(panel).toContainText('输出音量');
  await expect(panel).toContainText('处理或交付失败');
  expect(await page.locator(".runtime-console").boundingBox()).toEqual(consoleBefore);
  expect(await canvas.boundingBox()).toEqual(canvasBefore);
  expect(await node.boundingBox()).toEqual(nodeBefore);
  await page.screenshot({path:testInfo.outputPath('runtime-faults-1024.png')});
  await panel.getByRole('button',{name:'请求清除'}).click();
  await expect.poll(()=>clearRequest).toEqual({index:0,generation:3,session_id:'run-a'});
  await expect(node).not.toHaveClass(/runtime-node-fault/);
  await expect(panel).toContainText('历史错误');
  expect(JSON.stringify(await (await request.get(`/api/projects/${name}`)).json())).not.toContain('runtimeFaults');
  holdStatus=true;
  await expect.poll(()=>Boolean(lateStatus)).toBe(true);
  const staleSnapshot={...snapshot(),running:true};
  await page.getByRole('button',{name:'■ 停止',exact:true}).click();
  await expect(panel).toContainText('离线记录');
  await expect(panel).toContainText('历史错误');
  if(finalComplete) await expect(panel).not.toContainText('最终记录不完整');
  else await expect(panel).toContainText('最终记录不完整');
  await expect(panel).toContainText('输出音量');
  await expect(panel.getByRole('button',{name:'请求清除'})).toHaveCount(0);
  await lateStatus.fulfill({json:staleSnapshot});
  await page.waitForTimeout(350);
  await expect(panel).toContainText('离线记录');
  expect(await canvas.boundingBox()).toEqual(canvasBefore);
});
}
