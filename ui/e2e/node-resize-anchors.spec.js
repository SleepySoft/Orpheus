const { test, expect } = require('./editor-test');

test.use({ viewport: { width: 1800, height: 1100 } });
test('缩放普通/谱图/多路组件后端口随边框，保存重开并拖动连线', async ({ page, request }) => {
  const name = 'e2e_resize_ports_' + Date.now();
  const url = '/api/projects/' + name;
  const n = (id, component, x, y, params={}) => ({ id, component:'orpheus.builtin.'+component,
    position:{x,y},params });
  await request.post('/api/projects',{data:{name}});
  try {
    const res=await request.put(url,{data:{version:'0.1.0',sample_rate:48000,block_size:128,
      graph:{nodes:[n('source','signal_gen',0,100,{channels:2}),n('spectrum','probe_spectrum',480,100,{channels:2}),
        n('gain','gain',1050,100,{channels:2}),n('split','deinterleave',1600,100,{channels:2}),
        n('sink0','gain',2100,0,{channels:1}),n('sink1','gain',2100,360,{channels:1}),
        n('spare','gain',2100,750,{channels:1})],
        connections:[{from:'source:out',to:'spectrum:in'},{from:'spectrum:out',to:'gain:in'},
          {from:'gain:out',to:'split:in'},{from:'split:out0',to:'sink0:in'},{from:'split:out1',to:'sink1:in'}]}}});
    expect(res.ok(),await res.text()).toBeTruthy();
    await page.route('**/api/projects', route=>route.fulfill({json:[{name}]}));
    await page.goto('/');
    await expect(page.getByText('已打开工程 '+name,{exact:true})).toBeVisible();
    await page.getByRole('checkbox',{name:'自动保存',exact:true}).uncheck();
    const picker=page.getByRole('combobox',{name:'画布图形风格'});
    const node=id=>page.locator('.react-flow__node[data-id="'+id+'"]');
    const handle=(id,port)=>node(id).locator('[data-port="'+port+'"] .react-flow__handle');
    const size=async id=>node(id).evaluate(el=>{
      const r=el.querySelector('.orpheus-node').getBoundingClientRect();
      const z=new DOMMatrixReadOnly(getComputedStyle(el.closest('.react-flow__viewport')).transform).a;
      return {width:r.width/z,height:r.height/z};
    });
    const checkSide=async(id,port,side)=>expect.poll(()=>handle(id,port).evaluate((el,side)=>{
      const box=el.getBoundingClientRect(), n=el.closest('.orpheus-node').getBoundingClientRect();
      const z=new DOMMatrixReadOnly(getComputedStyle(el.closest('.react-flow__viewport')).transform).a;
      return Math.abs((box.x+box.width/2)-(side==='right'?n.right:n.left))/z;
    },side)).toBeLessThan(13);
    const checkEdge=(from,fp,to,tp)=>expect.poll(()=>page.evaluate(({from,fp,to,tp})=>{
      const g=document.querySelector('.react-flow__edge[data-testid="rf__edge-e-'+from+':'+fp+'-'+to+':'+tp+'"]');
      const p=g?.querySelector('.react-flow__edge-path');
      const h=(id,port)=>document.querySelector('[data-id="'+id+'"] [data-port="'+port+'"] .react-flow__handle')?.getBoundingClientRect();
      if(!p)return 999;
      const a=p.getPointAtLength(0).matrixTransform(p.getScreenCTM());
      const b=p.getPointAtLength(p.getTotalLength()).matrixTransform(p.getScreenCTM());
      const x=h(from,fp),y=h(to,tp); if(!x||!y)return 999;
      return Math.max(Math.hypot(a.x-x.right,a.y-x.y-x.height/2),Math.hypot(b.x-y.left,b.y-y.y-y.height/2));
    },{from,fp,to,tp})).toBeLessThan(2);
    async function resize(id,dx,dy) {
      await node(id).locator('.node-title').click();
      const corner=node(id).locator('.react-flow__resize-control.handle.bottom.right');
      const box=await corner.boundingBox();
      await page.mouse.move(box.x+box.width/2,box.y+box.height/2);
      await page.mouse.down();
      await page.mouse.move(box.x+box.width/2+dx,box.y+box.height/2+dy,{steps:10});
      await page.mouse.up();
    }
    await picker.selectOption('compact');
    const before=await size('spectrum');
    await resize('spectrum',100,70);
    await expect.poll(async()=>(await size('spectrum')).width).toBeGreaterThan(before.width+60);
    await expect.poll(async()=>(await size('spectrum')).height).toBeGreaterThan(before.height+40);
    await checkSide('spectrum','in','left'); await checkSide('spectrum','out','right');
    await checkEdge('source','out','spectrum','in'); await checkEdge('spectrum','out','gain','in');
    await resize('gain',70,30);
    await checkSide('gain','out','right'); await checkEdge('gain','out','split','in');
    await resize('split',85,50);
    for(const p of ['out0','out1']) await checkSide('split',p,'right');
    await checkEdge('split','out0','sink0','in');await checkEdge('split','out1','sink1','in');
    const savedSize=await size('spectrum');
    // User-selected geometry must also remain stable as high-DPI bitmap
    // resolution changes; zoom back out before opening/saving the next view.
    const zoom=()=>page.locator('.react-flow__viewport').evaluate(el=>new DOMMatrixReadOnly(getComputedStyle(el).transform).a);
    const originalZoom=await zoom();
    for(let i=0;i<20 && await zoom()<1.95;i++) {
      await page.locator('.react-flow__controls-zoomin').click();
      await page.waitForTimeout(180);
      expect((await size('spectrum')).width).toBeCloseTo(savedSize.width,0);
      expect((await size('spectrum')).height).toBeCloseTo(savedSize.height,0);
      await checkSide('spectrum','out','right');
    }
    expect(await zoom()).toBeGreaterThan(1.95);
    for(let i=0;i<20 && await zoom()>originalZoom*1.01;i++){
      await page.locator('.react-flow__controls-zoomout').click();
      await page.waitForTimeout(180);
      expect((await size('spectrum')).width).toBeCloseTo(savedSize.width,0);
      expect((await size('spectrum')).height).toBeCloseTo(savedSize.height,0);
    }
    await checkEdge('spectrum','out','gain','in');
    await page.getByRole('button',{name:'保存',exact:true}).click();
    await expect(page.getByText('已保存 '+name,{exact:false})).toBeVisible();
    const saved=await (await request.get(url)).json();
    expect(saved.layout.node_ui.main.spectrum.size.width).toBeCloseTo(savedSize.width,0);
    expect(saved.layout.node_ui.main.spectrum.size.height).toBeCloseTo(savedSize.height,0);
    await page.reload();
    await expect(page.getByText('已打开工程 '+name,{exact:true})).toBeVisible();
    await expect.poll(async()=>(await size('spectrum')).width).toBeCloseTo(savedSize.width,0);
    await expect.poll(async()=>(await size('spectrum')).height).toBeCloseTo(savedSize.height,0);
    await checkSide('spectrum','out','right');await checkEdge('spectrum','out','gain','in');
    for(const style of ['classic','minimal','compact']){
      await picker.selectOption(style);
      await checkSide('spectrum','in','left');await checkSide('spectrum','out','right');
      await checkSide('split','out0','right');await checkSide('split','out1','right');
      await checkEdge('spectrum','out','gain','in');await checkEdge('split','out1','sink1','in');
    }
    // Existing output should remain a connection source after resizing.
    await handle('split','out0').dragTo(handle('spare','in'));
    await expect(page.locator('.react-flow__edge')).toHaveCount(6);
    await page.getByRole('button',{name:'保存',exact:true}).click();
    await expect.poll(async()=> (await (await request.get(url)).json()).graph.connections)
      .toContainEqual({from:'split:out0',to:'spare:in'});
  } finally {
    await page.close();await request.delete(url);
  }
});

test('缩小画布左拖折回连线，仅当前路径着色且两端持续对齐', async ({ page, request }, testInfo) => {
  const name='e2e_return_drag_'+Date.now(), url='/api/projects/'+name;
  expect((await request.post('/api/projects',{data:{name}})).ok()).toBeTruthy();
  try {
    const result=await request.put(url,{data:{version:'0.1.0',sample_rate:48000,block_size:128,graph:{nodes:[
      {id:'source',component:'orpheus.builtin.signal_gen',params:{channels:2},position:{x:900,y:100}},
      {id:'target',component:'orpheus.builtin.gain',params:{channels:2},position:{x:180,y:540}}
    ],connections:[{from:'source:out',to:'target:in'}]}}});
    expect(result.ok(),await result.text()).toBeTruthy();
    await page.route('**/api/projects',route=>route.fulfill({json:[{name}]}));
    await page.goto('/');
    await expect(page.getByText('已打开工程 '+name,{exact:true})).toBeVisible();
    await page.locator('.react-flow__controls-zoomout').click();
    await page.locator('.react-flow__controls-zoomout').click();
    const edge=page.locator('.react-flow__edge[data-testid="rf__edge-e-source:out-target:in"] .react-flow__edge-path');
    await expect(edge).toHaveCount(1);
    const points=()=>edge.evaluate(p=>Array.from({length:201},(_,i)=>{
      const v=p.getPointAtLength(p.getTotalLength()*i/200).matrixTransform(p.getScreenCTM());
      return {x:v.x,y:v.y};
    }));
    await expect.poll(()=>page.locator('.react-flow__viewport').evaluate(el=>
      new DOMMatrixReadOnly(getComputedStyle(el).transform).a)).toBeLessThan(1);
    const previous=await edge.getAttribute('d');
    const oldPoints=await points();
    const oldImage=await page.screenshot({path:testInfo.outputPath('before-return-drag.png')});
    const title=page.locator('.react-flow__node[data-id="target"] .node-title');
    const r=await title.boundingBox();
    await page.mouse.move(r.x+r.width/2,r.y+r.height/2);
    await page.mouse.down();
    await page.mouse.move(r.x+r.width/2-110,r.y+r.height/2-20,{steps:12});
    await expect.poll(()=>edge.getAttribute('d')).not.toBe(previous);
    await page.mouse.up();
    await expect.poll(()=>edge.evaluate(p=>{
      const a=p.getPointAtLength(0).matrixTransform(p.getScreenCTM());
      const b=p.getPointAtLength(p.getTotalLength()).matrixTransform(p.getScreenCTM());
      const h=(n,port)=>document.querySelector('[data-id="'+n+'"] [data-port="'+port+'"] .react-flow__handle').getBoundingClientRect();
      const x=h('source','out'),y=h('target','in');
      return Math.max(Math.hypot(a.x-x.right,a.y-x.y-x.height/2),Math.hypot(b.x-y.left,b.y-y.y-y.height/2));
    })).toBeLessThan(2);
    await expect(edge).toHaveCount(1);
    await expect(page.locator('.audio-edge-path .react-flow__edge-path')).toHaveCount(1);
    const newPoints=await points();
    expect(newPoints[0].x).toBeGreaterThan(newPoints.at(-1).x);
    const candidates=oldPoints.slice(15,-15).filter(a=>newPoints.every(b=>Math.hypot(a.x-b.x,a.y-b.y)>7));
    const newImage=await page.screenshot({path:testInfo.outputPath('after-return-drag.png')});
    // Decode our own screenshots; verify previously coloured isolated curve points
    // do not retain the old edge colour after dragging (headless Chromium).
    const resultPixels=await page.evaluate(async({before,after,candidates})=>{
      const decode=async src=>{const im=new Image(); im.src=src; await im.decode(); const c=document.createElement('canvas');
        c.width=im.width;c.height=im.height;const ctx=c.getContext('2d');ctx.drawImage(im,0,0);return ctx;};
      const [a,b]=await Promise.all([decode(before),decode(after)]);
      const green=(ctx,p)=>{
        const d=ctx.getImageData(Math.round(p.x)-1,Math.round(p.y)-1,3,3).data;
        for(let i=0;i<d.length;i+=4) if(d[i+1]-d[i]>18&&d[i+1]-d[i+2]>4)return true;
        return false;
      };
      const ink=candidates.filter(p=>green(a,p));return {previousInk:ink.length,residual:ink.filter(p=>green(b,p)).length};
    },{before:'data:image/png;base64,'+oldImage.toString('base64'),after:'data:image/png;base64,'+newImage.toString('base64'),candidates});
    expect(resultPixels.previousInk).toBeGreaterThan(0);
    expect(resultPixels.residual).toBe(0);
  } finally {await page.close();await request.delete(url);}
});
