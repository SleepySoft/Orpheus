import React, { useEffect, useMemo, useState } from 'react';
import * as api from './api';
import { t as $t, useLocale } from './i18n';

// 对每个运行段单独保留最多八个查看过的端口；缓存的是只读请求而不是会话状态。
// 切换声道、刷新和短时间内来回选点共用一次读取，永远不据此移动执行光标。
export function snapshotStore(project, sessionId, runId) {
  const entries = new Map();
  return (key) => {
    if (entries.has(key)) return entries.get(key);
    const [snapshotId, seq, node, port, direction, channels, frames, format] = JSON.parse(key);
    const result = api.debugCommand(project, { op: 'snapshot', session_id: sessionId, run_id: runId,
      snapshot_id: snapshotId, seq, node, port, direction }).then((reply) => {
      const b = reply.snapshot;
      if (!reply.ok || reply.session_id !== sessionId || reply.run_id !== runId
        || b?.run_id !== runId || b.snapshot_id !== snapshotId) throw new Error($t('快照所属会话或运行段已变'));
      if (b.status === 'expired') return { error: $t('整块快照已过期') };
      if (b.status !== 'ok' || b.seq !== seq || b.node !== node || b.port !== port || b.direction !== direction
        || b.kind !== (direction === 'input' ? 'ENTER' : 'PUBLISH')
        || b.channels !== channels || b.stride !== channels || b.valid_frames !== frames || b.format !== format
        || !Array.isArray(b.samples) || !b.samples.length || b.samples.length !== channels * frames
        || b.samples.length > 32768 || !b.samples.every((x) => Number.isFinite(x) || (x === null && format === 'f32'))) {
        throw new Error($t('事件、端口或块形状不符'));
      }
      return { block: b };
    }).catch((err) => {
      if (entries.get(key) === result) entries.delete(key);
      return { error: err.response ? $t('宿主未能返回整块') : err.message || $t('整块读取失败'), retry: true };
    });
    entries.set(key, result);
    if (entries.size > 8) entries.delete(entries.keys().next().value);
    return result;
  };
}

export function useSnapshotReader(project, session, enabled) {
  const { session_id: id, run_id: run } = session;
  const reader = useMemo(() => snapshotStore(project, id, run), [project, id, run]);
  return enabled && session.capabilities?.snapshot === true && session.state === 'PAUSED'
    && session.paused && !session.draining ? reader : null;
}

export function BlockPayload({ event, port, reader, direction = 'output', children }) {
  useLocale();
  const [answer, setAnswer] = useState(null);
  const [attempt, retry] = useState(0);
  const { snapshot_status: status, snapshot_id: id, valid_frames: frames, channels } = port;
  const partial = port.samples?.length !== channels * frames;
  const key = reader && partial && status === 'saved' && Number.isSafeInteger(id) && id > 0
    ? JSON.stringify([id, event.seq, event.node, port.port, direction, channels, frames, port.format]) : null;
  useEffect(() => {
    if (!key) return undefined;
    let current = true;
    reader(key).then((result) => {
      if (current) setAnswer({ ...result, key, reader, attempt });
    });
    return () => { current = false; };
  }, [reader, key, attempt]);
  const result = key && answer?.key === key && reader === answer.reader && answer.attempt === attempt ? answer : null;
  const record = result?.block ? { ...port, ...result.block, truncated: false } : port;
  const reason = status === 'budget' ? $t('整块超过记录预算') : status === 'unsupported' ? $t('不支持整块读取')
    : status === 'not_recorded' ? $t('当时未保留整块') : '';
  return <>
    {key && !result && <small role="status">{$t("读取整块…")}</small>}
    {partial && (result?.error || (!key && reason)) && <span className="dbg-warning">
      {result?.error || reason} · {port.samples?.length ? $t('仅显示已记录的前缀') : $t('无可用样本')}
      {result?.retry && <button onClick={() => retry((n) => n + 1)}>{$t("重取")}</button>}
    </span>}
    {children(record)}
  </>;
}
