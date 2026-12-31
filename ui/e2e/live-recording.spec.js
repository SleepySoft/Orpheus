const {test,expect}=require('./editor-test');
const LIVE='850 RPM 实时观察（按现实时间推进）';
test('real EHC publication recording, pause, stop and historical samples',async({page,request})=>{
 test.setTimeout(240000);page.setDefaultTimeout(20000);
 const name='e2e_live_capture_'+Date.now(),url='/api/projects/'+name;
 const b=n=>page.getByRole('button',{name:n,exact:true});
 const rt=async()=>await(await request.get(url+'/rt/status')).json();
 let record;
 try{
  expect((await request.post('/api/projects',{data:{name,from_example:'19_ehc_learning'}})).ok()).toBeTruthy();
  await page.route('**/api/projects',r=>r.request().method()==='GET'?r.fulfill({json:[{name}]}):r.continue());
  await page.goto('/');await expect(page.getByLabel('当前工程',{exact:true})).toHaveValue(name);
  await page.getByLabel('活动环境',{exact:true}).selectOption(LIVE);
  await b('构建与运行').click();
  const checked=page.waitForResponse(r=>r.url().endsWith(url+'/compile')&&r.request().method()==='POST');
  await page.getByRole('region',{name:'构建与运行菜单'}).getByRole('button',{name:'检查图',exact:true}).click();
  expect((await checked).ok()).toBeTruthy();
  await expect(page.locator('.status')).toContainText('图检查通过');
  await b('构建与运行').click();await b('连续观测').click();
  await b('实时记录与示波').click();
  await expect(page.locator('.observation-selected')).toHaveCount(3);
  await expect(page.locator('.observation-selected').nth(0)).toContainText('dry_observe_rate:out');
  await expect(page.locator('.observation-selected').nth(1)).toContainText('mic_observe_rate:out');
  await expect(page.locator('.observation-selected').nth(2)).toContainText('spk_observe_rate:out');
  await expect(page.locator('input[type=number][max="600"]')).toHaveValue('60');
  await page.locator('input[type=number][max="600"]').fill('8');
  await b('实时运行并录波').click();
  await expect.poll(async()=>{const s=await rt();return s.running&&s.observation?.run_id||null},{timeout:180000}).not.toBeNull();
  const first=await rt();record=first.observation.run_id;
  expect(first.execution.environment).toBe(LIVE);expect(first.execution.planned_seconds).toBe(300);
  expect(first.observation.tracks).toHaveLength(3);
  const route=url+'/observations/'+record+'/live';
  const raw=async()=>await(await request.get(route+'?track=1&raw=true&seconds=.05')).json();
  await expect(page.locator('.live-recording')).toBeVisible();
  await expect.poll(async()=>{const d=await raw();return d.segments?.reduce((n,s)=>n+(s.values?.length||0),0)||0}).toBeGreaterThan(100);
  await expect(b('暂停显示')).toBeEnabled();
  const before=await raw();await b('暂停显示').click();
  await expect.poll(async()=> (await raw()).available_end).toBeGreaterThan(before.available_end+1000);
  expect((await rt()).running).toBe(true);
  await b('回到最新采样').click();await b('RMS 趋势').click();
  await expect.poll(async()=> (await rt()).observation.status,{timeout:20000}).not.toBe('recording');
  const full=await rt();expect(full.running).toBe(true);expect(full.observation.run_id).toBe(record);
  const final=await raw();expect(final.rate).toBe(12000);expect(final.segments[0].values.length).toBeGreaterThan(100);
  await b('停止运行并结束录波').click();
  await expect.poll(async()=> (await rt()).running).toBe(false);
  await expect(page.getByRole('link',{name:'下载原始录波'})).toBeVisible();
  const after=await raw();expect(after.segments).toEqual(final.segments);
  expect((await rt()).exit_code).toBe(0);
  console.log(JSON.stringify({record,frames:after.available_end,rate:after.rate,segments:after.segments.length,pausedCaptureAdvanced:true,status:full.observation.status,retainedAfterStop:true}));
 }finally{
  const deadline=Date.now()+15000;let s;do{
   try{s=await rt()}catch(_){s=null};if(!s?.starting)break;
   await new Promise(res=>setTimeout(res,250));
  }while(Date.now()<deadline);
  if(s?.running)try{await request.post(url+'/rt/stop')}catch(_){}
  await page.close();if((await request.get(url)).ok())await request.delete(url);
 }
});