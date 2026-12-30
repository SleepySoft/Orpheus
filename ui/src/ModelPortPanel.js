import React, { useState } from 'react';
import { createPortal } from 'react-dom';
import { Handle, Position } from 'reactflow';
import { isSubRef } from './graphUtils';
import { checkModelPorts, downloadModel } from './api';
import { endpointOptions, environmentName, kindLabel, modelKinds, portBindings, portSpec, savedPort, switchEnvironment } from './modelPorts';
import { CanvasStyleContext } from './canvasStyles';
import './ModelPortPanel.css';

export function ModelPortNode({ data }) {
  const input = data.direction === 'input';
  const minimal = React.useContext(CanvasStyleContext).id === 'minimal';
  const { drive, release } = data.model_port;
  const spec = minimal && drive ? (drive.mode === 'triggered' ? '需触发' : '主动') + ' · '
      + (drive.kind === 'event' ? '事件' : drive.period_frames + ' 帧')
    : minimal && data.type === 'audio' ? data.channels + 'ch × ' + data.block_size + ' 帧'
    : portSpec(data);
  return <div className={'mp-node mp-' + data.type} title={kindLabel(data) + ' · ' + data.id + '\n' + portSpec(data)}>
    <Handle type={input ? 'source' : 'target'} position={input ? Position.Right : Position.Left} id={data.id} />
    {input && <Handle type="target" style={{ opacity: 0 }} position={Position.Left} id="relation" isConnectable={false}/>}
    {data.model_port.release && <Handle type="source" position={Position.Right} id="request" isConnectable={false}/>}
    {!minimal && <small>{kindLabel(data)} · {data.id}</small>}
    <strong>{data.model_port.name || data.id}</strong>
    <span>{data.maps_to === '@unbound:port' ? '待连接内部接点' : (minimal && release ? '释放 ' : '') + spec}</span>
  </div>;
}

function Modal({ title, close, children }) {
  return createPortal(<div className="mp-overlay" onMouseDown={e => { if (e.target === e.currentTarget) close(); }}>
    <section role="dialog" aria-label={title} className="mp-dialog" onKeyDown={e => {
      e.stopPropagation();
      if (e.key === 'Escape') close();
    }}>
      <header><strong>{title}</strong><button onClick={close} aria-label="关闭">×</button></header>
      {children}
    </section>
  </div>, document.body);
}

export function PortEditor({ edit, sub, view, doc, close, save, remove, editable, inline = false }) {
  const { port, type, direction } = edit;
  const audio = type === 'audio';
  const tick = !audio && direction === 'input';
  const options = endpointOptions(view.nodes, direction, type);
  const meta = port?.model_port;
  const inputs = sub.ports.filter(p => p.model_port && p.type === 'audio' && p.direction === 'input');
  const [d, set] = useState(() => ({
    type, direction, id: port?.id || '', name: meta?.name || '',
    mode: meta?.drive?.mode || 'active', release: !!(edit.release || meta?.release),
    snapshots: { request: meta?.release?.request, response: meta?.release?.response },
    source: meta?.release?.source || '', target: meta?.release?.target || '',
    maps_to: port?.maps_to === '@entry:in' ? '@publish:inputs'
      : port?.maps_to || (tick && inputs.length ? '@publish:inputs' : '@unbound:port'),
    channels: port?.channels || 2, sample_rate: meta?.drive?.reference_rate || port?.sample_rate || doc.sample_rate || 48000,
    block_size: meta?.drive?.period_frames || port?.block_size || doc.block_size || 128,
    kind: meta?.drive?.kind || 'periodic', requires: meta?.requires || inputs.filter(p =>
      !sub.ports.some(other => other.model_port?.requires?.includes(p.id))).map(p => p.id),
  }));
  const patch = values => set(prev => ({ ...prev, ...values }));
  const number = (key, title, max) => <label>{title}<input required type="number" min="1" max={max}
    value={d[key] || ''} onChange={e => patch({ [key]: Number(e.target.value) })} /></label>;
  const duplicate = !port && [...sub.ports, ...(sub.public_parameters || [])].some(p => p.id === d.id);
  const oversized = audio && d.channels * d.block_size > 8192;
  const bound = !d.maps_to.startsWith('@') && sub.ports.some(p => p.id !== d.id && p.maps_to === d.maps_to);
  const form = <form onSubmit={event => {
      event.preventDefault();
      if (!editable || duplicate || bound || oversized) return;
      save(savedPort(port, { ...d, name: d.name.trim() || d.id, position: edit.position || meta?.position }));
      close?.();
    }}>
      <fieldset disabled={!editable}>
        <label>端口 ID<input required pattern="[a-zA-Z_][a-zA-Z0-9_]*" readOnly={!!port} value={d.id}
          placeholder="例如 mic" onChange={e => patch({ id: e.target.value })}/></label>
        <label>显示名称<input value={d.name} placeholder={d.id} onChange={e => patch({ name: e.target.value })}/></label>
        <label>内部接点<select required value={d.maps_to} onChange={e => {
          const item = options.find(o => o.id === e.target.value);
          const ch = item?.port.channels;
          const count = typeof ch === 'string' && ch.startsWith('param:') ? item.node.data.params?.[ch.slice(6)] : ch;
          patch({ maps_to: e.target.value, ...(Number.isInteger(count) ? { channels: count } : {}) });
        }}>
          <option value="@unbound:port">待连接 · 在画布接线</option>
          {tick && <option value="@publish:inputs">仅发布就绪音频</option>}
          {options.map(o => <option key={o.id}>{o.id}</option>)}
        </select></label>
        {audio && <><label>样本格式<span>f32 · 交错排列</span></label>{number('channels', '通道数', 64)}</>}
        {d.release && ['source', 'target'].map(k => <label key={k}>{k === 'source' ? '来源驱动' : '目标驱动'}
          <select required value={d[k]} onChange={e => patch({ [k]: e.target.value })}>
            <option value="">请选择驱动输入</option>
            {sub.ports.filter(p => p.model_port?.drive && (k === 'source' ||
              (p.model_port.drive.mode === 'triggered' && p.id !== d.source)))
              .map(p => <option key={p.id} value={p.id}>{p.id} · {p.model_port.name}</option>)}
          </select></label>)}
        {d.release && ['request', 'response'].map(key => {
          const snapshot = d.snapshots[key];
          const update = value => patch({ snapshots: { ...d.snapshots, [key]: value } });
          return <div key={key}>
            <label>{key === 'request' ? '请求快照' : '回传快照'}
              <input type="checkbox" checked={!!snapshot} onChange={e => update(e.target.checked ? {} : undefined)}/>
            </label>
            {snapshot && [['from', '发送资源', 'source:payload'], ['sequence', '发送序号 ID', 'sequence'],
              ['to', '接收资源', 'task/packet:payload'], ['ready', '接收就绪 ID', 'ready']].map(([field, label, hint]) =>
              <label key={field}>{label}<input required placeholder={hint} value={snapshot[field] || ''}
                onChange={e => update({ ...snapshot, [field]: e.target.value.trim() })}/></label>)}
          </div>;
        })}
        {tick && <label>驱动类型<select value={d.mode} onChange={e => patch({ mode: e.target.value })}>
          <option value="active">主动型</option><option value="triggered">需触发型</option>
        </select></label>}
        {tick && <label>时间特性<select value={d.kind} onChange={e => patch({ kind: e.target.value })}>
          <option value="periodic">周期</option><option value="event">事件</option>
        </select></label>}
        {(audio || tick) && <>{number('sample_rate', audio ? '采样率 (Hz)' : '参考速率 (Hz)', 192000)}
          {number('block_size', audio ? '每块帧数' : '每次推进帧数', audio ? 8192 : 192000)}</>}
        {tick && <div>触发前需要的新音频块
          {inputs.map(p => <label key={p.id}>{p.model_port.name || p.id} · {p.id}
            <input type="checkbox" checked={d.requires.includes(p.id)} onChange={e =>
              patch({ requires: e.target.checked ? [...d.requires, p.id] : d.requires.filter(k => k !== p.id) })}/></label>)}
          <small>按勾选顺序交付。{d.requires.join(' → ') || '无音频依赖'}</small>
        </div>}
        {oversized && <p role="alert">每块样本数（通道数 × 帧数）不能超过 8192</p>}
        {(duplicate || bound) && <p role="alert">{duplicate ? 'ID 已使用' : '内部接点已公开，请编辑已有端口'}</p>}
        <footer>{port && <button type="button" onClick={e => { remove(port.id, e.currentTarget.ownerDocument.defaultView); close?.(); }}>删除端口</button>}
          <button className="mp-primary" disabled={duplicate || bound || oversized}>保存端口</button></footer>
      </fieldset>
    </form>;
  if (inline) return <section className="mp-inspector" aria-label="模型端口属性">
    <h4>模型端口 · {kindLabel(d)}</h4>
    {form}
  </section>;
  return <Modal title={kindLabel(d) + ' · ' + sub.name} close={close}>{form}</Modal>;
}

export default function ModelPortPanel({ project, doc, policy, createModel, stale, sub, subs, view, editable, setEdit,
  changeEnvironment, open, connect, disconnect, setDeliveries }) {
  const [show, setShow] = useState(false);
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const list = sub ? [] : portBindings(subs, { ...view, edges: view.edges.filter(e => !stale.includes(e)) });
  const models = subs.filter(s => policy.ids.has(s.id));
  const deliveries = doc.model_deliveries || [];
  const rows = list.filter(b => b.p.model_port.release).map(({ instance, p }) => ({
    from: instance + ':' + p.id, to: instance + ':' + p.model_port.release.target,
  }));
  const obsolete = deliveries.filter(d => !rows.some(r => r.from === d.from && r.to === d.to));
  const missing = list.filter(b => !b.links.length && !b.p.model_port.release &&
    b.p.model_port.drive?.mode !== 'triggered').length + rows.filter(r =>
      !deliveries.some(d => r.from === d.from && r.to === d.to && (d.policy === 'direct' || d.endpoint))).length;
  const close = () => { setShow(false); setMessage(''); };
  const request = async id => {
    setBusy(true);
    setMessage(id ? '正在生成独立模型…' : '正在检查环境…');
    try {
      if (id) {
        await downloadModel(project, doc, id);
        setMessage('已生成 ' + id + '.zip');
      } else {
        const result = await checkModelPorts(project, doc);
        setMessage('环境检查通过 · ' + result.ports.length + ' 个模型端口 ' + result.warnings.join(' '));
      }
    } catch (e) { setMessage(String(e.response?.data?.detail || e.message)); }
    finally { setBusy(false); }
  };
  const change = (value, mode) => {
    const next = switchEnvironment(doc, value.trim(), mode);
    if (next === doc) { setMessage('请填写未使用的环境名称'); return; }
    changeEnvironment(next);
    setName('');
    setMessage('');
  };
  return <section className="mp-panel">
    {!sub && !policy.separated && <div className="mp-nav">
      {policy.environment && <select aria-label="切换环境" value={environmentName(doc)} disabled={!editable}
        onChange={e => change(e.target.value)}>
        {[environmentName(doc), ...(doc.environments || []).map(e => e.name)].map(n => <option key={n}>{n}</option>)}
      </select>}
      {models.length > 0 && <select aria-label="打开模型" value="" onChange={e => open(e.target.value)}>
        <option value="" disabled>打开模型…</option>
        {models.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
      </select>}
      {editable && <button onClick={createModel}>＋ 新建模型</button>}
    </div>}
    <div className="mp-bar">
      <button className="mp-toggle" onClick={() => { setAdding(false); setShow(true); }}>
        <strong>{sub ? '模型端口' : '环境 · ' + environmentName(doc)}</strong>
        <span>{sub ? sub.ports.filter(p => p.model_port).length + ' 个' : stale.length ? stale.length + ' 待重接' : missing ? missing + ' 待接' : '配置'} ›</span>
      </button>
      {sub && editable && <button className="mp-add" aria-label="添加模型端口" aria-expanded={adding}
        onClick={() => setAdding(prev => !prev)}>{adding ? '收起' : '＋ 添加'}</button>}
    </div>
    {sub && editable && adding && <div className="mp-kinds" role="group" aria-label="添加模型端口">
      <small>点击添加，或拖到画布指定位置</small>
      {modelKinds.map(([type, direction, label, release]) =>
      <button key={label} draggable title={'添加' + label + '，可拖到画布'} onDragStart={e => e.dataTransfer.setData('application/model-port', JSON.stringify({ type, direction, release }))}
        onDragEnd={() => setAdding(false)}
        onClick={() => { setAdding(false); setEdit({ type, direction, release }); }}>＋ {label}</button>)}</div>}

    {show && <Modal title={sub ? '模型端口 · ' + sub.name : '环境与模型端口'} close={close}>
      {sub ? <>
        <p>从组件库添加模型端口，或选择已有接口配置。模型端口在所有环境共享。</p>
        {sub.ports.map(port => {
          const type = port.type || view.nodes.find(n => n.id === port.maps_to.split(':')[0])?.data.ports
            ?.find(p => p.id === port.maps_to.split(':')[1])?.type || 'audio';
          return ['audio', 'trigger'].includes(type) && <button key={port.id} className="mp-row" onClick={() => {
            close(); setEdit({ port, type, direction: port.direction });
          }}>{port.id} · {port.maps_to}<span>{port.model_port ? '编辑' : '设为模型端口'}</span></button>;
        })}
        <footer><button disabled={busy} onClick={() => request(sub.id)}>导出独立模型</button></footer>
      </> : <>
        {policy.separated ? <strong>正在编辑 · {environmentName(doc)}</strong> : <>
        <label>当前环境<select aria-label="当前环境" disabled={!editable} value={environmentName(doc)} onChange={e => change(e.target.value)}>
          {[environmentName(doc), ...(doc.environments || []).map(e => e.name)].map(n => <option key={n}>{n}</option>)}
        </select></label>
        {editable && <><label>环境名称<input value={name} onChange={e => setName(e.target.value)} placeholder="例如 离线测试台"/></label>
          <footer><button onClick={() => change(name, 'rename')}>重命名</button><button onClick={() => change(name, 'new')}>新建空图</button>
            <button onClick={() => change(name, 'copy')}>复制当前图</button></footer></>}
        {editable && (doc.environments || []).map(env =>
          <div key={env.name} className="mp-row">{env.name}<button onClick={() => {
            if (window.confirm('删除环境“' + env.name + '”及其接线？共享模型将保留。')) {
              changeEnvironment({ ...doc, environments: doc.environments.filter(e => e !== env) });
              setMessage('');
            }
          }}>删除环境</button></div>)}
        </>}
        <p>环境图可连接环境组件、通用组件、普通复合组件及模型实例。先接音频输入，再接驱动。模型实例仅公开模型端口；模型变化后，原接线保留到你主动修改。</p>
        {obsolete.map(d => <div className="mp-row mp-stale" key={d.from}>已失配 · {d.from} → {d.to}
          {editable && <button onClick={() => setDeliveries(deliveries.filter(v => v !== d))}>移除旧交付</button>}</div>)}
        {stale.map(edge => <div className="mp-row mp-stale" key={edge.id}>
          <span>待重接 · {edge.source}:{edge.sourceHandle} → {edge.target}:{edge.targetHandle}</span>
          {editable && <button onClick={() => { disconnect(edge); setMessage(''); }}>断开旧线</button>}
        </div>)}
        {!list.length && <p>新建模型并添加模型端口，再从「模型实例」拖到环境图。</p>}
        {list.map(({ sub: model, instance, p, links, peers }, i) => {
          const input = p.direction === 'input';
          const row = rows.find(r => r.from === instance + ':' + p.id);
          const delivery = row && deliveries.find(d => d.from === row.from && d.to === row.to);
          const update = (policy, endpoint = '') => {
            const next = deliveries.filter(d => d.from !== row.from);
            if (policy) next.push({ ...row, policy, busy: 'reject', ...(policy === 'external' ? { endpoint } : {}) });
            setDeliveries(next);
            setMessage('');
          };
          const triggered = p.model_port.drive?.mode === 'triggered';
          const options = endpointOptions(view.nodes, input ? 'output' : 'input', p.type, instance)
            .filter(o => !isSubRef(o.node.data.component) || (o.port.model_port &&
              !o.port.model_port.release && o.port.model_port.drive?.mode !== 'triggered'));
          const audioTicks = input && p.type === 'trigger' ? list.filter(b => b.instance === instance
            && p.model_port.requires?.includes(b.p.id)).flatMap(b => b.peers) : [];
          return <div key={instance + ':' + p.id} className="mp-binding">
            {(i === 0 || list[i - 1].instance !== instance) && <header><strong>{instance} · {model.name}</strong>
              <button onClick={() => { close(); open(model.id); }}>编辑模型</button>
              <button disabled={busy} onClick={() => request(model.id)}>导出独立模型</button></header>}
            <strong>{kindLabel(p)} · {p.model_port.name || p.id} ({p.id})</strong>
            <small>{portSpec(p)}</small>
            {links.map((link, j) => <div key={link.id} className="mp-row">{peers[j]}
              {editable && <button onClick={() => { disconnect(link); setMessage(''); }}>断开</button>}</div>)}
            {row && <><label>交付到 {row.to}<select disabled={!editable} aria-label={row.from + ' 交付方式'}
              value={delivery?.policy || ''} onChange={e => update(e.target.value)}>
              <option value="">待配置</option><option value="direct">直接调用</option><option value="external">外部调度</option>
            </select></label>
            {delivery?.policy === 'external' && <label>调度端点<input disabled={!editable} value={delivery.endpoint || ''}
              placeholder="例如 SWI_0" onChange={e => update('external', e.target.value)} /></label>}
            <small>忙时拒绝新请求</small></>}
            {triggered && <small>由 {rows.find(r => r.to === instance + ':' + p.id)?.from || '待声明的任务释放'} 触发</small>}
            {!row && !triggered && (!input || !links.length) && <select disabled={!editable} aria-label={instance + ':' + p.id} value="" onChange={e => {
              if (!e.target.value) return;
              const [node, handle] = e.target.value.split(':');
              connect(input ? { source: node, sourceHandle: handle, target: instance, targetHandle: p.id }
                : { source: instance, sourceHandle: p.id, target: node, targetHandle: handle });
              setMessage('');
            }}><option value="">{links.length ? '添加接收端…' : '待绑定 · 选择' + (input ? '来源' : '接收端')}</option>
              {Array.from(new Set(audioTicks)).map(id => <option key={id} value={id}>随 {id} 到达触发</option>)}
              {options.filter(o => !peers.includes(o.id)).map(o => <option key={o.id}>{o.id}</option>)}</select>}
          </div>;
        })}
        <footer><button disabled={busy} className="mp-primary" onClick={() => request()}>检查当前环境</button></footer>
      </>}
      {message && <p role="status">{message}</p>}
    </Modal>}
  </section>;
}
