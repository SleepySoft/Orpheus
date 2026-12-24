import React, {useEffect, useRef, useState} from 'react';
import {createPortal} from 'react-dom';
import * as api from './api';
import {t as $t} from './i18n';
import './TuningDataDialog.css';

export default function ApplicationTemplateDialog({project, productName, revision, blocked, onClose}) {
  const [templates,setTemplates]=useState([]);
  const [template,setTemplate]=useState('');
  const [product,setProduct]=useState(productName);
  const [kind,setKind]=useState('source');
  const [files,setFiles]=useState([]);
  const [embedded,setEmbedded]=useState(false);
  const [pending,setPending]=useState(false);
  const [error,setError]=useState('');
  const [notice,setNotice]=useState('');
  const alive=useRef(true), busy=useRef(false);
  useEffect(()=>{
    alive.current=true;
    api.listApplicationTemplates().then(list=>{
      if(!alive.current)return;
      setTemplates(list);setTemplate(list[0]?.id||'');setKind(list[0]?.build_ready?'release':'source');
    }).catch(e=>{if(alive.current)setError(api.errorDetail(e));});
    return ()=>{alive.current=false;};
  },[]);
  const selected=templates.find(x=>x.id===template);
  const generate=async()=>{
    if(busy.current||blocked||!revision||!selected||!product.trim())return;
    busy.current=true;setPending(true);setError('');setNotice('');
    try{
      const blob=await api.exportApplication(project,{template,revision,kind,product_name:product.trim(),embed_profiles:kind==='release'&&embedded},files);
      if(!alive.current)return;
      if(!(blob instanceof Blob)||!blob.size)throw new Error($t('未收到有效的应用包。'));
      const url=URL.createObjectURL(blob),a=document.createElement('a');
      a.href=url;a.download=(product.trim().replace(/[\\/:*?"<>|]/g,'_'))+'_'+kind+'.zip';
      document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);
      setNotice($t('应用包已生成并下载。'));
    }catch(e){
      if(!alive.current)return;
      let detail=api.errorDetail(e);
      if(e.response?.data instanceof Blob){try{detail=JSON.parse(await e.response.data.text()).detail||detail;}catch{}}
      setError(typeof detail==='string'?detail:JSON.stringify(detail));
    }finally{busy.current=false;if(alive.current)setPending(false);}
  };
  return createPortal(<div className="tuning-backdrop">
    <section className="tuning-dialog" role="dialog" aria-modal="true" aria-label={$t('应用模板')}>
      <header><div><h2>{$t('应用模板')}</h2><p>{project}</p></div><button disabled={pending} aria-label={$t('关闭')} onClick={onClose}>×</button></header>
      <div className="tuning-content">
        {blocked&&<p className="tuning-warning">{blocked}</p>}
        <fieldset><legend>{$t('1 · 选择应用模板与平台')}</legend>
          <select disabled={pending} aria-label={$t('应用模板')} value={template} onChange={e=>{setTemplate(e.target.value);setKind(templates.find(t=>t.id===e.target.value)?.build_ready?'release':'source');}}>
            {!selected&&<option value="">{$t('读取中')}</option>}
            {templates.map(t=><option key={t.id} value={t.id}>{t.name} · {t.platform} / {t.architecture}</option>)}
          </select>
          {selected&&<p>{selected.io_boundary==='model_io'?$t('模型拥有音频 I/O，应用控制设备与调音。'):$t('应用提供 PCM，模型只处理音频。')}</p>}
          <label>{$t('产品名称')} <input maxLength={80} value={product} disabled={pending} onChange={e=>setProduct(e.target.value)}/></label>
        </fieldset>
        <fieldset><legend>{$t('2 · 调音方案')}</legend>
          <input type="file" multiple accept=".json,.ophtune" disabled={pending} aria-label={$t('调音文件')} onChange={e=>{setFiles(Array.from(e.target.files||[]));setEmbedded(false);}}/>
          <p>{$t('每个数据组成为独立方案；不改变编辑器的当前调音选择。无文件时仍支持直通和模型默认参数。')}</p>
          {files.map((f,i)=><div key={i}>{f.name}</div>)}
        </fieldset>
        <fieldset><legend>{$t('3 · 导出方式')}</legend>
          <label><input type="radio" name="app-kind" checked={kind==='source'} disabled={pending} onChange={()=>setKind('source')}/>{$t('可编译源码 ZIP')}</label>
          <br/><label><input type="radio" name="app-kind" checked={kind==='release'} disabled={pending||!selected?.build_ready} onChange={()=>setKind('release')}/>{$t('独立程序 ZIP')}</label>
          {selected?.ui_backend==='win32'&&<p className="tuning-note">{$t('Win32 原生界面，无需 Qt SDK 或运行库。')}</p>}
          {selected&&!selected.build_ready&&<p className="tuning-note">{$t('未发现所需构建工具，可先导出源码。')} {selected.build_requirements?.join(' / ')}</p>}
          {kind==='release'&&<p><label><input type="checkbox" checked={embedded} disabled={pending||!files.length} onChange={e=>setEmbedded(e.target.checked)}/>{$t('将同一二进制调音包内嵌至程序')}</label></p>}
          <p className="tuning-note">{$t('生成会使用模板的平台，不修改原模型，也不会自动启动设备。')}</p>
        </fieldset>
        {error&&<p role="alert" className="tuning-error">{error}</p>}
        {notice&&<p role="status">{notice}</p>}
      </div>
      <footer><button className="tuning-primary" disabled={pending||!!blocked||!revision||!selected||!product.trim()||files.length>8} onClick={generate}>{pending?$t('生成应用中…'):$t('生成并下载')}</button></footer>
    </section>
  </div>,document.body);
}
