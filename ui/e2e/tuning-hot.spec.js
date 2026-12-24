const { test, expect } = require('@playwright/test');
const fs = require('node:fs');
const path = require('node:path');

// A production-bundle browser integration with an explicitly simulated HTTP
// host. The native transaction is exercised separately in test_hot_tuning_editor.py.
const root = path.resolve(process.env.ORPHEUS_UI_BUILD_DIR || path.join(__dirname, '../build'));
const origin = 'http://orpheus-hot-preview.invalid';
const project = 'hot-preview';
const revision = JSON.stringify(project);
const component = { id: 'orpheus.builtin.gain', name: '增益', ports: [], parameters: [] };
const document = {
  version: '1.0.0', metadata: { name: project }, sample_rate: 48000, block_size: 128,
  graph: { nodes: ['source', 'gain', 'sink'].map((id,i) => ({
    id, component: component.id, position: { x: 100+i*240, y: 180 }, params: {},
  })), connections: [] },
};
test.use({ viewport: { width: 1440, height: 900 } });

for (const mixed of [false,true]) test(`实际编辑器生产前端：运行中导入、预选、显式${mixed?'混合事务':'标量'}热切换（模拟 HTTP 宿主）`, async ({ page }) => {
  test.skip(!fs.existsSync(path.join(root, 'index.html')), '需要先构建前端静态文件');
  let running=false, generation=0, selected=[], imported=false, active=[], outcome=null, supported=true;
  const hotCalls=[], writes=[], errors=[];
  const live = () => ({ running, supported: running && supported, session_id: 'host-session',
    run_id: 'native-run', bulk_supported: mixed, bulk_inventory_verified: mixed, active_group_ids: active, reason: supported ? null : '切换结果未确认' });
  const status = () => ({
    project_id: project, generation: String(generation), status: imported?'ready':'empty',
    package: imported ? { filename:'profiles.json', format:'json', groups:[
      { id:'balanced', name:'Balanced', metadata:{}, entry_count:6 },
      { id:'warm', name:'Warm', metadata:{}, entry_count:6 },
    ]}:null,
    selected_group_ids:selected, selected_valid: selected.length>0,
    hot_selection_valid: selected.length===1 && supported,
    hot_selection_summary: selected.length===1 && supported ? {slots:6,scalar_slots:mixed?3:6,bulk_slots:mixed?3:0,numeric_bytes:mixed?52:24,
      flat_layouts:mixed?[{instance_path:['matrix'],slot:'matrix',catalog_shape:[2,2],shape:[4],storage_order:'row_major'}]:[]} : null,
    supported_run: { device:true }, live: live(), last_hot_application:outcome,
    snapshot:{available:true,kind:'cold_start',run_id:'native-run',formats:['json'],categories:['tuning'],stale:!active || active.length>0},
  });
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*', async route => {
    const request=route.request(), url=new URL(request.url()), p=url.pathname, method=request.method();
    if(url.origin!==origin)return route.abort();
    if(!p.startsWith('/api/')){
      const file=path.join(root,p==='/'?'index.html':p);
      if(!fs.existsSync(file)||!fs.statSync(file).isFile())return route.fulfill({status:404});
      const contentType={'.js':'text/javascript','.css':'text/css','.html':'text/html'}[path.extname(file)];
      return route.fulfill({path:file,...(contentType?{contentType}:{})});
    }
    let json;
    if(p.startsWith('/api/editor/'))json={token:'preview-token',expires_in:120,editable:true};
    else if(p==='/api/projects')json=[{name:project}];
    else if(p==='/api/components'||p.endsWith('/components'))json=[component];
    else if(p==='/api/examples')json=[];
    else if(p==='/api/devices')json={capture:[],playback:[]};
    else if(p.endsWith('/revision'))json={revision};
    else if(p.endsWith('/interfaces'))json={nodes:[],connections:[],diagnostics:[]};
    else if(p.endsWith('/node_notes'))json={notes:{}};
    else if(p.endsWith('/rt/status'))json={running,session_id:'host-session',logs:[],probes:{},faults:[]};
    else if(p.endsWith('/debug/status'))json={ok:true,session_id:null,state:'closed'};
    else if(p.endsWith('/jobs')&&method==='POST'){
      expect(request.postDataJSON().operation).toBe('run');
      writes.push(p);json={job_id:'run-job',title:'运行工程'};
    } else if(p==='/api/jobs/run-job'){
      running=true;
      json={state:'done',steps:[],result:{mode:'realtime',status:'started',tuning:status()}};
    } else if(p.endsWith('/tuning/status'))json=status();
    else if(p.endsWith('/tuning/import')){
      expect(url.searchParams.get('generation')).toBe(String(generation));
      expect(method).toBe('POST');imported=true;generation++;json=status();writes.push(p);
    } else if(p.endsWith('/tuning/select')){
      const data=request.postDataJSON();expect(data.generation).toBe(String(generation));
      selected=data.group_ids;generation++;json=status();writes.push(p);
    } else if(p.endsWith('/tuning/hot_apply')){
      const data=request.postDataJSON();hotCalls.push(data);
      expect(data).toEqual({generation:String(generation),session_id:'host-session'});
      if(selected[0]==='balanced'){
        active=[selected[0]];
        outcome={status:'applied',session_id:'host-session',group_id:selected[0],written:6,verified:6};
      }else{
        supported=false;active=null;
        outcome={status:'unknown',session_id:'host-session',group_id:selected[0],error:'uncertain fixture'};
      }
      json=status();writes.push(p);
    } else if(p==='/api/projects/'+project&&method==='GET')json=document;
    else if(method==='POST')writes.push(p);
    return route.fulfill({status:json===undefined?404:200,json:json??{detail:p},headers:{etag:revision}});
  });
  await page.goto(origin);
  await expect(page.locator('.react-flow__node[data-id="gain"]')).toBeVisible();
  await page.getByRole('button',{name:'▶ 运行',exact:true}).click();
  await expect(page.getByRole('group',{name:'工程状态'}).locator('.status')).toContainText('实时运行中');
  await page.getByRole('button',{name:'调音数据',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'调音数据'});
  await expect(dialog.getByLabel('选择调音文件')).toBeEnabled();
  await expect(dialog.getByRole('button',{name:'准备并读取调音数据'})).toBeDisabled();
  await dialog.getByLabel('选择调音文件').setInputFiles({name:'profiles.json',mimeType:'application/json',buffer:Buffer.from('{}')});
  await dialog.getByRole('checkbox',{name:/Balanced/}).check();
  await dialog.getByRole('button',{name:'确认选择'}).click();
  await expect(dialog.getByRole('button',{name:'应用到当前运行'})).toBeEnabled();
  if(mixed){
    await expect(dialog.getByText('多轴连续内存布局（按行展开）')).toBeVisible();
    await expect(dialog.getByText(/3 个标量槽，3 个连续内存槽，共 52 字节目标值/)).toBeVisible();
  }else await expect(dialog.getByText(/仅标量热切换/)).toBeVisible();
  expect(hotCalls).toHaveLength(0);
  await dialog.getByRole('button',{name:'应用到当前运行'}).click();
  await expect(dialog.getByText(/宿主已加载并恢复播放/)).toBeVisible();
  await expect(dialog.getByText(/已写入 6 槽，已核验 6 槽/)).toBeVisible();
  await expect(dialog.getByText(/历史快照：工程或选组已变化/)).toBeVisible();
  expect(hotCalls).toHaveLength(1);
  await dialog.getByRole('checkbox',{name:/Balanced/}).uncheck();
  await dialog.getByRole('checkbox',{name:/Warm/}).check();
  await dialog.getByRole('button',{name:'确认选择'}).click();
  await expect(dialog.getByRole('button',{name:'应用到当前运行'})).toBeEnabled();
  await dialog.getByRole('button',{name:'应用到当前运行'}).click();
  await expect(dialog.getByText(/切换结果未确认，请停止并重启/)).toBeVisible();
  await expect(dialog.getByRole('button',{name:'应用到当前运行'})).toBeDisabled();
  expect(hotCalls).toHaveLength(2);
  expect(writes.filter(p=>p.endsWith('/jobs'))).toHaveLength(1);
  expect(writes.some(p=>p.includes('/rt/param')||p.includes('/rt/write'))).toBeFalsy();
  expect(errors).toEqual([]);
});
