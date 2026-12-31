const { test, expect }=require('./editor-test');
const name='e2e_runtime_console_'+Date.now();
test.beforeAll(async ({request})=>{
  expect((await request.post('/api/projects',{data:{name}})).ok()).toBeTruthy();
  expect((await request.put('/api/projects/'+name,{data:{version:'0.1.0',metadata:{name},sample_rate:48000,block_size:128,
    graph:{nodes:[{id:'source',component:'orpheus.builtin.signal_gen',params:{channels:2},position:{x:0,y:0}},
      {id:'gain',component:'orpheus.builtin.gain',params:{channels:2},position:{x:400,y:0}}],
      connections:[{from:'source:out',to:'gain:in'}]}}})).ok()).toBeTruthy();
});
test.afterAll(async({request})=>{await request.delete('/api/projects/'+name)});
test('统一时间线：真实序号、跟随、清屏、故障状态和停止原因',async({page})=>{
  let running=false, start=0, logged=['repeat','repeat'], session='session-a', reason=null, clearCalls=0;
  let fault=0;
  const snapshot=()=>({running,session_id:session,logs:logged,log_start_seq:start,log_end_seq:start+logged.length,
    execution:{mode:'offline_live',planned_seconds:300,elapsed_seconds:running?1.2:2.4,stop_reason:reason},exit_code:running?null:0,
    probes:{},fault_supported:true,fault_ready:true,fault_final_complete:running?undefined:true,
    faults:[{index:0,node:'gain',flags:fault,last_flags:fault,count:fault?1:0,generation:1}]});
  await page.route('**/api/devices',r=>r.fulfill({json:{capture:[],playback:[]}}));
  await page.route('**/api/projects',r=>r.request().method()==='GET'?r.fulfill({json:[{name}]}):r.continue());
  await page.route('**/api/link/ports',r=>r.fulfill({json:{ports:[{device:'CONSOLE_TEST'}]}}));
  await page.route('**/compile',r=>r.fulfill({json:{nodes:2,buffers:1,execution_order:['source','gain']}}));
  await page.route('**/rt/start',r=>{running=true;reason=null;return r.fulfill({json:{}})});
  await page.route('**/rt/status',r=>r.fulfill({json:snapshot()}));
  await page.route('**/rt/stop',r=>{running=false;reason='user_stop';return r.fulfill({json:snapshot()})});
  await page.route('**/rt/faults/clear',r=>{clearCalls++;return r.fulfill({json:{}})});
  await page.goto('/');
  await expect(page.locator('.status')).toContainText('已打开工程 '+name);
  await page.getByRole('checkbox',{name:'自动保存',exact:true}).uncheck();
  await page.getByRole('button',{name:'构建与运行',exact:true}).click();
  await page.getByRole('region',{name:'构建与运行菜单',exact:true}).getByRole('button',{name:'检查图',exact:true}).click();
  await expect(page.locator('.status')).toContainText('图检查通过');
  await page.getByRole('combobox',{name:'访问端点',exact:true}).selectOption('serial:CONSOLE_TEST');
  await page.getByRole('button',{name:'▶ 运行',exact:true}).click();
  const timeline=page.getByRole('log',{name:'控制台时间线'});
  const rows=timeline.locator('.runtime-console-row');
  await expect(timeline.getByText('repeat',{exact:true})).toHaveCount(2);
  await expect(page.getByLabel('运行时长')).toContainText('300.0 s');
  await expect(page.getByRole('button',{name:/组件故障/})).toContainText('0');
  await expect(page.getByRole('region',{name:'组件错误地图'})).toHaveCount(0);
  await page.waitForTimeout(750);
  await expect(timeline.getByText('repeat',{exact:true})).toHaveCount(2);
  expect(await rows.allTextContents()).toEqual(expect.arrayContaining([expect.stringContaining('会话开始')]));
  logged=[...logged,...Array.from({length:45},(_,i)=>'line-'+i)];
  await expect(timeline.getByText('line-44',{exact:true})).toBeVisible();
  const follow=page.getByRole('button',{name:'跟随最新',exact:true});
  await expect(follow).toHaveAttribute('aria-pressed','true');
  await expect.poll(()=>timeline.evaluate(e=>e.scrollHeight-e.clientHeight-e.scrollTop)).toBeLessThan(3);
  await timeline.hover();await page.mouse.wheel(0,-300);
  await expect(follow).toHaveAttribute('aria-pressed','false');
  await follow.click();
  await expect.poll(()=>timeline.evaluate(e=>e.scrollHeight-e.clientHeight-e.scrollTop)).toBeLessThan(3);
  fault=0x80000000;
  await expect(page.getByRole('button',{name:/组件故障/})).toContainText('1');
  await expect(page.getByRole('region',{name:'组件错误地图'})).toBeVisible();
  await page.getByRole('button',{name:'清空显示',exact:true}).click();
  await expect(rows).toHaveCount(0);
  await page.waitForTimeout(750);
  await expect(rows).toHaveCount(0);
  expect(clearCalls).toBe(0);
  await expect(page.getByRole('region',{name:'组件错误地图'})).toContainText('0x80000000');
  start=logged.length-1;logged=[logged.at(-1),'after-clear'];
  await expect(timeline.getByText('after-clear',{exact:true})).toHaveCount(1);
  await expect(timeline.getByText('line-44',{exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'■ 停止',exact:true}).click();
  await expect(timeline.locator('.runtime-console-end')).toContainText('手动停止');
  await expect(timeline.locator('.runtime-console-end')).toContainText('exit 0');
  await expect(timeline.locator('.runtime-console-end')).toHaveCount(1);
  await expect(page.getByRole('region',{name:'组件错误地图'})).toContainText('离线记录');
  // New session with identical text, sequence starts from zero; previous rows
  // remain but native lines are not merged between sessions.
  session='session-b';start=0;logged=['after-clear'];fault=0;
  await page.getByRole('button',{name:'▶ 运行',exact:true}).click();
  await expect(timeline.getByText('after-clear',{exact:true})).toHaveCount(2);
  running=false;reason='time_cap';
  await expect(timeline.locator('.runtime-console-end').last()).toContainText('达到计划时限，宿主停止');
  await expect(timeline.locator('.runtime-console-end')).toHaveCount(2);
  await expect(timeline.getByText('after-clear',{exact:true})).toHaveCount(2);
});
