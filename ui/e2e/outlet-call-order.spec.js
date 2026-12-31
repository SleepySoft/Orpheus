const {test,expect}=require('./editor-test');
test('public EHC real trigger and payload outlets expose local call order, edit and persist independent ranks',async({page,request})=>{
 test.setTimeout(120000);page.setDefaultTimeout(15000);
 const name='e2e_ehc_call_order_'+Date.now(),url='/api/projects/'+name;
 const b=n=>page.getByRole('button',{name:n,exact:true});
 const actual=(id)=>page.locator('button[data-edge-id="'+id+'"]').filter({hasText:/^#/}).last();
 const panel=()=>page.getByRole('region',{name:'出口调用顺序',exact:true});
 try{
  expect((await request.post('/api/projects',{data:{name,from_example:'19_ehc_learning'}})).ok()).toBeTruthy();
  await page.route('**/api/projects',r=>r.request().method()==='GET'?r.fulfill({json:[{name}]}):r.continue());
  await page.goto('/');await expect(page.getByLabel('当前工程',{exact:true})).toHaveValue(name);
  await page.getByRole('checkbox',{name:'自动保存',exact:true}).uncheck();
  await b('工程导航').click();await page.locator('.ws-project .ws-open').filter({hasText:'EHC'}).first().click();
  const weight='e-entry:out-weights:read',ref='e-entry:out-reference:run';
  const demod='e-reference:out-demod:reference',synth='e-reference:out-synth:reference';
  await expect(page.locator('.drive-sequence')).toHaveCount(0);
  await expect(actual(weight)).toHaveText('#1');await expect(actual(ref)).toHaveText('#2');
  await expect(actual(demod)).toHaveText('#1');await expect(actual(synth)).toHaveText('#2');
  await actual(synth).click();await expect(panel()).toContainText('reference:out');
  await panel().getByRole('button',{name:'前移 synth:reference',exact:true}).click();
  await expect(actual(synth)).toHaveText('#1');await expect(actual(demod)).toHaveText('#2');
  await expect(actual(weight)).toHaveText('#1');await expect(actual(ref)).toHaveText('#2');
  await b('保存').click();await expect(b('保存')).toBeDisabled();
  const doc=await(await request.get(url)).json();
  const model=doc.subcomponents.find(m=>m.id==='example.s19.ehc');
  expect(model.graph.connections.find(c=>c.from==='reference:out'&&c.to==='synth:reference').call_order).toBe(0);
  expect(model.graph.connections.find(c=>c.from==='reference:out'&&c.to==='demod:reference').call_order).toBe(1);
  expect(model.graph.connections.find(c=>c.from==='entry:out'&&c.to==='weights:read').call_order).toBeUndefined();
  await b('构建与运行').click();
  const checked=page.waitForResponse(r=>r.url().endsWith(url+'/compile')&&r.request().method()==='POST');
  await page.getByRole('region',{name:'构建与运行菜单'}).getByRole('button',{name:'检查图',exact:true}).click();
  const result=await checked;expect(result.ok(),await result.text()).toBeTruthy();
  await expect(page.locator('.status')).toContainText('图检查通过');
  await page.reload();
  await expect(actual(synth)).toHaveText('#1');await expect(actual(demod)).toHaveText('#2');
  await expect(actual(weight)).toHaveText('#1');await expect(actual(ref)).toHaveText('#2');
 }finally{await page.close();if((await request.get(url)).ok())await request.delete(url)}
});
test('public EHC mixed explicit and inferred calls share one local sequence',async({page,request})=>{
 test.setTimeout(120000);page.setDefaultTimeout(15000);
 const name='e2e_ehc_mixed_order_'+Date.now(),url='/api/projects/'+name,b=n=>page.getByRole('button',{name:n,exact:true});
 const actual=id=>page.locator('button[data-edge-id="'+id+'"]').filter({hasText:/^#/}).last();
 try{
  expect((await request.post('/api/projects',{data:{name,from_example:'19_ehc_learning'}})).ok()).toBeTruthy();
  const doc=await(await request.get(url)).json();const model=doc.subcomponents.find(m=>m.id==='example.s19.ehc');
  const call=model.graph.connections.find(c=>c.from==='entry:out'&&c.to==='weights:read');
  model.graph.connections=model.graph.connections.filter(c=>c!==call);
  model.graph.drive_connections=[...(model.graph.drive_connections||[]),{...call,call_order:0}];
  model.graph.connections.find(c=>c.from==='entry:out'&&c.to==='reference:run').call_order=1;
  const patched=await request.put(url,{data:doc});expect(patched.ok(),await patched.text()).toBeTruthy();
  await page.route('**/api/projects',r=>r.request().method()==='GET'?r.fulfill({json:[{name}]}):r.continue());
  await page.goto('/');await expect(page.getByLabel('当前工程',{exact:true})).toHaveValue(name);
  await page.getByRole('checkbox',{name:'自动保存',exact:true}).uncheck();
  await b('工程导航').click();await page.locator('.ws-project .ws-open').filter({hasText:'EHC'}).first().click();
  const explicit='ed-entry:out-weights:read',ordinary='e-entry:out-reference:run';
  await expect(actual(explicit)).toHaveText('#1');await expect(actual(ordinary)).toHaveText('#2');
  await actual(ordinary).click();await page.getByRole('region',{name:'出口调用顺序',exact:true}).getByRole('button',{name:'前移 reference:run',exact:true}).click();
  await expect(actual(ordinary)).toHaveText('#1');await expect(actual(explicit)).toHaveText('#2');
  await b('保存').click();await expect(b('保存')).toBeDisabled();
  const saved=(await(await request.get(url)).json()).subcomponents.find(m=>m.id==='example.s19.ehc').graph;
  expect(saved.connections.find(c=>c.from==='entry:out'&&c.to==='reference:run').call_order).toBe(0);
  expect(saved.drive_connections.find(c=>c.from==='entry:out'&&c.to==='weights:read').call_order).toBe(1);
  await b('构建与运行').click();const checked=page.waitForResponse(r=>r.url().endsWith(url+'/compile')&&r.request().method()==='POST');
  await page.getByRole('region',{name:'构建与运行菜单'}).getByRole('button',{name:'检查图',exact:true}).click();
  const result=await checked;
  expect(result.ok()).toBe(false);expect(await result.text()).toContain('anc__weights 必须在 anc__synth 之前调用');
  // Explicit ordering changes real execution: invalid dependency order is
  // rejected, not silently rewritten. Reload persisted ranks then restore.
  await page.reload();await expect(actual(ordinary)).toHaveText('#1');await expect(actual(explicit)).toHaveText('#2');
  await actual(explicit).click();await page.getByRole('region',{name:'出口调用顺序',exact:true}).getByRole('button',{name:'前移 weights:read',exact:true}).click();
  await expect(actual(explicit)).toHaveText('#1');await expect(actual(ordinary)).toHaveText('#2');
  await b('构建与运行').click();const restored=page.waitForResponse(r=>r.url().endsWith(url+'/compile')&&r.request().method()==='POST');
  await page.getByRole('region',{name:'构建与运行菜单'}).getByRole('button',{name:'检查图',exact:true}).click();
  const valid=await restored;expect(valid.ok(),await valid.text()).toBeTruthy();
 }finally{await page.close();if((await request.get(url)).ok())await request.delete(url)}
});
