import React from 'react';
import { faultHex, faultDescription } from './runtimeFaults';
import { t as $t } from './i18n';

export default function RuntimeFaultPanel({ supported, ready, error, faults = [], onClear, startFailed, connected = true, labelFor, finalComplete, finalError }) {
  const active = faults.filter((fault) => fault.flags);
  return <div className="runtime-fault-panel" role="region" aria-label={$t("组件错误地图")}>
    <div className="runtime-fault-summary">{$t("组件错误")}{finalComplete === false && <span role="alert" title={finalError}> {$t("· 最终记录不完整")}</span>}{!connected ? $t(' · 离线记录') : ''}{startFailed ? $t(' · 启动失败，保留诊断连接') : ''} · {supported
      ? (ready ? $t("{0} 个实例", [active.length]) : $t('正在读取')) : $t('端点未提供错误地图')}
      {error && <span role="alert"> {$t("· 读取失败，保留上次状态：")}{error}</span>}
    </div>
    <div className="runtime-fault-list">{faults.filter((fault) => fault.flags || fault.count).map((fault) => (
      <div key={fault.index} className={`runtime-fault-row ${fault.flags ? 'runtime-fault-active' : ''}`}>
        <div className="runtime-fault-copy">
          <div className="runtime-fault-name" title={fault.node}><strong>{(labelFor && labelFor(fault)) || fault.node || $t("未映射实例 #{0}", [fault.instance_index])}</strong> · {fault.flags ? (connected ? $t('当前错误') : $t('最后记录')) : $t('历史错误')}</div>
          <div className="runtime-fault-detail" title={$t("{0} · {1} · 错误码 {2} · {3} 次 · 帧 {4}", [faultHex(fault.flags || fault.last_flags), faultDescription(fault), fault.code, fault.count, fault.frame_index])}>
            {faultHex(fault.flags || fault.last_flags)} · {faultDescription(fault)} {$t("· 错误码")} {fault.code} · {fault.count} {$t("次 · 帧")} {fault.frame_index}
          </div>
        </div>
        {!!fault.flags && connected && onClear && <button onClick={() => onClear(fault)}>{$t("请求清除")}</button>}
      </div>
    ))}</div>
  </div>;
}
