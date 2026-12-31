import React from 'react';
import { BaseEdge, EdgeLabelRenderer, getBezierPath, Position } from 'reactflow';
import { driveTimingLabel } from './graphUtils';
import { t as $t, useLocale } from './i18n';

function tagAnchor(x, y, position, slot, source = false) {
  const dx = position === Position.Left ? -1 : position === Position.Right ? 1 : 0;
  const dy = position === Position.Top ? -1 : position === Position.Bottom ? 1 : 0;
  return {
    left: x + dx * (10 + (source?0:slot*88)) + (dy ? slot * 88 : 0),
    top: y + dy * 10 + (source&&dx?slot*24:0),
    transform: `translate(${(dx - 1) * 50}%, ${(dy - 1) * 50}%)`,
  };
}

export default function DriveEdge({
  id, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, selected, data,
}) {
  useLocale();
  const markerId = `drive-arrow-${React.useId().replace(/:/g, '')}`;
  const [editing, setEditing] = React.useState(false);
  const [every, setEvery] = React.useState('1');
  const [phase, setPhase] = React.useState('0');
  const [error, setError] = React.useState('');
  const entryCount = data?.entryRefs?.length || 0;
  const name = data?.labelNumber ? $t('驱动 {0}',[data.labelNumber]) : $t('驱动');
  const localOrder=data?.localOrder;
  const timing = driveTimingLabel(data);
  const label = `${name} →${timing ? ` ${timing}` : ''}`
    + (entryCount ? $t(" · {0}个内部入口", [entryCount]) : '');
  const [path, x, y] = getBezierPath({
    sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition,
  });
  const beginEdit = (event) => {
    event.stopPropagation();
    setEvery(String(data?.every ?? 1));
    setPhase(String(data?.phase ?? ((data?.every ?? 1) - 1)));
    setError('');
    setEditing(true);
  };
  const save = (event) => {
    event.preventDefault();
    event.stopPropagation();
    const period = Number(every);
    const offset = Number(phase);
    if (!every.trim() || !phase.trim() || !Number.isSafeInteger(period) || period < 1
      || !Number.isSafeInteger(offset) || offset < 0 || offset >= period) {
      setError($t('周期须为正整数，相位须在0到周期−1之间'));
      return;
    }
    data.onTimingChange({ every: period, phase: offset });
    setEditing(false);
  };
  const tagged = data?.display === 'labels';
  const sourceTag = tagged && tagAnchor(sourceX, sourceY, sourcePosition, data.sourceSlot, true);
  const targetTag = tagged && tagAnchor(targetX, targetY, targetPosition, data.targetSlot);
  const hint = tagged
    ? `${data.sourceLabel} → ${data.targetLabel} · ${label}`
    : $t('驱动不传输 PCM；分频只选触发拍，不匹配 Buffer');
  const leadStyle = { stroke: '#b197fc', strokeWidth: selected ? 3 : 1.5 };
  return (
    <>
      {!tagged && <>
        <defs>
          <marker id={markerId} viewBox="0 0 10 10" refX="9" refY="5"
            markerWidth="7" markerHeight="7" orient="auto-start-reverse">
            <path d="M 0 0 L 10 5 L 0 10 z" fill="#b197fc" />
          </marker>
        </defs>
        <BaseEdge id={id} path={path} markerEnd={`url(#${markerId})`}
          style={{ stroke: '#b197fc', strokeWidth: selected ? 3 : 2, strokeDasharray: '10 3 2 3' }} />
      </>}
      {sourceTag && <BaseEdge path={`M ${sourceX} ${sourceY} L ${sourceTag.left} ${sourceTag.top}`}
        style={leadStyle} />}
      {targetTag && <BaseEdge path={`M ${targetX} ${targetY} L ${targetTag.left} ${targetTag.top}`}
        style={leadStyle} />}
      <EdgeLabelRenderer>
        {sourceTag && <span className="drive-step-tag drive-label-source"
          style={sourceTag} title={hint}>{name}{localOrder&&<button type="button" className="call-order-inline nodrag nopan" data-edge-id={id}
            title={$t(localOrder.verified?'已编译：同一出口第 {0} 路；不表示全图顺序':'本地草稿：同一出口第 {0} 路；编译验证最终顺序',[localOrder.ordinal])}
            aria-label={$t('调用顺序 {0}',[localOrder.ordinal])}
            onClick={event=>{event.stopPropagation();data.inspectCallOrder?.()}}>#{localOrder.ordinal}</button>}</span>}
        <div className={`${tagged ? `drive-step-tag drive-label-target` : 'drive-edge-label'} nodrag nopan`}
          style={targetTag || { transform: `translate(-50%, -50%) translate(${x}px, ${y}px)` }}
          title={hint}>
          {data?.onTimingChange ? (
            <button type="button" className="drive-timing-button" onClick={beginEdit}>
              {tagged ? name : label}
            </button>
          ) : tagged ? name : label}
          {localOrder && <button type="button" className="call-order-inline nodrag nopan" data-edge-id={id}
            title={$t(localOrder.verified?'已编译：同一出口第 {0} 路；不表示全图顺序':'本地草稿：同一出口第 {0} 路；编译验证最终顺序',[localOrder.ordinal])}
            aria-label={$t('调用顺序 {0}',[localOrder.ordinal])}
            onClick={event=>{event.stopPropagation();data.inspectCallOrder?.()}}>#{localOrder.ordinal}</button>}
          {editing && (
            <form className="drive-timing-editor" onSubmit={save} onClick={(event) => event.stopPropagation()}>
              <strong>{$t("分频 / 选拍")}</strong>
              <label>{$t("每几拍选1拍")}
                <input aria-label={$t("驱动周期")} type="number" min="1" step="1"
                  value={every} onChange={(event) => setEvery(event.target.value)} />
              </label>
              <label>{$t("相位（从0计数）")}
                <input aria-label={$t("驱动相位")} type="number" min="0" step="1"
                  value={phase} onChange={(event) => setPhase(event.target.value)} />
              </label>
              <small>{$t("只选择触发拍，不改变PCM；Buffer由用户匹配。")}</small>
              {entryCount > 0 && <small>{$t("此线汇总")}{entryCount}{$t("个内部入口，保存会同步修改其周期和相位。")}</small>}
              {error && <span role="alert">{error}</span>}
              <div>
                <button type="submit">{$t("保存")}</button>
                <button type="button" onClick={() => setEditing(false)}>{$t("取消")}</button>
              </div>
            </form>
          )}
        </div>
      </EdgeLabelRenderer>
    </>
  );
}
