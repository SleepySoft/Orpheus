import React, { useState } from 'react';
import { createPortal } from 'react-dom';
import { Handle, Position } from 'reactflow';
import { isSubRef, resolveExprValue } from './graphUtils';
import { checkModelPorts, downloadModel } from './api';
import { bulkDraftValues, endpointOptions, environmentName, kindLabel, modelKinds, portBindings, portSpec, savedPort, switchEnvironment } from './modelPorts';
import { bulkDescriptor, bulkDimension } from './interfaceModel';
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
  const bulk = type === 'bulk';
  const tick = type === 'trigger' && direction === 'input';
  const options = endpointOptions(view.nodes, direction, type);
  const meta = port?.model_port;
  const inputs = sub.ports.filter(p => p.model_port && p.type === 'audio' && p.direction === 'input');
  const existingCount = port?.channels * port?.block_size;
  const [d, set] = useState(() => ({
    type, direction, id: port?.id || '', name: meta?.name || '',
    mode: meta?.drive?.mode || 'active', release: !!(edit.release || meta?.release),
    snapshots: { request: meta?.release?.request, response: meta?.release?.response },
    source: meta?.release?.source || '', target: meta?.release?.target || '',
    maps_to: port?.maps_to === '@entry:in' ? '@publish:inputs'
      : port?.maps_to || (tick && inputs.length ? '@publish:inputs' : '@unbound:port'),
    channels: port?.channels || (bulk ? 1 : 2), sample_rate: meta?.drive?.reference_rate || port?.sample_rate || doc.sample_rate || 48000,
    block_size: meta?.drive?.period_frames || port?.block_size || (bulk ? 1 : doc.block_size || 128),
    logical_type:port?.logical_type,
    logical_layout:port?.logical_layout,
    axes:port?.axes,
    shape:port?.shape,
    semantic: port?.semantic || (bulk ? ((port?.channels || 1) * (port?.block_size || 1) > 1 ? 'vector' : 'scalar') : undefined),
    shapeText: port?.shape?.join('×') || (port?.channels && port.block_size ? String(port.channels * port.block_size) : ''),
    unit: port?.unit || '',
    initialText: JSON.stringify(meta?.initial ?? (bulk && Number.isInteger(existingCount) && existingCount > 1 && existingCount <= 1024
      ? Array(existingCount).fill(0) : 0)),
    owner: meta?.owner || '',
    kind: meta?.drive?.kind || 'periodic', requires: meta?.requires || inputs.filter(p =>
      !sub.ports.some(other => other.model_port?.requires?.includes(p.id))).map(p => p.id),
  }));
  const patch = values => set(prev => ({ ...prev, ...values }));
  const number = (key, title, max) => <label>{title}<input required type="number" min="1" max={max}
    value={d[key] || ''} onChange={e => patch({ [key]: Number(e.target.value) })} /></label>;
  const duplicate = !port && [...sub.ports, ...(sub.public_parameters || [])].some(p => p.id === d.id);
  const typedAudio = audio && (d.logical_type || Array.isArray(d.shape));
  const badAudioShape=typedAudio && Array.isArray(d.shape) && d.shape.every(Number.isSafeInteger) && Number.isSafeInteger(d.channels) && d.shape.reduce((a,b)=>a*b,1)*(d.logical_type==='complex<f32>'?2:1)!==d.channels;
  const oversized = audio && (d.channels * d.block_size > 8192 || badAudioShape || !!d.logical_layout);
  const bulkValues = bulk ? bulkDraftValues(d) : null;
  const drivers = sub.ports.filter(p => p.direction === 'input' && p.model_port?.drive);
  const invalidBulk = bulk && (!bulkValues || direction === 'input' && (drivers.length > 1 || d.owner) && !drivers.some(p => p.id === d.owner));
  const bound = !d.maps_to.startsWith('@') && sub.ports.some(p => p.id !== d.id && p.maps_to === d.maps_to);
  const form = <form onSubmit={event => {
      event.preventDefault();
      if (!editable || duplicate || bound || oversized || invalidBulk) return;
      save(savedPort(port, { ...d, ...bulkValues, name: d.name.trim() || d.id, position: edit.position || meta?.position }));
      close?.();
    }}>
      <fieldset disabled={!editable}>
        <label>端口 ID<input required pattern="[a-zA-Z_][a-zA-Z0-9_]*" readOnly={!!port} value={d.id}
          placeholder="例如 mic" onChange={e => patch({ id: e.target.value })}/></label>
        <label>显示名称<input value={d.name} placeholder={d.id} onChange={e => patch({ name: e.target.value })}/></label>
        <label>内部接点<select required value={d.maps_to} onChange={e => {
          const item = options.find(o => o.id === e.target.value);
          const data = item?.node.data;
          const channels = item ? (bulk ? bulkDimension(item.port.channels, data) : Number(resolveExprValue(item.port.channels, data.params, data))) : NaN;
          const frames = item && bulk ? bulkDimension(item.port.frames ?? item.port.block_size, data) : NaN;
          const extents = Number.isInteger(channels) && Number.isInteger(frames) && channels > 0 && frames > 0;
          const shape = item && (bulk||audio) ? bulkDescriptor(item.port, data).shape : null;
          const count = channels * frames;
          const semantic = item?.port.semantic || (count === 1 ? 'scalar' : 'vector');
          patch({ maps_to: e.target.value, ...(Number.isInteger(channels) ? { channels } : {}),
            ...(item && audio ? { logical_type:item.port.logical_type, logical_layout:item.port.logical_layout, axes:item.port.axes, semantic:item.port.semantic,
              shape:shape??undefined, unit:item.port.unit||'' } : {}),
            ...(item && bulk ? {logical_type:item.port.logical_type, logical_layout:item.port.logical_layout, axes:item.port.axes} : {}),
            ...(bulk && extents && count <= 1024 ? { block_size: frames, semantic, unit: item.port.unit || '',
              shapeText: (shape || (count === 1 ? [] : [count])).join('×'),
              initialText: JSON.stringify(semantic === 'scalar' ? 0 : Array(count).fill(0)) } : {}) });
        }}>
          <option value="@unbound:port">待连接 · 在画布接线</option>
          {tick && <option value="@publish:inputs">仅发布就绪音频</option>}
          {options.map(o => <option key={o.id}>{o.id}</option>)}
        </select></label>
        {bulk && <>
          <label>数据格式<span>{d.logical_type||'f32'} · 非 PCM · {direction === 'input' ? 'latest' : '同步发布'}</span></label>
          {d.logical_type==='complex<f32>'&&<p role="alert">当前模型状态端口仅支持实数 f32，不能绑定复数 BULK。</p>}
          {((d.logical_type && !['complex<f32>','f32'].includes(d.logical_type)) || d.logical_layout)&&
            <p role="alert">模型状态端口暂不支持此逻辑格式或布局。</p>}
          <label>数据语义<select value={d.semantic} onChange={e => {
            const semantic = e.target.value;
            patch({ semantic, ...(semantic === 'scalar' ? { channels: 1, block_size: 1, shapeText: '', initialText: '0' } : {}) });
          }}>
            <option value="scalar">标量</option><option value="vector">向量</option><option value="matrix">矩阵</option>
          </select></label>
          {d.semantic !== 'scalar' && <>
            {number('channels', '存储宽度', 128)}{number('block_size', '存储行数', 1024)}
            <label>逻辑形状<input required value={d.shapeText} placeholder={d.semantic === 'matrix' ? '例如 2×3' : '例如 6'}
              onChange={e => patch({ shapeText: e.target.value })}/></label>
            <small>形状元素数须等于存储宽度 × 行数，宽度最多 128，最多 1024 项；行主序。</small>
          </>}
          <label>单位（可选）<input maxLength={128} value={d.unit} onChange={e => patch({ unit: e.target.value })} placeholder="rpm, dB, …"/></label>
          {direction === 'input' && <>
            <label>初始值<input required value={d.initialText} onChange={e => patch({ initialText: e.target.value })}
              placeholder={d.semantic === 'scalar' ? '0' : '[0, 0, …]'}/></label>
            <label>所属驱动<select required={drivers.length > 1} value={d.owner} onChange={e => patch({ owner: e.target.value })}>
              <option value="">自动（单驱动）</option>
              {drivers.map(p => <option key={p.id} value={p.id}>{p.model_port.name || p.id} · {p.id}</option>)}
            </select></label>
            <small>最新状态输入，供数不会触发模型。环境必须绑定来源；初值用于独立模型供数。</small>
          </>}
        </>}
        {audio && d.logical_layout && <p role="alert">模型 PCM 端口暂不支持整块数据布局。</p>}
        {audio && <><label>样本格式<span>{d.logical_type||'f32'} · {d.logical_type==='complex<f32>'?'相邻 Re/Im 存储':'交错排列'}</span></label>{number('channels', typedAudio?'存储宽度':'通道数', 64)}
          {typedAudio&&<small>逻辑形状 {d.shape?.length?'['+d.shape.join('×')+']':'标量'}，每个采样瞬间。</small>}
          {badAudioShape&&<p role="alert">存储宽度与逻辑形状不一致。</p>}</>}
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
        {invalidBulk && <p role="alert">请核对形状、存储尺寸、有限 f32 初始值（数组采用 JSON 一维格式）及所属驱动。</p>}
        {oversized && <p role="alert">每块样本数（通道数 × 帧数）不能超过 8192</p>}
        {(duplicate || bound) && <p role="alert">{duplicate ? 'ID 已使用' : '内部接点已公开，请编辑已有端口'}</p>}
        <footer>{port && <button type="button" onClick={e => { remove(port.id, e.currentTarget.ownerDocument.defaultView); close?.(); }}>删除端口</button>}
          <button className="mp-primary" disabled={duplicate || bound || oversized || invalidBulk}>保存端口</button></footer>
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
          return ['audio', 'bulk', 'trigger'].includes(type) && <button key={port.id} className="mp-row" onClick={() => {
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
        <p>环境图可连接环境组件、通用组件、普通复合组件及模型实例。接好音频输入与驱动；数据输入为最新状态，不触发任务。模型实例仅公开模型端口；模型变化后，原接线保留到你主动修改。</p>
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
            {input && p.type === 'bulk' && !links.length && <small>待绑定来源 · 独立模型初值（{Array.isArray(p.model_port.initial) ? p.model_port.initial.length + ' 项' : String(p.model_port.initial)}）</small>}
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
