const {test,expect}=require('./editor-test');
const LIVE='850 RPM 实时观察（按现实时间推进）', MATCH='850 RPM 匹配次路';
test('EHC 所见即所运行：环境和工程锁定、刷新恢复、结构锁、热参数',async({page,request})=>{
  test.setTimeout(300000);page.setDefaultTimeout(20000);
  const name='e2e_wysiwyg_'+Date.now(), other=name+'_other', url='/api/projects/'+name;
  const b=n=>page.getByRole('button',{name:n,exact:true});
  const nav=()=>page.locator('.ws-project'),active=()=>page.getByLabel('活动环境',{exact:true});
  const openEnv=n=>nav().getByRole('button',{name:'打开环境 '+n,exact:true});
  const tab=n=>page.getByRole('tab',{name:'环境 · '+n,exact:true});
  const node=id=>page.locator('.react-flow__node[data-id="'+id+'"]');
  const rt=async()=> (await (await request.get(url+'/rt/status')).json());
  let running=false,release;
  try{
    expect((await request.post('/api/projects',{data:{name,from_example:'19_ehc_learning'}})).ok()).toBeTruthy();
    expect((await request.post('/api/projects',{data:{name:other,from_example:'model_ports'}})).ok()).toBeTruthy();
    await page.route('**/api/projects',r=>r.request().method()==='GET'?r.fulfill({json:[{name},{name:other}]}):r.continue());
    await page.goto('/');await expect(page.getByLabel('当前工程',{exact:true})).toHaveValue(name);
    await page.getByRole('checkbox',{name:'自动保存',exact:true}).uncheck();
    await b('工程导航').click();await expect(active()).toHaveValue(MATCH);
    // Navigation alone (no second selector action) determines next compile/run.
    await openEnv(LIVE).click();await expect(active()).toHaveValue(LIVE);await expect(tab(LIVE)).toHaveAttribute('aria-selected','true');await expect(node('mic_waveform')).toBeVisible();
    await b('构建与运行').click();
    const compile=page.waitForResponse(r=>r.url().endsWith(url+'/compile')&&r.request().method()==='POST');
    await page.getByRole('region',{name:'构建与运行菜单'}).getByRole('button',{name:'检查图',exact:true}).click();
    const checked=await compile;expect(checked.ok(),await checked.text()).toBeTruthy();expect((await checked.json()).execution_environment).toBe(LIVE);
    await expect(page.locator('.status')).toContainText('图检查通过');
    const saved=(await(await request.get(url)).json());expect(saved.active_environment).toBe(LIVE);
    // Open model; background environment remains LIVE. Selector changes both.
    const model=nav().locator('.ws-open').filter({hasText:'EHC'}).first();
    // Environment names don't contain EHC; the only model entry does.
    await model.click();await expect(active()).toHaveValue(LIVE);
    await active().selectOption(MATCH);await expect(tab(MATCH)).toHaveAttribute('aria-selected','true');await expect(node('clock')).toBeVisible();
    await active().selectOption(LIVE);await expect(tab(LIVE)).toHaveAttribute('aria-selected','true');
    await b('构建与运行').click();await page.getByRole('checkbox',{name:'按现实时间推进'}).check();await page.keyboard.press('Escape');
    const gate=new Promise(resolve=>{release=resolve});
    let jobReached=false;
    await page.route('**'+url+'/jobs',async r=>{
      if(r.request().method()==='POST'&&!jobReached){jobReached=true;await gate}
      return r.continue();
    });
    await b('▶ 运行').click();await expect.poll(()=>jobReached).toBe(true);
    await expect(active()).toBeDisabled();await expect(page.getByLabel('当前工程',{exact:true})).toBeDisabled();
    await openEnv(MATCH).click();await expect(active()).toHaveValue(LIVE);await expect(tab(LIVE)).toHaveAttribute('aria-selected','true');
    release();release=null;
    await expect(page.locator('.header-run-state')).toContainText('会话运行中',{timeout:180000});running=true;
    await expect.poll(async()=> (await rt()).execution?.environment).toBe(LIVE);
    const live=await rt();expect(live.execution.planned_seconds).toBe(300);expect(live.execution.project_revision).toBeTruthy();
    await expect(page.locator('.header-runtime-environment')).toContainText(LIVE);
    await expect(page.getByLabel('当前工程',{exact:true})).toBeDisabled();
    await openEnv(MATCH).click();await expect(active()).toHaveValue(LIVE);await expect(tab(LIVE)).toHaveAttribute('aria-selected','true');
    await expect(page.getByLabel('运行时长')).toContainText(LIVE);
    const liveEntry=openEnv(LIVE).locator('..');const expand=liveEntry.locator('.ws-child');
    if(await expand.getAttribute('aria-expanded')==='false')await expand.click();
    const loc=label=>liveEntry.locator('..').locator('.ws-leaf').filter({hasText:label});
    await loc('48kHz / 24帧').click();
    await expect(page.locator('[data-interface="parameter:duration_s"] input[type="number"]')).toBeDisabled();
    await expect(b('删除节点')).toBeDisabled();
    const count=await page.locator('.react-flow__node').count();await page.keyboard.press('Delete');expect(await page.locator('.react-flow__node').count()).toBe(count);
    // Refresh same tab while the real native session runs; ensure actual revision
    // still matches, no silent stop, and Stop + correct environment restores.
    await page.reload();
    await expect(page.getByLabel('当前工程',{exact:true})).toHaveValue(name);
    await expect(page.locator('.header-run-state')).toContainText('会话运行中');await expect(b('■ 停止')).toBeEnabled();
    expect((await rt()).session_id).toBe(live.session_id);await expect(active()).toHaveValue(LIVE);
    await b('工程导航').click();await openEnv(LIVE).click();
    const e=openEnv(LIVE).locator('..'),exp=e.locator('.ws-child');if(await exp.getAttribute('aria-expanded')==='false')await exp.click();
    await e.locator('..').locator('.ws-leaf').filter({hasText:'独立 EHC 教学模型'}).click();
    const learning=page.locator('[data-interface="parameter:learning"] input[type="checkbox"]:not([aria-label])');
    await expect(learning).toBeEnabled();const w=page.waitForResponse(r=>r.url().endsWith(url+'/rt/param')&&r.request().method()==='POST');await learning.click();
    expect((await w).ok()).toBeTruthy();await expect(learning).toBeChecked();
    await b('■ 停止').click();running=false;await expect.poll(async()=> (await rt()).running).toBe(false);
    await expect(page.getByRole('log').locator('.runtime-console-end').last()).toContainText(LIVE);
    // navigate directly to the 6-second preset and run it: don't use dropdown.
    await openEnv(MATCH).click();await expect(active()).toHaveValue(MATCH);await expect(tab(MATCH)).toHaveAttribute('aria-selected','true');
    await b('构建与运行').click();await page.getByRole('checkbox',{name:'按现实时间推进'}).check();await page.keyboard.press('Escape');
    await b('▶ 运行').click();
    await expect.poll(async()=> {const s=await rt();return s.running?s.execution?.environment:'idle'},{timeout:180000}).toBe(MATCH);
    running=true;const match=await rt();expect(match.execution.planned_seconds).toBe(6);
    await expect.poll(async()=> (await rt()).running,{timeout:20000}).toBe(false);running=false;
    const end=await rt();expect(end.execution.environment).toBe(MATCH);expect(end.exit_code).toBe(0);
    expect(end.execution.stop_reason).toEqual(expect.stringMatching(/process_exit|time_cap/));
    await expect(page.getByRole('log').locator('.runtime-console-end').last()).toContainText(MATCH);
    expect((await(await request.get(url)).json()).active_environment).toBe(MATCH);
  }finally{
    if(release)release();
    // Browser-triggered orderly stop if still active; preserve API cleanup.
    if(running)try{await b('■ 停止').click({timeout:2000})}catch(_){}
    // A failure may occur before running=true was observed. Query the real
    // isolated test project, not any other project, before cleanup.
    const deadline=Date.now()+15000;
    let status;
    do {
      try { const response=await request.get(url+'/rt/status'); status=response.ok()?await response.json():null; }
      catch(_){status=null;}
      if(!status?.starting)break;
      await new Promise(resolve=>setTimeout(resolve,250));
    }while(Date.now()<deadline);
    if(status?.running)try{await request.post(url+'/rt/stop')}catch(_){}
    await page.close();for(const id of [name,other])if((await request.get('/api/projects/'+id)).ok())await request.delete('/api/projects/'+id);
  }
});