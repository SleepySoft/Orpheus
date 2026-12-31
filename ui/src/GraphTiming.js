import React from 'react';
import './GraphTiming.css';
import { t as $t } from './i18n';

const pathKey = (path) => JSON.stringify(path);
const own = (path, prefix) => Array.isArray(path) && path.length === prefix.length + 1
  && prefix.every((part, i) => path[i] === part);
const label = (path, fallback) => path?.join(' › ') || fallback;
const named = (item) => item?.name || item?.id || $t('未命名任务');
const isInteger = (number) => Number.isSafeInteger(number);

export function timingForView(timing, viewPath) {
  const answer = new Map();
  if (!timing || !Array.isArray(viewPath)) return answer;
  const prefix = (viewPath[0]?.viewKey === 'main' ? viewPath.slice(1) : viewPath).map((entry) => entry.nodeId);
  const tasks = new Map((timing.tasks || []).map((task) => [task.id, task]));
  const clockNodes = new Map((timing.clock_trees || []).flatMap((tree) => tree.nodes || [])
    .map((node) => [node.id, node]));
  for (const node of timing.nodes || []) {
    if (!own(node.source_path, prefix)) continue;
    const task = tasks.get(node.task);
    answer.set(node.source_path.at(-1), { ...node, taskInfo: task, clockNode: clockNodes.get(node.id),
      isSource: task?.source?.node === node.id,
      isEntry: !!task?.entries?.some((entry) => entry.node === node.id) });
  }
  return answer;
}

export function timingEdgeIndex(timingNodes, selected) {
  const result = new Map();
  const items = selected===undefined?[...timingNodes.entries()]:[[selected,timingNodes.get(selected)]];
  for(const [local,item] of items){
    if(!item)continue;
    const multiple=new Map(),ambiguous=new Set();
    for (const edge of item.dispatch || []) multiple.set(edge.from_port, (multiple.get(edge.from_port) || 0) + 1);
    for (const edge of item.dispatch || []) {
      if (!edge.from_port || !edge.to_port || (selected!==undefined&&multiple.get(edge.from_port)<2)
        || !own(edge.to_path, item.source_path.slice(0,-1))) continue;
      const key=pathKey([local,edge.from_port,edge.to_path.at(-1),edge.to_port]);
      if(result.has(key))ambiguous.add(key);
      result.set(key,edge);
    }
    for(const key of ambiguous)result.delete(key);
  }
  return result;
}

const clockInfo = (task) => [task?.clock_domain ? $t("时钟域 {0}", [task.clock_domain]) : $t('未标注时钟域'),
  task?.trigger_group ? $t("触发组 {0}", [task.trigger_group]) : null].filter(Boolean).join(' · ');

const cadence = (task) => [isInteger(task?.sample_rate) ? `${task.sample_rate} Hz` : null,
  isInteger(task?.tick_frames) ? $t("每拍 {0} 帧", [task.tick_frames]) : null].filter(Boolean).join(' · ');

export function timingSummary(timing) {
  return [$t('时序（编译）：采样率相同不等于共用时钟；派发序只在同一出口内有效。'),
    ...(timing?.tasks || []).map((task) => {
      const from = task.source ? label(task.source.source_path, task.source.node)
        : (task.entries || []).map((entry) => label(entry.source_path, entry.node)).join($t('、'));
      return [named(task), cadence(task), clockInfo(task), from ? $t("调用入口：{0}", [from]) : null].filter(Boolean).join(' · ');
    })];
}

const kindNames = { audio: '音频载荷', bulk: '数据载荷', trigger: '纯触发', unknown: '载荷未声明' };

export function EmitOrder({ node, port }) {
  const emission = node?.emission;
  if (emission?.kind !== 'declared' || emission.ports.length < 2) return null;
  const index = emission.ports.indexOf(port);
  if (index < 0) return null;
  return <span className="graph-emit-order" title={$t("组件声明的第 {0} 个发口；{1}", [index + 1, emission.may_skip ? $t('可能跳过或提前结束') : $t('不代表下游扇出编号')])}>
    {$t("发")} {index + 1}
  </span>;
}

const sourceRoles = { drive_root: '驱动根', task_entry: '子 Task 入口', data_only: '仅供数', driven_source: 'Task 内被驱动' };

export function instanceSourceRole(node) {
  if (!node) return null;
  if (node.source_role) return $t(sourceRoles[node.source_role] || '') || null;
  if (node.isSource) return $t(node.taskInfo?.activation ? sourceRoles.task_entry : sourceRoles.drive_root);
  return null;
}

export function SourceTiming({ node }) {
  const t = node?.taskInfo;
  const role = instanceSourceRole(node);
  if (role) {
    const time = node.isSource ? cadence(t) : '';
    const binding = node.isSource && t?.activation?.kind === 'manual_task_entry' ? $t(' · 未绑定') : '';
    const title = [t ? named(t) : null, time, clockInfo(t), $t('依据当前编译计划；不验证物理同步')].filter(Boolean).join(' · ');
    return <span className="graph-source-timing" title={title}>{role}{binding}{time && ' · ' + time}</span>;
  }
  if (!t) return null;
  const clock = node.clockNode;
  if (!(node.isSource || node.isEntry)) {
    const title = clock?.role === 'divider' ? $t('分频') : clock?.role === 'selector' ? $t('选拍')
      : clock?.role === 'dispatch' ? $t('分发源') : '';
    if (!title) return null;
    return <span className="graph-source-timing" title={$t("根据编译计划与组件参数；不验证物理同步")}>
      {title}{clock.divider && $t(" · ÷{0} 相位 {1}", [clock.divider.every, clock.divider.phase])}
    </span>;
  }
  const time = cadence(t);
  return <span className="graph-source-timing" title={$t("{0} · {1} · {2}；计划入口不等于物理同步认证", [named(t), time, clockInfo(t)])}>
    {$t("调用入口")}{time && ` · ${time}`}
  </span>;
}

export default function GraphTiming({ timing, node, onOpenClockTree }) {
  const t = node?.taskInfo;
  const emission = node?.emission;
  const [summary, ...taskLines] = timingSummary(timing);
  const dispatch = node?.dispatch || [];
  const domains = timing?.clock_domains || [];
  const groups = timing?.trigger_groups || [];
  return <section className="graph-timing-panel" aria-label={$t("编译时序")}>
    <h4>{$t("编译时序")}</h4>
    {onOpenClockTree && <button type="button" onClick={onOpenClockTree}>{$t("打开时钟树")}</button>}
    {node && <>
      {instanceSourceRole(node) && <p><strong>{$t("时钟角色：")}</strong>{instanceSourceRole(node)}</p>}
      <p>{t ? [named(t), cadence(t), clockInfo(t)].filter(Boolean).join(' · ') : $t('未解析到任务时钟')}</p>
      <p>{[isInteger(node.sample_rate) ? $t("节点 {0} Hz", [node.sample_rate]) : null,
        isInteger(node.frames) ? $t("{0} 帧/块", [node.frames]) : null,
        node.period > 1 ? $t("编译周期 {0}，相位 {1}", [node.period, node.phase ?? $t('未声明')]) : null].filter(Boolean).join(' · ')}</p>
      {emission?.kind === 'declared' && <p><strong>{$t("声明发口：")}</strong>{emission.ports.join(' → ')}
        {emission.may_skip ? $t('（异常或条件不满足时可提前返回 / 跳过）') : ''}</p>}
      {emission?.kind === 'unknown' && <p><strong>{$t("发口先后未声明")}</strong>{$t("，以实际运行轨迹为准。")}</p>}
      {dispatch.length > 0 && <>
        <h5>{$t("同一出口的派发顺序")}</h5>
        <ul>{dispatch.map((edge, index) => <li key={index}>
          <b>{edge.from_port || $t('兼容驱动')} · {edge.ordinal}</b> → {label(edge.to_path, edge.to_node)}
          {edge.to_port && `.${edge.to_port}`} <span>{$t(kindNames[edge.kind])}</span>
          {edge.every > 1 && $t(" · 每 {0} 次派发选相位 {1}", [edge.every, edge.phase])}
        </li>)}</ul>
      </>}
    </>}
    <details open={!node || undefined}>
      <summary>{$t("任务、入口与时钟")}</summary>
      <ul>{taskLines.map((line, index) => <li key={index}>{line}</li>)}</ul>
      {domains.length > 0 && <ul aria-label={$t("时钟域声明")}>{domains.map((domain) => <li key={domain.id}>
        {domain.id} · {domain.sample_rate} Hz · {domain.assurance === 'user_guaranteed'
          ? $t('配置声明外部同源（未测量）') : $t('编译派生（未测量）')}
      </li>)}</ul>}
      {groups.length > 0 && <ul aria-label={$t("触发组声明")}>{groups.map((group) => <li key={group.id}>
        {group.id} · {group.clock_domain} · {group.dispatch === 'master'
          ? $t("由 {0} 驱动", [group.master]) : $t('由调用方驱动')}
        {group.members?.length > 0 && $t(" · 成员：{0}", [group.members.join($t('、'))])}
      </li>)}</ul>}
      <small>{summary.replace('时序（编译）：', '')}</small>
    </details>
  </section>;
}
