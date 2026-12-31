const {test,expect}=require('./editor-test');
const LIVE='850 RPM 实时观察（按现实时间推进）';
test('top bar realtime toggle is the one pace control, sends actual paced EHC job and locks during execution',async({page,request})=>{
 test.setTimeout(300000);page.setDefaultTimeout(20000);
 const name='e2e_realtime_toggle_'+Date.now(),url='/api/projects/'+name;
 const b=n=>page.getByRole('button',{name:n,exact:true});
 const pace=()=>page.getByRole('checkbox',{name:'实时',exact:true});
 const running=async()=>await(await request.get(url+'/rt/status')).json();
 let release, runBody, generatedBody;const pageErrors=[];page.on('pageerror',error=>pageErrors.push(error.message));
 try{
  expect((await request.post('/api/projects',{data:{name,from_example:'19_ehc_learning'}})).ok()).toBeTruthy();
  await page.route('**/api/projects',r=>r.request().method()==='GET'?r.fulfill({json:[{name}]}):r.continue());
  await page.goto('/');await expect(page.getByLabel('当前工程',{exact:true})).toHaveValue(name);
  await page.getByRole('checkbox',{name:'自动保存',exact:true}).uncheck();
  await page.getByLabel('活动环境',{exact:true}).selectOption(LIVE);
  await expect(pace()).toHaveCount(1);
  await expect(page.locator('.header-run-actions').getByRole('checkbox',{name:'实时',exact:true})).toBeVisible();
  // Verify control remains reachable and beside ordinary Run at narrow sizes.
  for(const width of [860,390]){
   await page.setViewportSize({width,height:900});
   await pace().uncheck();await expect(pace()).not.toBeChecked();
   await pace().check();await expect(pace()).toBeChecked();
   const box=await pace().boundingBox(), label=await pace().locator('..').boundingBox(), run=await b('▶ 运行').boundingBox();
   expect(box.x).toBeGreaterThanOrEqual(0);expect(box.x+box.width).toBeLessThanOrEqual(width+1);expect(label.x).toBeGreaterThanOrEqual(0);expect(label.x+label.width).toBeLessThanOrEqual(width+1);
   expect(Math.abs(box.y+box.height/2-run.y-run.height/2)).toBeLessThan(20);
  }
  await page.setViewportSize({width:1440,height:900});
  // Build menu no longer has a second copy of a pacing control.
  await b('构建与运行').click();
  await expect(page.getByRole('region',{name:'构建与运行菜单'}).getByRole('checkbox',{name:/实时|按现实时间/})).toHaveCount(0);
  await page.keyboard.press('Escape');
  await expect(pace()).toBeChecked();
  const gate=new Promise(resolve=>{release=resolve});
  await page.route('**'+url+'/jobs',async route=>{
   if(route.request().method()==='POST'){
    const body=route.request().postDataJSON();
    if(body.operation==='run'&&!runBody){runBody=body;await gate}
    else if(body.operation==='run-generated'){
     generatedBody=body;
     // Test request contract without starting a second native process.
     return route.fulfill({status:409,json:{detail:'isolated test: generated run intentionally not executed'}});
    }
   }
   return route.continue();
  });
  await b('▶ 运行').click();await expect.poll(()=>runBody).toMatchObject({operation:'run',pace:true});
  await expect(pace()).toBeDisabled();await expect(pace()).toBeChecked();
  release();release=null;
  await expect(page.locator('.header-run-state')).toContainText('会话运行中',{timeout:180000});
  await expect.poll(async()=> (await running()).execution?.mode).toBe('offline_live');
  const session=await running();expect(session.execution.environment).toBe(LIVE);
  expect(session.execution.planned_seconds).toBe(300);
  const t0=session.execution.elapsed_seconds||0;
  await expect.poll(async()=>{const r=await running();return r.running&&r.session_id===session.session_id?(r.execution.elapsed_seconds||0)-t0:-1},{timeout:20000}).toBeGreaterThan(3);
  await expect(pace()).toBeDisabled();await expect(pace()).toBeChecked();
  await b('■ 停止').click();await expect.poll(async()=> (await running()).running).toBe(false);
  await expect(pace()).toBeEnabled();const ended=await running();expect(ended.exit_code).toBe(0);expect(ended.execution.stop_reason).toBe('user_stop');
  // The separate generated operation remains offline even while pace is on.
  await expect(pace()).toBeChecked();
  await b('构建与运行').click();await page.getByRole('region',{name:'构建与运行菜单'}).getByRole('button',{name:'生成并编译运行（离线验证）',exact:true}).click();
  await expect.poll(()=>generatedBody).toMatchObject({operation:'run-generated'});
  expect(generatedBody.pace).not.toBe(true);
  expect(pageErrors).toEqual([]);console.log(JSON.stringify({mode:session.execution.mode,planned:session.execution.planned_seconds,elapsed:ended.execution.elapsed_seconds,exit:ended.exit_code,runPace:runBody.pace,generatedPace:generatedBody.pace??null,pageErrors}));
 }finally{
  if(release)release();
  const deadline=Date.now()+15000;let status;do{
   try{status=await running()}catch(_){status=null}
   if(!status?.starting)break;await new Promise(resolve=>setTimeout(resolve,250));
  }while(Date.now()<deadline);
  if(status?.running)try{await request.post(url+'/rt/stop')}catch(_){}
  await page.close();if((await request.get(url)).ok())await request.delete(url);
 }
});