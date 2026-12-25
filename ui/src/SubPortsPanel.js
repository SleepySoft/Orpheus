import React, { useEffect, useRef, useState } from 'react';
import { isSubRef } from './graphUtils';
import { canEditDesignParameter, isInitializationParameter } from './interfaceModel';
import { t as $t } from './i18n';

/**
 * Interface port editor shown in subcomponent views: list external ports and
 * add/remove them. Each port maps to an internal atomic node's port.
 */
export default function SubPortsPanel({
  sub, viewNodes, onAddPort, onRemovePort, onAddParameter, onRemoveParameter,
  highlightedExport, onSelectExport, onChangePortRole, visible = true,
}) {
  const [direction, setDirection] = useState('input');
  const [mapsTo, setMapsTo] = useState('');
  const [paramDirection, setParamDirection] = useState('input');
  const [paramMapsTo, setParamMapsTo] = useState('');
  const highlightedRef = useRef(null);

  useEffect(() => {
    if (!visible || !highlightedExport || !highlightedRef.current) return;
    highlightedRef.current.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }, [highlightedExport, visible]);

  const options = [];
  for (const n of viewNodes) {
    for (const p of n.data.ports || []) {
      if (['resolved', 'conflict'].includes(p.resolution?.status) && p.direction === direction)
        options.push(`${n.id}:${p.id}`);
    }
  }
  const validMapsTo = options.includes(mapsTo);

  const parameterOptions = [];
  for (const n of viewNodes) {
    if (isSubRef(n.data.component)) continue;
    for (const p of n.data.parameters || []) {
      const allowed = paramDirection === 'input'
        ? canEditDesignParameter(p, n.data) && !p.affects_signature
        : p.control_source && (p.readback || p.kind === 'probe' || p.kind === 'state');
      if (allowed) parameterOptions.push({ value: `${n.id}:${p.id}`, schema: p });
    }
  }

  return (
    <div className="subports">
      <h4>{$t("模块对外端口")}</h4>
      {sub.ports.length === 0 && <p className="muted">{$t("尚无端口。添加端口后上层才能连线。")}</p>}
      {sub.ports.map((p) => (
        <div
          key={`${p.id}-${highlightedExport?.kind === 'audio' && highlightedExport.id === p.id ? highlightedExport.nonce : 'idle'}`}
          ref={highlightedExport?.kind === 'audio' && highlightedExport.id === p.id ? highlightedRef : null}
          className={`subport-row audio-export-row ${highlightedExport?.kind === 'audio' && highlightedExport.id === p.id ? 'export-highlight' : ''}`}
        >
          <button type="button" className="subport-locate"
            title={$t("定位内部端口 {0}", [p.maps_to])}
            aria-pressed={highlightedExport?.kind === 'audio' && highlightedExport.id === p.id}
            onClick={() => onSelectExport('audio', p.id)}>
          <span className={`subport-dir ${p.direction}`}>
            {p.direction === 'input' ? $t('入') : $t('出')}
          </span>
          <span className="subport-id">{p.id}</span>
          <span className="subport-maps">→ {p.maps_to}</span>
          </button>
          <select aria-label={`${$t("端口呈现")} ${p.id}`} value={p.ui_role || "primary"}
            disabled={sub.read_only || !onChangePortRole}
            onChange={(e) => onChangePortRole?.(p.id, e.target.value)}>
            <option value="primary">{$t("主端口")}</option>
            <option value="auxiliary">{$t("辅助端口")}</option>
          </select>
          <button type="button" className="subport-del" title={$t("删除端口")}
            onClick={(event) => onRemovePort(p.id, event.currentTarget.ownerDocument.defaultView)}>
            ×
          </button>
        </div>
      ))}
      <div className="subport-add">
        <select value={direction} onChange={(e) => { setDirection(e.target.value); setMapsTo(''); }}>
          <option value="input">{$t("输入")}</option>
          <option value="output">{$t("输出")}</option>
        </select>
        <select value={validMapsTo ? mapsTo : ''} onChange={(e) => setMapsTo(e.target.value)}>
          <option value="">{$t("映射到…")}</option>
          {options.map((o) => (
            <option key={o} value={o}>
              {o}
            </option>
          ))}
        </select>
        <button disabled={!validMapsTo} onClick={() => { onAddPort(direction, mapsTo); setMapsTo(''); }}>
          {$t("添加")}
        </button>
      </div>
      <h4>{$t("模块公开参数")}</h4>
      {(sub.public_parameters || []).length === 0 && <p className="muted">{$t("尚无公开参数。")}</p>}
      {(sub.public_parameters || []).map((p) => (
        <div
          key={`${p.id}-${highlightedExport?.kind === 'control' && highlightedExport.id === p.id ? highlightedExport.nonce : 'idle'}`}
          ref={highlightedExport?.kind === 'control' && highlightedExport.id === p.id ? highlightedRef : null}
          className={`subport-row control-export-row ${highlightedExport?.kind === 'control' && highlightedExport.id === p.id ? 'export-highlight' : ''}`}
        >
          <button type="button" className="subport-locate"
            title={$t("定位内部参数 {0}", [p.maps_to])}
            aria-pressed={highlightedExport?.kind === 'control' && highlightedExport.id === p.id}
            onClick={() => onSelectExport('control', p.id)}>
          <span className={`subport-dir ${p.direction}`}>{p.direction === 'input' ? $t('参入') : $t('参出')}</span>
          <span className="subport-id">{p.id}</span>
          <span className="subport-maps">→ {p.maps_to}</span>
          <span className="subport-kind">{isInitializationParameter(p) ? $t('初始化配置') : p.direction === 'output' ? $t('观测 / 控制输出') : $t('运行期参数')}</span>
          </button>
          <button type="button" className="subport-del" title={$t("删除公开参数")}
            onClick={(event) => onRemoveParameter(p.id, event.currentTarget.ownerDocument.defaultView)}>×</button>
        </div>
      ))}
      <div className="subport-add">
        <select value={paramDirection} onChange={(e) => { setParamDirection(e.target.value); setParamMapsTo(''); }}>
          <option value="input">{$t("公开配置 / 运行期参数")}</option>
          <option value="output">{$t("控制输出")}</option>
        </select>
        <select value={paramMapsTo} onChange={(e) => setParamMapsTo(e.target.value)}>
          <option value="">{$t("映射到参数…")}</option>
          {parameterOptions.map((option) => (
            <option key={option.value} value={option.value}>{option.value}</option>
          ))}
        </select>
        <button
          disabled={!paramMapsTo}
          onClick={() => {
            const option = parameterOptions.find((candidate) => candidate.value === paramMapsTo);
            onAddParameter(paramDirection, paramMapsTo, option?.schema || {});
            setParamMapsTo('');
          }}
        >
          {$t("添加")}
        </button>
      </div>
    </div>
  );
}
