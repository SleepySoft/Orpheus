const { test, expect } = require('./editor-test');

test.use({ viewport: { width: 1800, height: 1100 } });
for (const [example, id, dpr] of [['19_ehc_learning','mic_spectrum',1],['20_rnc_learning','spectrum',2]]) {
  test.describe(`${example} DPR${dpr}`, () => {
  test.use({ deviceScaleFactor: dpr });
  test(`${example} 频谱放缩时逻辑尺寸不变`, async ({ page,request }) => {
    test.setTimeout(90000);
    const name='e2e_plot_zoom_'+Date.now(), url='/api/projects/'+name;
    expect((await request.post('/api/projects',{data:{name,from_example:example}})).ok()).toBeTruthy();
    try {
      await page.route('**/api/projects', route=>route.fulfill({json:[{name}]}));
      await page.goto('/');
      const node=page.locator(`.react-flow__node[data-id="${id}"]`);
      await expect(node.locator('.plot-canvas')).toBeVisible();
      const measure=()=>node.evaluate(el=>{
        const n=el.querySelector('.orpheus-node'), p=el.querySelector('.plot-widget'), c=el.querySelector('canvas');
        const z=new DOMMatrixReadOnly(getComputedStyle(el.closest('.react-flow__viewport')).transform).a;
        const r=n.getBoundingClientRect(); const pr=p.getBoundingClientRect();
        return { z, w:r.width/z, h:r.height/z, pw:pr.width/z, ph:pr.height/z, cw:c.width, ch:c.height };
      });
      await expect.poll(async()=>(await measure()).cw).toBeGreaterThan(0);
      const base=await measure();
      expect(base.w).toBeGreaterThan(300);
      expect(base.h).toBeGreaterThan(300);
      const samples=[base];
      const assertGeometry=next=>{
        expect(Math.abs(next.w-base.w), JSON.stringify(samples)).toBeLessThan(2);
        expect(Math.abs(next.h-base.h), JSON.stringify(samples)).toBeLessThan(2);
        expect(Math.abs(next.pw-base.pw)).toBeLessThan(2);
        expect(Math.abs(next.ph-base.ph)).toBeLessThan(2);
        const ratio=Math.min(6,Math.max(1,dpr*next.z));
        expect(Math.abs(next.cw-Math.round(next.pw*ratio))).toBeLessThan(3);
        expect(Math.abs(next.ch-Math.round(next.ph*ratio))).toBeLessThan(3);
      };
      for(let i=0;i<18;i++){
        await page.locator('.react-flow__controls-zoomin').click();
        await page.waitForTimeout(180);
        const next=await measure(); samples.push(next);
        console.log(example,JSON.stringify(next));
        assertGeometry(next);
        if(next.z>=1.95)break;
      }
      expect(samples.at(-1).z).toBeGreaterThan(1.95);
      for(let i=0;i<18;i++){
        await page.locator('.react-flow__controls-zoomout').click();
        await page.waitForTimeout(180);
        const next=await measure(); samples.push(next);
        assertGeometry(next);
        if(next.z<=base.z)break;
      }
      expect(samples.at(-1).z).toBeLessThanOrEqual(base.z);
    } finally {await page.close();await request.delete(url);}
  });
  });
}
