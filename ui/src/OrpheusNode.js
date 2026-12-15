import { faultHex } from './runtimeFaults';
import React from 'react';
import { createPortal } from 'react-dom';
import { Handle, Position, NodeResizer, useUpdateNodeInternals } from 'reactflow';
import { resolveShape, shapeText, CTL_PREFIX, driveHandles, DRIVE_IN, DRIVE_OUT,
  AUTO_PARAMETER_HANDLE, isParameterValueSource } from './graphUtils';
import { NODE_WIDGETS } from './nodeWidgets';
import { NodeActionsContext } from './NodeActionsContext';
import DriveSequence from './DriveSequence';
import { PLACEHOLDER_ID } from './placeholder';
import { nodeIdentity } from './identityUtils';
import { IdentityLines } from './NodeIdentity';
import { CanvasStyleContext } from './canvasStyles';
import { componentOriginLabel } from './componentAppearance';
import { interfaceState, portSignature, portOrigin, bindingStatus, accessText, canEditDesignParameter, isInitializationParameter } from './interfaceModel';

/** Custom React Flow node: ports come from the component manifest (resolved). */
export default function OrpheusNode({ id, data, selected }) {
  const [enlarged, setEnlarged] = React.useState(false);
  const canvasStyle = React.useContext(CanvasStyleContext);
  const identity = nodeIdentity({ id, data });
  const originClass = `component-${data.componentOrigin || 'unknown'}`;
  identity.tooltip += `\n归属：${componentOriginLabel(data.componentOrigin)}`;
  const interfaces = data.interfaces || interfaceState({ id, data });
  const ports = (data.ports || []).filter((port) => interfaces.exposedPorts.includes(port.id)
    || data.stepCandidatePorts?.includes(port.id));
  // 定位公开参数时临时显露对应行，不改写用户保存的显露配置。
  const visibleParameters = (data.parameters || []).filter((p) => interfaces.exposedParameters.includes(p.id)
    || (data.highlightedEndpoint?.kind === 'control' && data.highlightedEndpoint.id === p.id));
  const initializationParameters = visibleParameters.filter(isInitializationParameter);
  const runtimeParameters = visibleParameters.filter((p) => !isInitializationParameter(p));
  const visibleBulkSlots = (data.bulkSlots || []).filter((slot) => interfaces.exposedBulkSlots.includes(slot.id));
  const inputs = ports.filter((p) => p.direction === 'input');
  const outputs = ports.filter((p) => p.direction === 'output');
  const isSub = (data.component || '').startsWith('sub:');
  const isBridge = !!data.bridgeConfig;
  const isPlaceholder = data.packageType === 'placeholder' || data.component === PLACEHOLDER_ID;
  const hasReadingActions = !!data.hasNote || (data.todos || []).length > 0 || isPlaceholder;
  const blockerText = (data.blockers || [])
    .map((item) => `${item.gate || item.id}: ${item.reason}`)
    .join('\n');
  const platformTone = (() => {
    const platforms = data.platforms || [];
    if (platforms.length !== 1) return platforms.length > 1 ? 'multi' : '';
    if (platforms[0] === 'win') return 'win';
    if (platforms[0] === 'dsp') return 'dsp';
    return 'other';
  })();
  const shortName = identity.componentName;

  // Each handle is anchored to its own port row (position: relative in CSS),
  // so pins never overlap and each wire lands on a labeled, distinct pin.
  const handleStyle = { top: '50%', transform: 'translateY(-50%)' };
  const renderParameterRow = (p) => {
    const exported = data.exportedControlParameters?.[p.id];
    const initialization = isInitializationParameter(p);
    const targetAllowed = !initialization && p.bindable && canEditDesignParameter(p, data);
    const sourceAllowed = !initialization && p.control_source && p.access !== 'write';
    const exportedClass = !exported ? '' : initialization ? 'export-config-pin'
      : `export-control-pin ${exported.direction === 'input' ? 'export-control-input' : 'export-control-output'}`;
    const highlighted = data.highlightedEndpoint?.kind === 'control' && data.highlightedEndpoint.id === p.id;
    return (
      <div key={p.id} data-parameter={p.id}
        className={`port-row ${initialization ? 'initial-config-row' : 'ctl-row'} ${p.control_source && !p.bindable ? 'src' : ''} ${exportedClass} ${highlighted ? 'export-endpoint-highlight' : ''}`}
        onClick={exported ? (event) => revealExport(event, 'control', exported.id) : undefined}
        title={exported ? `公开${initialization ? '初始化配置' : '运行期参数'} ${exported.id}：点击定位接口定义` : undefined}>
        {(targetAllowed || interfaces.connectedControlTargets?.includes(p.id)) && (
          <Handle type="target" position={Position.Left} id={`${CTL_PREFIX}${p.id}`}
            isConnectable={!!targetAllowed} className={exported && !initialization ? 'export-control-handle' : ''}
            style={{ ...handleStyle, left: exported && !initialization ? -50 : -11 }} />
        )}
        <span className="ctl-name">{p.name || p.id}</span>
        <span className="shape-badge">
          {shapeText(resolveShape(p.shape || [], data.params, { parameters: data.parameters }))}
        </span>
        {initialization && <span className="initial-config-badge">初始化</span>}
        {(sourceAllowed || interfaces.connectedControlSources?.includes(p.id)) && (
          <Handle type="source" position={Position.Right} id={`${CTL_PREFIX}${p.id}`}
            isConnectable={!!sourceAllowed} className={exported && !initialization ? 'export-control-handle' : ''}
            style={{ ...handleStyle, right: exported && !initialization ? -50 : -11 }} />
        )}
      </div>
    );
  };

  const channelBadge = (p) => {
    const signature = portSignature(p, data);
    const detail = data.portResolution?.message || portOrigin(p);
    const resolved = ['resolved', 'conflict'].includes(p.resolution?.status);
    const compactSignature = data.portResolution?.status === 'blocked' ? '未校验'
      : data.portResolution?.status === 'error' ? '解析失败'
        : p.resolution?.status === 'conflict' ? '约束冲突'
          : p.type === 'trigger' ? '触发 · 无 PCM'
            : resolved ? `${p.channels}ch · ${p.frames}帧 · ${p.sample_format}` : '接口校验中';
    return <span className={`ch-badge${p.type === 'trigger' ? ' trigger-signature' : ''}`}
      title={detail ? `${signature}\n${detail}` : signature}>
      {canvasStyle.id === 'compact' ? compactSignature
        : data.portResolution?.status === 'error' && p.type !== 'trigger' ? '解析失败' : signature}
    </span>;
  };
  const unresolvedLabel = data.portResolution?.status === 'error' ? '解析失败'
    : data.portResolution?.status === 'blocked' ? '未校验' : '解析中';


/**
 * Noise-detector node status: inspect last readback probes and map to a
 * visual alert state. Pure observation - this component never processes
 * audio itself, so "coloring" is the only UI feedback the user asked for.
 */
function noiseStatusClass(data) {
  const probe = data.probe;
  if (!probe) return '';
  const comp = data.component || '';
  let level = 0;
  const clicks = probe.clicks ?? 0;
  if (clicks > 0) level = Math.max(level, 2);
  const inc = (lv) => { level = Math.max(level, lv); };

  if (comp === 'orpheus.builtin.noise_detector_ab') {
    const thd = probe.thd_n_db;
    const ratio = probe.noise_ratio ?? 0;
    if (ratio > 0.15) inc(2); else if (ratio > 0.03) inc(1);
    if (typeof thd === 'number') {
      if (thd > -30) inc(2); else if (thd > -50) inc(1);
    }
  } else if (comp === 'orpheus.builtin.noise_detector') {
    const flat = probe.flatness ?? 0;
    if (flat > 0.55) inc(2); else if (flat > 0.3) inc(1);
  } else if (comp === 'orpheus.builtin.noise_detector_nlms') {
    const res = probe.residue_db;
    const ratio = probe.noise_ratio ?? 0;
    if (ratio > 0.15) inc(2); else if (ratio > 0.03) inc(1);
    if (typeof res === 'number') {
      if (res > -15) inc(2); else if (res > -35) inc(1);
    }
  } else {
    return '';
  }
  return level >= 2 ? 'node-alert-danger' : level === 1 ? 'node-alert-warn' : '';
}

const BodyWidget = NODE_WIDGETS[data.component];
  const { showResources, showNodeReading, showControlLinks, revealSubExport, driveEditable } = React.useContext(NodeActionsContext);
  const updateNodeInternals = useUpdateNodeInternals();
  const executionHandles = driveHandles(data, data.flowMode);
  const handleSignature = [
    ...executionHandles,
    ...ports.map((port) => `audio:${port.direction}:${port.id}:${data.exportedAudioPorts?.[port.id]?.id || ''}`),
    ...visibleParameters
      .map((parameter) => `control:${parameter.control_source ? 'source' : ''}:${parameter.bindable ? 'target' : ''}:${parameter.id}:${data.exportedControlParameters?.[parameter.id]?.id || ''}`),
    ...(interfaces.connectedControlSources || []).map((id) => `connected-source:${id}`),
    ...(interfaces.connectedControlTargets || []).map((id) => `connected-target:${id}`),
  ].join('|');

  React.useEffect(() => {
    updateNodeInternals(id);
  }, [handleSignature, hasReadingActions, id, showControlLinks, canvasStyle.id, updateNodeInternals]);

  const sequenceHandles = data.driveSequence?.steps.map((step) => step.id).join('|');
  React.useEffect(() => {
    updateNodeInternals(id);
  }, [id, sequenceHandles, updateNodeInternals]);

  // compiled rate badge, e.g. "48kHz" or "24kHz ÷2" (visible time tree)
  // 时钟源（信号/扫频/设备/wav 输入）显示 ⏱ 徽标：图采样率以它为准
  const clockSource = !!data.clockSource;
  const driveDots = (
    <span className="drive-domain-dots" aria-label="声明的驱动归属">
      {(data.driveMemberships || []).map((domain) => (
        <span key={domain.id} className="drive-domain-dot" title={domain.label}
          style={{ backgroundColor: domain.color }} />
      ))}
    </span>
  );
  const driveRouting = executionHandles.map((handle) => (
    <Handle key={handle} type={handle === DRIVE_IN ? 'target' : 'source'}
      position={handle === DRIVE_IN ? Position.Top : Position.Right} id={handle}
      className="legacy-drive-pin"
      title={handle === DRIVE_IN ? '驱动入口' : '驱动出口'}
      isConnectable={!!driveEditable && (handle === DRIVE_IN || clockSource)}
      isConnectableStart={!!driveEditable && handle === DRIVE_OUT && clockSource}
      isConnectableEnd={!!driveEditable && handle === DRIVE_IN}
      style={handle === DRIVE_OUT && !clockSource ? { opacity: 0 } : undefined} />
  ));
  const rateBadge = (() => {
    const r = data.rate;
    if (!r || !r.sample_rate) {
      return clockSource ? (
        <span className="clock-badge" title="时钟源（图采样率以它为准）">⏱ 时钟源</span>
      ) : null;
    }
    const khz = r.sample_rate % 1000 === 0 ? `${r.sample_rate / 1000}k` : `${(r.sample_rate / 1000).toFixed(1)}k`;
    const txt = `${khz}Hz${r.divisor > 1 ? ` ÷${r.divisor}` : ''}`;
    if (clockSource) {
      return (
        <span className="clock-badge" title={`时钟源：图采样率 ${r.sample_rate} Hz（以它为准），分频比 ${r.divisor}`}>
          ⏱ {txt}
        </span>
      );
    }
    return (
      <span className="rate-badge" title={`采样率 ${r.sample_rate} Hz，块量子 ${r.frames} 帧，分频比 ${r.divisor}`}>
        {txt}
      </span>
    );
  })();

  const revealExport = (event, kind, id) => {
    if (!data.exportSubId) return;
    event.stopPropagation();
    revealSubExport(data.exportSubId, kind, id);
  };

  const renderRow = (p, isInput) => {
    const exported = data.exportedAudioPorts?.[p.id];
    const highlighted = data.highlightedEndpoint?.kind === 'audio' && data.highlightedEndpoint.id === p.id;
    return (
      <div
        key={p.id}
        data-port={p.id}
        className={`port-row audio-port-row ${exported ? `export-pin ${exported.direction === 'input' ? 'export-input' : 'export-output'}` : ''} ${highlighted ? 'export-endpoint-highlight' : ''}`}
        onClick={exported ? (event) => revealExport(event, 'audio', exported.id) : undefined}
        title={[
          `${p.id} · ${portSignature(p, data)}`, portOrigin(p),
          p.process === true ? '上游交付到此输入时触发处理' : '',
          p.drive_port_no !== undefined ? `驱动出口 ${p.drive_port_no}${p.drive_divide !== undefined ? ` · 设计 1/${p.drive_divide}` : ''}` : '',
          p.host_binding ? bindingStatus(p, data) : '',
          exported ? `导出${exported.direction === 'input' ? '输入' : '输出'} ${exported.id}：点击定位接口定义` : '',
        ].filter(Boolean).join('\n')}
      >
      {isInput && (
        <Handle
          type="target"
          position={Position.Left}
          id={p.id}
          className={`${exported ? 'export-handle' : ''} ${data.stepCandidatePorts?.includes(p.id) ? 'drive-step-candidate' : ''}`}
          style={{ ...handleStyle, left: exported ? -50 : -11 }}
        />
      )}
      <span className="port-name">{p.id}</span>
      {p.process === true && <small title="上游交付到此输入时触发处理">驱动入</small>}
      {p.drive_port_no !== undefined && (
        <small title="驱动出口编号，不代表调用顺序">
          驱动 {p.drive_port_no}{p.drive_divide !== undefined ? ` · 设计 1/${p.drive_divide}` : ''}
        </small>
      )}
      {channelBadge(p)}
      {p.host_binding && <small>{bindingStatus(p, data)}</small>}
      {!isInput && (
        <Handle
          type="source"
          position={Position.Right}
          id={p.id}
          className={exported ? 'export-handle' : ''}
          style={{ ...handleStyle, right: exported ? -50 : -11 }}
        />
      )}
      </div>
    );
  };

  const resourceButton = !data.missing && showResources && (
    <button type="button" className="node-info-btn nodrag nopan"
      title="浏览组件资源（源码 / YAML / 说明）" aria-label="浏览组件资源"
      onClick={(event) => {
        event.stopPropagation();
        showResources(data.component, { id, label: data.label, component: data.component, params: data.params || {} });
      }}
      onDoubleClick={(event) => event.stopPropagation()}>
      ‹/›
    </button>
  );
  if (data.component === 'orpheus.builtin.task_source') {
    const connectionHint = data.flowMode !== 'task_sequence'
      ? '请在工程设置中启用显式驱动'
      : executionHandles.includes(DRIVE_OUT) ? '从紫色驱动出口连接目标驱动入口'
        : '从 out 触发口连接目标驱动入口';
    return (
      <div className={`drive-source-marker ${originClass} ${selected ? 'selected' : ''}`}
        aria-label={`纯驱动源：${data.label}`}
        title={`${identity.tooltip}\n纯触发标记，不传输PCM；${connectionHint}`}>
        {!!data.runtimeFaults?.length && <span className="runtime-node-fault-badge" title={data.runtimeFaults.map((f) => `${f.node}：${faultHex(f.flags)}，错误码 ${f.code}`).join('\n')}>!</span>}
      {driveRouting}
        <span className="drive-source-symbol">↗</span>
        <div className="drive-source-identity">
          <IdentityLines node={{ id, data }} />
          {driveDots}
          <div className="drive-source-caption">纯触发 · {data.params?.frequency_hz ?? 100} Hz</div>
          <div className="drive-source-caption">{connectionHint}</div>
        </div>
        {resourceButton}
        {(data.ports || []).filter((port) => port.direction === 'output')
          .map((port) => renderRow(port, false))}
      </div>
    );
  }

  const audioSource = clockSource && (data.ports || []).some((port) => port.direction === 'output' && port.type === 'audio');
  const hostBuffer = data.component === 'orpheus.builtin.host_audio';
  const hostOutput = hostBuffer && Number(data.params?.mode ?? 0) === 1;
  const bufferPort = (data.ports || []).find((port) => port.direction === (hostOutput ? 'input' : 'output') && port.type === 'audio');
  const sourceFrames = bufferPort?.resolution ? bufferPort.frames : null;
  const sourceChannels = bufferPort?.resolution ? bufferPort.channels : null;
  const bufferSize = `${typeof sourceChannels === 'number' ? sourceChannels : unresolvedLabel}ch × ${
    typeof sourceFrames === 'number' ? sourceFrames : unresolvedLabel}帧`;
  const hostFormat = `交错 ${bufferPort?.resolution ? bufferPort.sample_format : unresolvedLabel} · 独立驱动 · 生成代码含适配 TODO`;

  return (
    <>
      {selected && (
        <NodeResizer
          isVisible={selected && !data.editorReadOnly}
          minWidth={canvasStyle.minWidth}
          minHeight={canvasStyle.minHeight}
          color="#4cc9f0"
        />
      )}
      <div className={`orpheus-node audio-node ${originClass} ${audioSource ? 'audio-drive-source' : ''} ${showControlLinks ? 'control-mode' : ''} ${selected ? 'selected' : ''} ${isSub ? 'sub' : ''} ${isBridge ? 'bridge-config-node' : ''} ${data.missing ? 'missing' : ''} ${platformTone ? `platform-${platformTone}` : ''} ${noiseStatusClass(data)} ${data.runtimeFaults?.length ? 'runtime-node-fault' : ''}`}>
      {driveRouting}
      <div className="node-header">
        <div className="node-title" title={identity.tooltip}>
          <span className="identity-key">工程用途</span><span className="identity-value">{identity.purpose}</span>
        </div>
        <div className="node-subtitle" title={identity.tooltip}>
          <span className="identity-key">组件名称</span><span className="identity-value">{shortName}</span>
        </div>
        <div className="node-indicators"><div className="node-status-items">
          {driveDots}
          {data.missing && (
            <span className="missing-badge" title="该组件已被删除：请删除此节点或重新创建组件">
              组件缺失
            </span>
          )}
          {isPlaceholder && (
            <span className="placeholder-badge" title={blockerText || '该算法尚未完成蒸馏'}>
              待蒸馏
            </span>
          )}
          {rateBadge}
          {(data.portResolution?.status === 'error' || data.portResolution?.diagnostics?.length > 0) && (
            <span className="missing-badge" title={data.portResolution.message
              || data.portResolution.diagnostics.map((item) => item.message).join('\n')}>接口异常</span>
          )}
          {Array.isArray(data.alters) && data.alters.length > 0 && (
            <span
              className="alter-badge"
              title={`替代组：与 ${data.alters.join('、')} 占同一逻辑槽位，按目标平台（工程设置 target）激活其一，未激活成员不参与编译`}
            >
              ⚯ 替代组
            </span>
          )}
          {Array.isArray(data.platforms) && data.platforms.length > 0 && (
            <span className={`platform-badge platform-badge-${platformTone}`} title={`适用平台：${data.platforms.join(' / ')}`}>
              {data.platforms.map((platform) => platform.toUpperCase()).join('/')}
            </span>
          )}
        </div>
        {hasReadingActions && <div className="node-reading-shortcuts">
          {data.hasNote && <button type="button" className="note-badge node-reading-badge nodrag nopan"
            title="弹窗阅读节点笔记" aria-label="阅读节点笔记"
            onClick={(event) => { event.stopPropagation(); showNodeReading(id, 'notes', event.currentTarget.ownerDocument); }}
            onDoubleClick={(event) => event.stopPropagation()}>📝 笔记</button>}
          {((data.todos || []).length > 0 || isPlaceholder) && <button type="button"
            className="placeholder-badge node-reading-badge nodrag nopan" title="弹窗阅读节点 TODO" aria-label="阅读节点 TODO"
            onClick={(event) => { event.stopPropagation(); showNodeReading(id, 'todos', event.currentTarget.ownerDocument); }}
            onDoubleClick={(event) => event.stopPropagation()}>TODO</button>}
        </div>}
        </div>
        {noiseStatusClass(data) && (
          <span className="node-alert-dot" title="??????" />
        )}
        {data.missing && data.params && data.params.note ? (
          <div className="node-note" title={data.params.note}>
            {data.params.note}
          </div>
        ) : null}
        <div className="node-actions">
          {resourceButton}
          {BodyWidget && (
            <button
              className="monitor-enlarge"
              title="放大监控界面"
              onClick={(e) => {
                e.stopPropagation();
                setEnlarged(true);
              }}
            >
              ⤢
            </button>
          )}
        </div>
      </div>
      {(audioSource || (hostBuffer && ports.length > 0)) && (
        <div className="source-buffer-summary" title={hostBuffer
          ? '纯宿主音频缓冲，不产生驱动；宿主在实际Task调用边界交付或读取完整交错f32块'
          : 'PCM输出绑定与驱动入口相互独立；输入供数由具体源决定'}>
          <span>{hostBuffer ? hostOutput ? '输出 Buffer' : '输入 Buffer' : '音频 Buffer'}</span>
          <strong title={bufferSize}>{bufferSize}</strong>
          {hostBuffer && (data.ports || []).filter((port) => port.host_binding).map((port) => {
            const status = bindingStatus(port, data);
            return <small key={port.id} title={status}>{status}</small>;
          })}
          {hostBuffer && <small title={hostFormat}>{hostFormat}</small>}
          {data.component === 'orpheus.builtin.buffer_source' && <small
            title="宿主交付与驱动独立；此界面不提交 PCM">宿主交付与驱动独立；此界面不提交 PCM</small>}
        </div>
      )}
      <div className="node-body">
        <div className="node-ports inputs">{inputs.map((p) => renderRow(p, true))}</div>
        <div className="node-ports outputs">{outputs.map((p) => renderRow(p, false))}</div>
      </div>
      {data.driveSequence && <DriveSequence sequence={data.driveSequence} readOnly={data.editorReadOnly} />}
      {/* 参数显露不授予控制权限；已有旧线保留不可连接锚点。 */}
      {initializationParameters.length > 0 && <div className="node-initial-config">
        <div className="initial-config-title">初始化配置</div>
        {initializationParameters.map(renderParameterRow)}
      </div>}
      {runtimeParameters.length > 0 && <div className="node-controls">
        <div className="control-dock-title">运行期接口</div>
        {showControlLinks && isParameterValueSource(data.component) && <div className="port-row ctl-row src">
          <span className="ctl-name">按目标类型连接</span>
          <Handle type="source" position={Position.Right} id={AUTO_PARAMETER_HANDLE} style={{ ...handleStyle, right: -11 }} />
        </div>}
        {runtimeParameters.map(renderParameterRow)}
      </div>}
      {visibleBulkSlots.length > 0 && <div className="node-bulk-interfaces">
        {visibleBulkSlots.map((slot) => (
          <div className="port-row bulk-interface-row" key={slot.id}>
            Buffer：{slot.name || slot.id} · {accessText(slot)}
          </div>
        ))}
      </div>}
      {BodyWidget && <BodyWidget data={data} />}
        {enlarged &&
          createPortal(
            <div className="monitor-overlay" onClick={() => setEnlarged(false)}>
              <div className="monitor-panel" onClick={(e) => e.stopPropagation()}>
                <div className="monitor-title">
                  <span>
                    工程用途：{identity.purpose} <span className="muted"> · 组件名称：{shortName}</span>
                  </span>
                  <button className="danger" onClick={() => setEnlarged(false)}>
                    × 关闭
                  </button>
                </div>
                <BodyWidget data={data} large />
              </div>
            </div>,
            document.body
          )}
      </div>
    </>
  );
}
