import React from 'react';
import { subViewKey } from './graphUtils';
import { portBindings, portSpec } from './modelPorts';

// 草稿也能显示声明。模型与环境预览成功后附上编译器核实过的实际选拍路径。
export default function ModelDriveTree({ catalog, sub, subs, views, deliveries = [], timing, edit }) {
  const bindings = sub ? [] : portBindings(subs, views.main);
  const models = sub ? [[null, sub]] : [...new Map(bindings.map(b => [b.instance, b.sub]))];
  return models.map(([instance, model]) => {
    const drives = model.ports.filter(p => p.model_port?.drive);
    const requests = model.ports.filter(p => p.model_port?.release);
    const seen = new Set();
    function branch(port) {
      if (!port) return <li role="alert">缺少目标驱动</li>;
      if (seen.has(port.id)) return <li role="alert">重复释放或循环 · {port.id}</li>;
      seen.add(port.id);
      const peers = bindings.find(b => b.instance === instance && b.p.id === port.id)?.peers;
      const inputs = port.model_port.requires || [];
      return <li key={port.id}>
        {peers?.length > 0 && <span>{peers.join('、')} → </span>}
        {edit ? <button onClick={() => edit(port)}>{port.id}</button> : <strong>{port.id}</strong>}
        {' · ' + portSpec(port) + ' · ' + port.model_port.drive.reference_rate + ' Hz 参考速率'}
        {inputs.length > 0 && ' · 先发布 ' + inputs.join(' → ')}
        {!port.maps_to.startsWith('@') && ' → ' + port.maps_to}
        {requests.filter(r => r.model_port.release.source === port.id).map(r => {
          const target = r.model_port.release.target;
          const row = deliveries.find(d => d.from === instance + ':' + r.id && d.to === instance + ':' + target);
          // 独立模型编译使用临时实例 model；环境始终按真实实例匹配。
          const steps = timing?.model_releases?.find(d => d.instance === (sub ? 'model' : instance) && d.release === r.id)?.steps;
          const [id, outlet] = r.maps_to.split(':');
          const node = views[subViewKey(model.id)]?.nodes.find(n => n.id === id);
          const component = catalog[node?.data.component];
          const spec = component?.trigger_cadence;
          const value = key => node?.data.params?.[key] ?? component?.parameters?.find(p => p.id === key)?.default;
          const local = spec?.outlet === outlet && spec && (spec.pattern
            ? value(spec.pattern) : '÷' + value(spec.factor) + ' 相位 ' + value(spec.phase));
          const cadence = steps?.map(s => s.pattern || ('÷' + s.every + ' 相位 ' + s.phase)).join(' → ')
            || local;
          return <ul key={r.id}><li>{r.maps_to} {cadence} → {edit
            ? <button onClick={() => edit(r)}>{r.id}</button> : r.id} → 释放 {target}
            {instance && (' · ' + (!row ? '待配置交付' : row.policy === 'direct' ? '直接调用' : '外部调度 ' + row.endpoint))}
            <ul>{branch(drives.find(p => p.id === target))}</ul>
          </li></ul>;
        })}
      </li>;
    }
    return <section key={instance || model.id} className="clock-unattached" aria-label="模型驱动关系">
      <h3>{instance && instance + ' · '}{model.name} · 模型驱动关系</h3>
      {!drives.length && <p>请添加驱动输入</p>}
      <ul>{drives.filter(p => p.model_port.drive.mode !== 'triggered').map(branch)}</ul>
      {drives.filter(p => !seen.has(p.id)).map(p => <p role="alert" key={p.id}>{p.id} 未接入主动型驱动，请检查释放关系</p>)}
      {requests.filter(r => !drives.some(p => p.id === r.model_port.release.source)).map(r =>
        <p role="alert" key={r.id}>{r.id} 缺少来源驱动</p>)}
    </section>;
  });
}
