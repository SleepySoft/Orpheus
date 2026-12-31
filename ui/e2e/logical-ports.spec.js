const {test,expect}=require('./editor-test');
test('public EHC model displays complex reference, baseband and weight without confusing PCM time axis',async({page,request})=>{
 test.setTimeout(120000);page.setDefaultTimeout(15000);
 const name='e2e_logical_ehc_'+Date.now(),url='/api/projects/'+name;
 const b=n=>page.getByRole('button',{name:n,exact:true});
 const node=id=>page.locator('.react-flow__node[data-id="'+id+'"]');
 try{
  expect((await request.post('/api/projects',{data:{name,from_example:'19_ehc_learning'}})).ok()).toBeTruthy();
  await page.route('**/api/projects',r=>r.request().method()==='GET'?r.fulfill({json:[{name}]}):r.continue());
  await page.goto('/');await expect(page.getByLabel('当前工程',{exact:true})).toHaveValue(name);
  await b('工程导航').click();
  await page.locator('.ws-project .ws-open').filter({hasText:'EHC'}).first().click();
  await expect(node('reference')).toBeVisible();await expect(node('reference')).toContainText('complex<f32>');
  await expect(node('reference')).toContainText('24帧');
  await expect(node('reference')).toContainText('48000Hz');
  await expect(node('demod')).toContainText('complex<f32>');
  await expect(node('weights')).toContainText('complex<f32>');
  await expect(node('synth')).toContainText('complex<f32>');
  const ref=await node('reference').innerText();
  const demod=await node('demod').innerText();const weights=await node('weights').innerText();
  expect(ref).not.toContain('2ch');
  console.log(JSON.stringify({reference:ref,demod,weights}));
  await b('构建与运行').click();
  const checked=page.waitForResponse(r=>r.url().endsWith(url+'/compile')&&r.request().method()==='POST');
  await page.getByRole('region',{name:'构建与运行菜单'}).getByRole('button',{name:'检查图',exact:true}).click();
  const r=await checked;expect(r.ok(),await r.text()).toBeTruthy();
  await expect(page.locator('.status')).toContainText('图检查通过');
  await page.reload();
  await expect(node('reference')).toContainText('complex<f32>');
 }finally{await page.close();if((await request.get(url)).ok())await request.delete(url)}
});