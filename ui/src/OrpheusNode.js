import { faultHex } from './runtimeFaults';
import React from 'react';
import { createPortal } from 'react-dom';
import { Handle, Position, NodeResizer, useUpdateNodeInternals } from 'reactflow';
import { resolveShape, shapeText, CTL_PREFIX, driveHandles, DRIVE_IN, DRIVE_OUT,
  AUTO_PARAMETER_HANDLE, isParameterValueSource } from './graphUtils';
import { NODE_WIDGETS } from './nodeWidgets';
import { NodeActionsContext } from './NodeActionsContext';
import DriveSequence from './DriveSequence';
import { EmitOrder, SourceTiming, instanceSourceRole } from './GraphTiming';
import { PLACEHOLDER_ID } from './placeholder';
import { nodeIdentity } from './identityUtils';
import { IdentityLines } from './NodeIdentity';
import { CanvasStyleContext } from './canvasStyles';
import { componentOriginLabel } from './componentAppearance';
import { interfaceState, portSignature, hasLogicalPort, portOrigin, bindingStatus, accessText, canEditDesignParameter, isInitializationParameter } from './interfaceModel';
import { t as $t, useLocale } from './i18n';

/** Custom React Flow node: ports come from the component manifest (resolved). */
export default function OrpheusNode({ id, data, selected }) {
  useLocale();
  const [enlarged, setEnlarged] = React.useState(false);
  const [monitorState, setMonitorState] = React.useState({});
  const monitor = { state: monitorState, setState: setMonitorState };
  const monitorComponent = React.useRef(data.component);
  React.useEffect(() => {
    if (monitorComponent.current === data.component) return;
    monitorComponent.current = data.component;
    setMonitorState({});
    setEnlarged(false);
  }, [data.component]);
  const canvasStyle = React.useContext(CanvasStyleContext);
  const minimal = canvasStyle.id === 'minimal';
  const identity = nodeIdentity({ id, data });
  const originClass = `component-${data.componentOrigin || 'unknown'}`;
  identity.tooltip += $t("\n归属：{0}", [componentOriginLabel(data.componentOrigin)]);
  const interfaces = data.interfaces || interfaceState({ id, data });
  const ports = (data.ports || []).filter((port) => interfaces.exposedPorts.includes(port.id)
    || data.stepCandidatePorts?.includes(port.id)
    || data.debugVisiblePorts?.includes(port.id)
    || (data.highlightedEndpoint?.kind === 'audio' && data.highlightedEndpoint.id === port.id));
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
  const title = identity.purpose;
  const cadence = data.triggerCadence;
  const valueOf = key => data.params?.[key] ?? data.parameters?.find(p => p.id === key)?.default;
  const beat = cadence?.pattern ? valueOf(cadence.pattern)
    : cadence?.factor && valueOf(cadence.factor) > 1
      ? '÷' + valueOf(cadence.factor) + (valueOf(cadence.phase) ? ' φ' + valueOf(cadence.phase) : '') : '';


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
        title={exported ? $t("公开{0} {1}：点击定位接口定义", [initialization ? $t('初始化配置') : $t('运行期参数'), exported.id]) : undefined}>
        {(targetAllowed || interfaces.connectedControlTargets?.includes(p.id)) && (
          <Handle type="target" position={Position.Left} id={`${CTL_PREFIX}${p.id}`}
            isConnectable={!!targetAllowed} className={exported && !initialization ? 'export-control-handle' : ''}
            style={{ ...handleStyle, left: exported && !initialization ? -50 : -11 }} />
        )}
        <span className="ctl-name">{p.name || p.id}</span>
        <span className="shape-badge">
          {shapeText(resolveShape(p.shape || [], data.params, { parameters: data.parameters }))}
        </span>
        {initialization && <span className="initial-config-badge">{$t("初始化")}</span>}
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
    const compactSignature = data.portResolution?.status === 'blocked' ? $t('未校验')
      : data.portResolution?.status === 'error' ? $t('解析失败')
        : p.resolution?.status === 'conflict' ? $t('约束冲突')
          : p.type === 'trigger' ? $t('触发 · 无 PCM')
            : (p.type === 'bulk' || hasLogicalPort(p)) ? portSignature(p, data, true)
            : resolved ? $t("{0}ch · {1}帧 · {2}", [p.channels, p.frames, p.sample_format]) : $t('接口校验中');
    const status = data.portResolution?.status;
    const classicAudio = canvasStyle.id === 'classic' && p.type === 'audio' && !hasLogicalPort(p);
    const checked = resolved && !['pending', 'blocked', 'error'].includes(status);
    const logical = p.type === 'bulk' || hasLogicalPort(p);
    return <span className={`ch-badge${p.type === 'trigger' ? ' trigger-signature' : ''}${logical ? ' logical-signature' : ''}`}
      title={detail ? `${signature}\n${detail}` : signature}>
      {classicAudio && checked ? <>
        <strong>{p.channels}ch × {$t('{0}帧', [p.frames])}</strong>{' '}
        <span>{p.resolution.status === 'conflict' ? $t('约束冲突') : p.sample_format + ' · ' + p.sample_rate + 'Hz'}</span>
      </> : classicAudio && !['blocked', 'error'].includes(status)
        ? <><span>{portSignature(p, data, true)}</span><span>{$t('连线校验中')}</span></>
        : canvasStyle.id === 'compact' || logical ? compactSignature
        : data.portResolution?.status === 'error' && p.type !== 'trigger' ? $t('解析失败') : signature}
    </span>;
  };
  const unresolvedLabel = data.portResolution?.status === 'error' ? $t('解析失败')
    : data.portResolution?.status === 'blocked' ? $t('未校验') : $t('解析中');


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
  const { showResources, showNodeReading, showControlLinks, revealSubExport, driveEditable, hoverPortTrace, leavePortTrace } = React.useContext(NodeActionsContext);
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
    <span className="drive-domain-dots" aria-label={$t("声明的驱动归属")}>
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
      title={handle === DRIVE_IN ? $t('驱动入口') : $t('驱动出口')}
      isConnectable={!!driveEditable && (handle === DRIVE_IN || clockSource)}
      isConnectableStart={!!driveEditable && handle === DRIVE_OUT && clockSource}
      isConnectableEnd={!!driveEditable && handle === DRIVE_IN}
      style={handle === DRIVE_OUT && !clockSource ? { opacity: 0 } : undefined} />
  ));
  const rateBadge = (() => {
    const r = data.rate;
    if (instanceSourceRole(data.graphTiming)) return null;
    if (!r || !r.sample_rate) {
      return clockSource ? <span className="clock-badge" title={$t("组件能供数或供拍，不代表当前实例是驱动根")}>{$t("源组件")}</span> : null;
    }
    const khz = r.sample_rate % 1000 === 0 ? r.sample_rate / 1000 + 'k' : (r.sample_rate / 1000).toFixed(1) + 'k';
    const txt = khz + 'Hz' + (r.divisor > 1 ? ' ÷' + r.divisor : '');
    return (
      <span className="rate-badge" title={$t("采样率 {0} Hz，块量子 {1} 帧，分频比 {2}", [r.sample_rate, r.frames, r.divisor])}>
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
        data-signal={p.type}
        data-conflict={p.resolution?.status === 'conflict' || undefined}
        onMouseEnter={e => !e.buttons && hoverPortTrace?.(id, p, e.currentTarget.getBoundingClientRect())}
        onMouseDown={leavePortTrace}
        onMouseLeave={leavePortTrace}
        className={`port-row audio-port-row ${exported ? `export-pin ${exported.direction === 'input' ? 'export-input' : 'export-output'}` : ''} ${highlighted ? 'export-endpoint-highlight' : ''}`}
        onClick={exported ? (event) => revealExport(event, 'audio', exported.id) : undefined}
        title={[
          `${p.id} · ${portSignature(p, data)}`, portOrigin(p),
          p.process === true ? $t('上游交付到此输入时触发处理') : '',
          p.drive_port_no !== undefined ? $t("驱动出口 {0}{1}", [p.drive_port_no, p.drive_divide !== undefined ? $t(" · 设计 1/{0}", [p.drive_divide]) : '']) : '',
          p.host_binding ? bindingStatus(p, data) : '',
          exported ? $t("导出{0} {1}：点击定位接口定义", [exported.direction === 'input' ? $t('输入') : $t('输出'), exported.id]) : '',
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
      {hoverPortTrace && <button type="button" className={'port-trace-badge nodrag nopan'+(exported || data.component?.startsWith('sub:')?' exposed':'')}
        aria-label={$t('追踪端口 ')+p.id} title={$t('悬停预览，点击固定追踪')} onClick={e=>{e.stopPropagation();hoverPortTrace(id,p,e.currentTarget.parentElement.getBoundingClientRect(),true);}}
        onBlur={leavePortTrace}
        onFocus={e=>hoverPortTrace(id,p,e.currentTarget.parentElement.getBoundingClientRect())}>↗</button>}

      {!isInput && <EmitOrder node={data.graphTiming} port={p.id} />}
      {p.process === true && <small className="port-drive" title={$t("上游交付到此输入时触发处理")}>{$t("驱动入")}</small>}
      {p.drive_port_no !== undefined && (
        <small className="port-drive" title={$t("驱动出口编号，不代表调用顺序")}>
          {$t("驱动")} {p.drive_port_no}{p.drive_divide !== undefined ? $t(" · 设计 1/{0}", [p.drive_divide]) : ''}
        </small>
      )}
      {minimal ? ((p.type === 'bulk' || hasLogicalPort(p)) ? <span className="minimal-ch logical-signature" title={portSignature(p, data)}>{portSignature(p, data, true)}</span>
        : p.type === 'audio' && Number.isInteger(p.channels) && p.channels > 1
          && <span className="minimal-ch">{p.channels}ch</span>) : channelBadge(p)}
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
      title={$t("浏览组件资源（源码 / YAML / 说明）")} aria-label={$t("浏览组件资源")}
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
      ? $t('请在工程设置中启用显式驱动')
      : executionHandles.includes(DRIVE_OUT) ? $t('从紫色驱动出口连接目标驱动入口')
        : $t('从 out 触发口连接目标驱动入口');
    return (
      <div className={`drive-source-marker ${originClass} ${selected ? 'selected' : ''}`}
        aria-label={$t("纯驱动源：{0}", [data.label])}
        title={$t("{0}\n纯触发标记，不传输PCM；{1}", [identity.tooltip, connectionHint])}>
        {!!data.runtimeFaults?.length && <span className="runtime-node-fault-badge" title={data.runtimeFaults.map((f) => $t("{0}：{1}，错误码 {2}", [f.node, faultHex(f.flags), f.code])).join('\n')}>!</span>}
      {driveRouting}
        <span className="drive-source-symbol">↗</span>
        <div className="drive-source-identity">
          {minimal ? <strong className="minimal-clock-name" title={identity.tooltip}>{title}</strong>
            : <IdentityLines node={{ id, data }} />}
          {data.compileCondition && <small style={{color:data.macroInactive?'#888':'#265b95'}}>{data.compileCondition}{data.macroInactive?' ('+$t('未启用')+')':''}</small>}
          {driveDots}
          <SourceTiming node={data.graphTiming} />
          <div className="drive-source-caption">{$t("纯触发 ·")} {data.params?.period_frames > 0 ? data.params.period_frames + $t(' 帧/拍') : (data.params?.frequency_hz ?? 100) + ' Hz'}</div>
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
  const bufferSize = $t("{0}ch × {1}帧", [typeof sourceChannels === 'number' ? sourceChannels : unresolvedLabel, typeof sourceFrames === 'number' ? sourceFrames : unresolvedLabel]);
  const hostFormat = $t("交错 {0} · 独立驱动 · 生成代码含适配 TODO", [bufferPort?.resolution ? bufferPort.sample_format : unresolvedLabel]);

  return (
    <>
      {selected && (
        <NodeResizer
          isVisible={selected && !data.editorReadOnly}
          minWidth={canvasStyle.minWidth}
          minHeight={canvasStyle.minHeight}
          onResizeEnd={() => updateNodeInternals(id)}
          color="#4cc9f0"
        />
      )}
      <div className={`orpheus-node audio-node ${originClass} ${audioSource ? 'audio-drive-source' : ''} ${showControlLinks ? 'control-mode' : ''} ${selected ? 'selected' : ''} ${isSub ? 'sub' : ''} ${isBridge ? 'bridge-config-node' : ''} ${data.missing ? 'missing' : ''} ${platformTone ? `platform-${platformTone}` : ''} ${noiseStatusClass(data)} ${data.runtimeFaults?.length ? 'runtime-node-fault' : ''}`}>
      {driveRouting}
      {data.compileCondition && <div style={{fontSize:10,padding:'2px 5px',color:data.macroInactive?'#777':'#265b95'}} title={data.macroInactive?$t('编译宏未启用'):$t('编译宏已启用')}>{data.compileCondition}{data.macroInactive?' ('+$t('未启用')+')':''}</div>}
      <div className="node-header">
        <div className="node-title" title={identity.tooltip}>
          {!minimal && <span className="identity-key">{$t("工程用途")}</span>}
          <span className="identity-value">{title}</span>
          {minimal && beat && <span className="minimal-beat" title={String(beat)}>{beat}</span>}
          {minimal && driveDots}
        </div>
        <div className="node-subtitle" title={identity.tooltip}>
          <span className="identity-key">{$t("组件名称")}</span><span className="identity-value">{shortName}</span>
        </div>
        <div className="node-indicators"><div className="node-status-items">
          {!minimal && driveDots}
          {data.missing && (
            <span className="missing-badge" title={$t("该组件已被删除：请删除此节点或重新创建组件")}>
              {$t("组件缺失")}
            </span>
          )}
          {isPlaceholder && (
            <span className="placeholder-badge" title={blockerText || $t('该算法尚未完成蒸馏')}>
              {$t("待蒸馏")}
            </span>
          )}
          {!minimal && rateBadge}
          {!minimal && <SourceTiming node={data.graphTiming} />}
          {(data.portResolution?.status === 'error' || data.portResolution?.diagnostics?.length > 0) && (
            <span className="missing-badge" title={data.portResolution.message
              || data.portResolution.diagnostics.map((item) => item.message).join('\n')}>{$t("接口异常")}</span>
          )}
          {Array.isArray(data.alters) && data.alters.length > 0 && (
            <span
              className="alter-badge"
              title={$t("替代组：与 {0} 占同一逻辑槽位，按目标平台（工程设置 target）激活其一，未激活成员不参与编译", [data.alters.join($t('、'))])}
            >
              {$t("⚯ 替代组")}
            </span>
          )}
          {Array.isArray(data.platforms) && data.platforms.length > 0 && (
            <span className={`platform-badge platform-badge-${platformTone}`} title={$t("适用平台：{0}", [data.platforms.join(' / ')])}>
              {data.platforms.map((platform) => platform.toUpperCase()).join('/')}
            </span>
          )}
        </div>
        {hasReadingActions && <div className="node-reading-shortcuts">
          {data.hasNote && <button type="button" className="note-badge node-reading-badge nodrag nopan"
            title={$t("弹窗阅读节点笔记")} aria-label={$t("阅读节点笔记")}
            onClick={(event) => { event.stopPropagation(); showNodeReading(id, 'notes', event.currentTarget.ownerDocument); }}
            onDoubleClick={(event) => event.stopPropagation()}>{$t("📝 笔记")}</button>}
          {((data.todos || []).length > 0 || isPlaceholder) && <button type="button"
            className="placeholder-badge node-reading-badge nodrag nopan" title={$t("弹窗阅读节点 TODO")} aria-label={$t("阅读节点 TODO")}
            onClick={(event) => { event.stopPropagation(); showNodeReading(id, 'todos', event.currentTarget.ownerDocument); }}
            onDoubleClick={(event) => event.stopPropagation()}>TODO</button>}
        </div>}
        </div>
        {noiseStatusClass(data) && (
          <span className="node-alert-dot" title={$t("检测到异常")} />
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
              title={$t("放大监控界面")}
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
      {!minimal && (audioSource || (hostBuffer && ports.length > 0)) && (
        <div className="source-buffer-summary" title={hostBuffer
          ? $t('纯宿主音频缓冲，不产生驱动；宿主在实际Task调用边界交付或读取完整交错f32块')
          : $t('PCM输出绑定与驱动入口相互独立；输入供数由具体源决定')}>
          <span>{hostBuffer ? hostOutput ? $t('输出 Buffer') : $t('输入 Buffer') : $t('音频 Buffer')}</span>
          <strong title={bufferSize}>{bufferSize}</strong>
          {hostBuffer && (data.ports || []).filter((port) => port.host_binding).map((port) => {
            const status = bindingStatus(port, data);
            return <small key={port.id} title={status}>{status}</small>;
          })}
          {hostBuffer && <small title={hostFormat}>{hostFormat}</small>}
          {data.component === 'orpheus.builtin.buffer_source' && <small
            title={$t("宿主交付与驱动独立；此界面不提交 PCM")}>{$t("宿主交付与驱动独立；此界面不提交 PCM")}</small>}
        </div>
      )}
      <div className="node-body">
        <div className="node-ports inputs">{inputs.map((p) => renderRow(p, true))}</div>
        <div className="node-ports outputs">{outputs.map((p) => renderRow(p, false))}</div>
      </div>
      {data.driveSequence && <DriveSequence sequence={data.driveSequence} readOnly={data.editorReadOnly} />}
      {/* 参数显露不授予控制权限；已有旧线保留不可连接锚点。 */}
      {initializationParameters.length > 0 && <div className="node-initial-config">
        <div className="initial-config-title">{$t("初始化配置")}</div>
        {initializationParameters.map(renderParameterRow)}
      </div>}
      {runtimeParameters.length > 0 && <div className="node-controls">
        <div className="control-dock-title">{$t("运行期接口")}</div>
        {showControlLinks && isParameterValueSource(data.component) && <div className="port-row ctl-row src">
          <span className="ctl-name">{$t("按目标类型连接")}</span>
          <Handle type="source" position={Position.Right} id={AUTO_PARAMETER_HANDLE} style={{ ...handleStyle, right: -11 }} />
        </div>}
        {runtimeParameters.map(renderParameterRow)}
      </div>}
      {visibleBulkSlots.length > 0 && <div className="node-bulk-interfaces">
        {visibleBulkSlots.map((slot) => (
          <div className="port-row bulk-interface-row" key={slot.id}>
            Buffer{$t('：')}{slot.name || slot.id} · {accessText(slot)}
          </div>
        ))}
      </div>}
      {!minimal && BodyWidget && <BodyWidget data={data} monitor={monitor} active={!enlarged} />}
        {enlarged &&
          createPortal(
            <div className="monitor-overlay" onClick={() => setEnlarged(false)}>
              <div className="monitor-panel" onClick={(e) => e.stopPropagation()}>
                <div className="monitor-title">
                  <span>
                    {$t("工程用途：")}{identity.purpose} <span className="muted"> {$t("· 组件名称：")}{shortName}</span>
                  </span>
                  <button className="danger" onClick={() => setEnlarged(false)}>
                    {$t("× 关闭")}
                  </button>
                </div>
                <BodyWidget data={data} monitor={monitor} active large />
              </div>
            </div>,
            document.body
          )}
      </div>
    </>
  );
}
