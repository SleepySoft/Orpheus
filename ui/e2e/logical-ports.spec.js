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
  const row=(id,port)=>node(id).locator('[data-port="'+port+'"]');
  const badge=(id,port)=>row(id,port).locator('.ch-badge');
  await expect(node('reference')).toBeVisible();
  await expect(badge('reference','out')).toHaveText('复数流 · 24帧');
  await expect(badge('demod','reference')).toHaveText('复数流 · 24帧');
  await expect(badge('demod','out')).toHaveText('复数标量');
  await expect(badge('weights','baseband')).toHaveText('复数标量');
  await expect(badge('weights','out')).toHaveText('复数标量');
  await expect(badge('synth','reference')).toHaveText('复数流 · 24帧');
  await expect(badge('synth','weight')).toHaveText('复数标量');
  await expect(row('reference','out')).toHaveAttribute('title',/complex<f32>.*24帧.*48000Hz.*每帧 2 个 f32 存储字（Re\/Im）/);
  await expect(row('demod','out')).toHaveAttribute('title',/complex<f32>.*2 个 f32 存储字（Re\/Im）/);
  await expect(row('weights','out')).toHaveAttribute('title',/complex<f32>.*2 个 f32 存储字（Re\/Im）/);
  expect(await node('reference').innerText()).not.toContain('2ch');
  // Check actual layout, not just DOM text: the old CSS line clamp could retain
  // the label text in innerText while clipping the essential part visually.
  const boxes=[];
  for(const [id,port] of [['reference','out'],['demod','reference'],['demod','out'],['weights','baseband'],['weights','out'],['synth','reference'],['synth','weight']]){
    const box=await badge(id,port).evaluate(el=>{
      const r=el.getBoundingClientRect(), parent=el.closest('[data-port]').getBoundingClientRect();
      const range=document.createRange();range.selectNodeContents(el);
      const text=[...range.getClientRects()];
      return {clientWidth:el.clientWidth,scrollWidth:el.scrollWidth,clientHeight:el.clientHeight,scrollHeight:el.scrollHeight,
        inside:text.every(t=>t.left>=Math.max(r.left,parent.left)-1&&t.right<=Math.min(r.right,parent.right)+1
          &&t.top>=r.top-1&&t.bottom<=r.bottom+1)};
    });
    expect(box.clientWidth,id+':'+port).toBeGreaterThan(0);
    expect(box.scrollWidth,id+':'+port).toBeLessThanOrEqual(box.clientWidth+1);
    expect(box.scrollHeight,id+':'+port).toBeLessThanOrEqual(box.clientHeight+1);
    expect(box.inside,id+':'+port).toBe(true);
    boxes.push({id,port,...box});
  }
  console.log(JSON.stringify({unclippedLabels:boxes}));
  for(const mode of ['compact','minimal']){
    await page.locator('.canvas-style-picker select').selectOption(mode);
    await expect(page.locator('.canvas-style-'+mode)).toBeVisible();
    const compactBadge=(id,port)=>row(id,port).locator(mode==='minimal'?'.minimal-ch':'.ch-badge');
    const checks=[['reference','out','复数流 · 24帧'],['demod','reference','复数流 · 24帧'],['demod','out','复数标量'],['weights','baseband','复数标量'],['weights','out','复数标量'],['synth','reference','复数流 · 24帧'],['synth','weight','复数标量']];
    const actual=[];
    for(const [id,port,label] of checks){
      const el=compactBadge(id,port);await expect(el).toHaveText(label);await expect(el).toBeVisible();
      const box=await el.evaluate(el=>{
        const r=el.getBoundingClientRect(), parent=el.closest('[data-port]').getBoundingClientRect();
        const range=document.createRange();range.selectNodeContents(el);const text=[...range.getClientRects()];
        return {clientWidth:el.clientWidth,scrollWidth:el.scrollWidth,clientHeight:el.clientHeight,scrollHeight:el.scrollHeight,
          left:r.left-parent.left,right:parent.right-r.right,
          inside:text.every(t=>t.left>=Math.max(r.left,parent.left)-1&&t.right<=Math.min(r.right,parent.right)+1&&t.top>=r.top-1&&t.bottom<=r.bottom+1)};
      });
      actual.push({id,port,...box});
      if(!box.inside||box.scrollWidth>box.clientWidth+1||box.scrollHeight>box.clientHeight+1)console.log(JSON.stringify({mode,actual}));
      expect(box.scrollWidth,mode+' '+id+':'+port).toBeLessThanOrEqual(box.clientWidth+1);
      expect(box.scrollHeight,mode+' '+id+':'+port).toBeLessThanOrEqual(box.clientHeight+1);
      expect(box.inside,mode+' '+id+':'+port).toBe(true);
    }
    console.log(JSON.stringify({mode,actual}));
    await expect(row('reference','out')).toHaveAttribute('title',/complex<f32>.*24帧.*48000Hz/);
  }
  await page.locator('.canvas-style-picker select').selectOption('classic');
  await b('构建与运行').click();
  const checked=page.waitForResponse(r=>r.url().endsWith(url+'/compile')&&r.request().method()==='POST');
  await page.getByRole('region',{name:'构建与运行菜单'}).getByRole('button',{name:'检查图',exact:true}).click();
  const r=await checked;expect(r.ok(),await r.text()).toBeTruthy();
  await expect(page.locator('.status')).toContainText('图检查通过');
  await page.reload();
  await expect(badge('reference','out')).toHaveText('复数流 · 24帧');
 }finally{await page.close();if((await request.get(url)).ok())await request.delete(url)}
});