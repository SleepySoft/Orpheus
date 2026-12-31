import React from 'react';
import ParamField from './widgets';
import { NodeTodos, isRunnablePlaceholder } from './TodoPanel';
import { interfaceState, accessText, canEditParameter, canEditDesignParameter, isInitializationParameter, portSignature, portOrigin, bindingStatus } from './interfaceModel';
import { isHostDeliveryStatus } from './graphUtils';
import { t as $t } from './i18n';

// Universal params (channel count, sample rate, ...) always go on top,
// separated from component-specific params.
const UNIVERSAL_IDS = new Set(['channels', 'sample_rate']);
const isUniversalParam = (p) => p.affects_signature || UNIVERSAL_IDS.has(p.id);

/** 参数的完整声明信息默认收进悬停提示，常驻区只留 id 与非默认特性的徽章。 */
const parameterMeta = (schema) => [
  schema.id,
  schema.type,
  accessText(schema),
  schema.update_policy && $t("更新 {0}", [schema.update_policy]),
  `shape ${JSON.stringify(schema.shape || [])}`,
].filter(Boolean).join(' · ');

const parameterBadges = (schema, node) => {
  const hostDelivery = isHostDeliveryStatus(schema, node.data);
  return [
    !canEditParameter(schema) && !hostDelivery ? $t('只读') : null,
    schema.readback ? $t('回读') : null,
    schema.bindable ? $t('可绑定') : null,
    schema.control_source ? $t('控制源') : null,
    isInitializationParameter(schema) ? $t('重启生效') : null,
  ].filter(Boolean);
};

/** Right-hand panel: edit the selected node's parameters per its manifest schema. */
export default function ParamPanel({
  node,
  viewKey,
  onParamChange,
  onTodosChange,
  todosReadOnly,
  onNodeNoteChange,
  onRead,
  nodeNotes,
  onDeleteNode,
  tasks,
  onTaskChange,
  flowMode,
  ctx,
  onInterfaceChange,
  heading = true,
  structureEditable = true, canLiveEdit = () => false,
  runtimeRunning = false, runtimeValue = () => null, refreshRuntime,
}) {
  if (!node) {
    return (
      <div className="sidebar">
        <h3>{$t("组件属性")}</h3>
        <p className="muted">{$t("在画布中选择组件，查看和编辑该实例的参数；从左侧拖入组件可添加实例。")}</p>
      </div>
    );
  }

  const { params, parameters } = node.data;
  const noteKey = viewKey === 'main' ? node.id : `${viewKey}/${node.id}`;
  const nodeNote = nodeNotes?.[noteKey] || '';

  const schemaIds = new Set((parameters || []).map((p) => p.id));
  const extraKeys = Object.keys(params || {}).filter((k) => !schemaIds.has(k));
  const ordered = [...(parameters || []).filter(isUniversalParam), ...(parameters || []).filter((p) => !isUniversalParam(p))];
  const initialization = ordered.filter(isInitializationParameter);
  const runtime = ordered.filter((p) => !isInitializationParameter(p) && canEditDesignParameter(p, node.data));
  const observations = ordered.filter((p) => !isInitializationParameter(p) && !canEditDesignParameter(p, node.data));
  const interfaces = node.data.interfaces || interfaceState(node);
  // 自定义控件可经 ctx.nodeData 读取兄弟参数（如 n_way_mux 的 inputs 路数）。
  const widgetCtx = ctx ? { ...ctx, nodeData: node.data } : { nodeData: node.data };
  const portIssues = node.data.portResolution?.status === 'error'
    || node.data.portResolution?.status === 'blocked'
    || (node.data.portResolution?.diagnostics || []).length > 0;

  /** 显露开关是低频操作，收成元数据行末尾的小切换，不再独占一行。 */
  const exposureToggle = (field, id, locked = false, required = false) => (
    <label className="iface-expose"
      title={required ? $t('主端口始终显露') : locked ? $t('已连接/已导出，不可取消') : $t('在图上显示此接口；显露不改变访问或控制权限')}>
      <input type="checkbox" aria-label={$t("显露 {0}:{1}", [field, id])}
        checked={(interfaces[field] || []).includes(id)} disabled={locked || required}
        onChange={(event) => onInterfaceChange?.(field, id, event.target.checked)} />
      {$t("显露")}
    </label>
  );

  const renderField = (schema) => {
    const hostDelivery = isHostDeliveryStatus(schema, node.data);
    const runtime = runtimeRunning ? runtimeValue(schema.id) : null;
    const designValue = params?.[schema.id] ?? schema.default;
    const command = schema.kind === 'command';
    return (
      <div key={schema.id} className="declared-interface" data-interface={`parameter:${schema.id}`}>
        {runtimeRunning && !runtime?.ready && !command
          ? <div className="param-field readonly">
              <label>{schema.name || schema.id}</label>
              <span role="status">{$t('实时值未确认')}{runtime?.error ? ': ' + runtime.error : ''}</span>
            </div>
          : <ParamField schema={schema}
              value={runtimeRunning && runtime?.ready ? runtime.value
                : hostDelivery ? node.data.probe?.[schema.id]
                : canEditParameter(schema) ? designValue
                : node.data.probe?.[schema.id] ?? designValue}
              disabled={!canEditDesignParameter(schema, node.data) || (!structureEditable && !canLiveEdit(schema.id))}
              disabledLabel={hostDelivery ? $t('宿主交付') : $t('只读')}
              onChange={onParamChange} ctx={widgetCtx} />}
        {runtimeRunning && <small className="runtime-param-source">
          {runtime?.ready ? $t('宿主读回：{0}.{1}', [runtime.target?.node || '', runtime.target?.key || schema.id])
            : command ? $t('当前会话命令') : $t('未读取具体实例')}
          {' · '}{viewKey === 'main' ? $t('实例配置值：{0}', [String(designValue ?? '—')]) : $t('定义配置值（可能被实例覆盖）：{0}', [String(designValue ?? '—')])}
          {!command && runtime?.ready && !canLiveEdit(schema.id) && ' · ' + $t('不可热写')}
        </small>}
        <div className="interface-meta">
          <code title={parameterMeta(schema)}>{schema.id}</code>
          {parameterBadges(schema, node).map((badge) => <span key={badge} className="iface-badge">{badge}</span>)}
          {exposureToggle('exposedParameters', schema.id, interfaces.lockedParameters?.includes(schema.id))}
        </div>
        {node.data.exportedControlParameters?.[schema.id] && <small>
          {$t("外层公开：")}{node.data.exportedControlParameters[schema.id].id}{$t("；隐藏图上显示不删除公开映射。")}
        </small>}
        {hostDelivery && <small title={$t("由完整 PCM 提交原子更新，此面板不直接写入")}>
          {$t("宿主交付：")}{node.data.probe?.[schema.id] === undefined ? $t('未观测') : String(node.data.probe[schema.id])}
        </small>}
      </div>
    );
  };

  return (
    <div className="sidebar">
      {heading && <h3>{$t("组件属性")}</h3>}
      {runtimeRunning && <p className="muted">
        {$t('运行时按具体实例读回；热修改仅影响当前会话。')}
        {refreshRuntime && <button type="button" onClick={refreshRuntime}>{$t('刷新实时值')}</button>}
      </p>}
      {!node.data.bridgeConfig && flowMode !== 'task_sequence' && (
        <div className="param-field">
          <label>{$t("所属 Task")}</label>
          <select disabled={!structureEditable} value={node.data.task || 'default'} onChange={(e) => onTaskChange(node.id, e.target.value)}>
            {(tasks || []).map((task) => <option key={task.id} value={task.id}>{task.name || task.id}</option>)}
          </select>
        </div>
      )}
      {flowMode === 'task_sequence' && !node.data.bridgeConfig && (
        <p className="muted drive-panel-hint">
          {node.data.clockSource
            ? $t('驱动源：宿主推进入口；紫色分支可单独分频，不传输 PCM。')
            : $t('驱动箭头指向节点顶部；点紫色箭头标签设置周期和相位。')}
        </p>
      )}
      {initialization.length > 0 && (
        <InterfaceSection title={$t("初始化配置")} count={initialization.length} editable
          hint={$t("启动前注入；运行后修改需重新准备，不作为运行期控制端口。")}>
          {initialization.map(renderField)}
        </InterfaceSection>
      )}
      {runtime.length > 0 && <InterfaceSection title={$t("运行期参数")} count={runtime.length} editable>
        {runtime.map(renderField)}
      </InterfaceSection>}
      {observations.length > 0 && <InterfaceSection title={$t("观测 / 交付状态")} count={observations.length}>
        {observations.map(renderField)}
      </InterfaceSection>}
      <InterfaceSection title={$t("Buffer 资源")} count={(node.data.bulkSlots || []).length} open={false}>
      {(node.data.bulkSlots || []).map((slot) => (
        <div key={slot.id} className="declared-interface" data-interface={`bulk:${slot.id}`}>
          <strong>{slot.name || slot.id}</strong>
          <small title={`shape ${JSON.stringify(slot.shape || [])}`}>{[
            slot.name && slot.name !== slot.id ? slot.id : null,
            slot.type || slot.element_type || $t('类型未声明'),
            accessText(slot),
            (slot.shape || []).length ? $t("shape {0} 维", [(slot.shape || []).length]) : null,
            (slot.count ?? slot.capacity) != null ? $t("容量 {0}", [String(slot.count ?? slot.capacity)]) : null,
          ].filter(Boolean).join(' · ')}</small>
          <div className="interface-meta">
            {exposureToggle('exposedBulkSlots', slot.id)}
          </div>
        </div>
      ))}
      </InterfaceSection>
      <InterfaceSection title={$t("数据端口")} count={(node.data.ports || []).length}
        open={portIssues} titleText={$t("仅展示 manifest 声明的接口，不枚举 C 私有状态")}>
      {node.data.portResolution?.status === 'error'
        && <p role="status">{$t("数据端口解析失败：")}{node.data.portResolution.message}</p>}
      {node.data.portResolution?.status === 'blocked'
        && <p role="status">{$t("数据端口未校验：")}{node.data.portResolution.message}</p>}
      {(node.data.portResolution?.diagnostics || []).map((item) => (
        <p role="status" key={item.origin}>{$t("接口约束冲突：")}{item.message}</p>
      ))}
      {(node.data.ports || []).map((port) => (
        <div key={port.id} className="declared-interface" data-interface={`port:${port.id}`}>
          <strong>{port.id} · {port.direction === 'input' ? $t('输入') : $t('输出')}</strong>
          <small>{portSignature(port, node.data)}</small>
          {portOrigin(port) && <small>{portOrigin(port)}</small>}
          {port.host_binding && <small>
            {(node.data.bulkSlots || []).some((slot) => slot.id === port.host_binding.slot)
              ? $t('绑定已声明资源') : $t('绑定资源未在目录声明')}{$t('：')}{port.host_binding.slot}
            {' · '}{port.host_binding.access}{' · '}{port.host_binding.status}
            {bindingStatus(port, node.data) && ` · ${bindingStatus(port, node.data)}`}
          </small>}
          <div className="interface-meta">
            {exposureToggle('exposedPorts', port.id, interfaces.lockedPorts?.includes(port.id), interfaces.requiredPorts?.includes(port.id))}
          </div>
        </div>
      ))}
      </InterfaceSection>
      {onRead && <div className="node-reading-actions">
        <button type="button" onClick={(event) => onRead(viewKey, node.id, 'notes', null, event.currentTarget.ownerDocument)}>{$t("阅读节点笔记")}</button>
        <button type="button" onClick={(event) => onRead(viewKey, node.id, 'todos', null, event.currentTarget.ownerDocument)}>{$t("阅读节点 TODO")}</button>
      </div>}
      <NodeTodos todos={node.data.todos} onChange={onTodosChange} isPlaceholder={isRunnablePlaceholder(node)} readOnly={todosReadOnly} />
      <NodeNoteSection
        viewKey={viewKey}
        nodeId={node.id}
        note={nodeNote}
        onChange={onNodeNoteChange}
      />
      {extraKeys.map((key) => (
        <ParamField
          key={key}
          schema={{ id: key, name: key, type: 'string' }}
          value={params[key]} disabled={!structureEditable}
          onChange={onParamChange}
          ctx={widgetCtx}
        />
      ))}
      <button className="danger" disabled={!structureEditable} onClick={() => onDeleteNode(node.id)}>
        {$t("删除节点")}
      </button>
    </div>
  );
}

function InterfaceSection({ title, count, children, open = true, editable = false, hint, titleText }) {
  // open 只有明确为 true 才交给 React 管理；false 表示默认收起但把开关状态留给 DOM，
  // 避免探针刷新等重渲染把用户手动展开的分组又关上。
  return (
    <details className={`interface-section${editable ? ' editable' : ''}`}
      open={open === true ? true : undefined} title={titleText}>
      <summary>{title}{$t('（')}{count}{$t('）')}</summary>
      {hint && <p className="interface-section-hint">{hint}</p>}
      <div className="interface-section-grid">{children}</div>
    </details>
  );
}

/** Editable note for a single node instance; persisted in node-notes.json, not project.yaml. */
function NodeNoteSection({ viewKey, nodeId, note, onChange }) {
  return (
    <details className="node-notes-section" open={!!note}>
      <summary>{$t("节点笔记")} {note ? $t('(已填写)') : ''}</summary>
      <textarea
        className="node-notes-textarea"
        placeholder={$t("记录 {0} 在此工程中的作用、参数讲究等…", [nodeId])}
        value={note}
        onChange={(e) => onChange(viewKey, nodeId, e.target.value)}
        rows={4}
      />
      <p className="muted" style={{ fontSize: 11, margin: '4px 0 0' }}>
        {$t("保存在")} <code>node-notes.json</code>{$t("，不写入")} <code>project.yaml</code>{$t('。')}
      </p>
    </details>
  );
}
