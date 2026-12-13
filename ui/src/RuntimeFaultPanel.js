import React from 'react';
import { faultHex, faultDescription } from './runtimeFaults';

export default function RuntimeFaultPanel({ supported, ready, error, faults = [], onClear, startFailed, connected = true, labelFor, finalComplete, finalError }) {
  const active = faults.filter((fault) => fault.flags);
  return <div className="runtime-fault-panel" role="region" aria-label="组件错误地图">
    <div className="runtime-fault-summary">组件错误{finalComplete === false && <span role="alert" title={finalError}> · 最终记录不完整</span>}{!connected ? ' · 离线记录' : ''}{startFailed ? ' · 启动失败，保留诊断连接' : ''} · {supported
      ? (ready ? `${active.length} 个实例` : '正在读取') : '端点未提供错误地图'}
      {error && <span role="alert"> · 读取失败，保留上次状态：{error}</span>}
    </div>
    <div className="runtime-fault-list">{faults.filter((fault) => fault.flags || fault.count).map((fault) => (
      <div key={fault.index} className={`runtime-fault-row ${fault.flags ? 'runtime-fault-active' : ''}`}>
        <div className="runtime-fault-copy">
          <div className="runtime-fault-name" title={fault.node}><strong>{(labelFor && labelFor(fault)) || fault.node || `未映射实例 #${fault.instance_index}`}</strong> · {fault.flags ? (connected ? '当前错误' : '最后记录') : '历史错误'}</div>
          <div className="runtime-fault-detail" title={`${faultHex(fault.flags || fault.last_flags)} · ${faultDescription(fault)} · 错误码 ${fault.code} · ${fault.count} 次 · 帧 ${fault.frame_index}`}>
            {faultHex(fault.flags || fault.last_flags)} · {faultDescription(fault)} · 错误码 {fault.code} · {fault.count} 次 · 帧 {fault.frame_index}
          </div>
        </div>
        {!!fault.flags && connected && onClear && <button onClick={() => onClear(fault)}>请求清除</button>}
      </div>
    ))}</div>
  </div>;
}
