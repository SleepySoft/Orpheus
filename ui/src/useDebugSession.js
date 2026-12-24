import { useCallback, useEffect, useRef, useState } from 'react';
import * as api from './api';
import { commandFields, mergeTrace } from './audioDebugModel';
import { t as $t } from './i18n';

const detail = (err) => {
  const why = api.errorDetail(err);
  return typeof why === 'string' ? why : JSON.stringify(why);
};

export default function useDebugSession(project, canEdit, onClose) {
  const [snapshot, setSnapshot] = useState(null);
  const [busy, setBusy] = useState('');
  const [failure, setFailure] = useState('');
  const [stale, setStale] = useState('');
  // 打开调试是耗时任务（构建组件/宿主），走后台 job 轮询并暴露当前步骤
  const [openingStep, setOpeningStep] = useState('');
  const session = useRef(null);
  const latest = useRef(null);
  const mutation = useRef('');
  const reading = useRef(null);
  const version = useRef(0);
  const commandId = useRef(0);

  const accept = useCallback((next) => {
    if (!next?.ok || !next.state) throw new Error(next?.detail || next?.error || $t('调试端点未返回有效状态'));
    session.current = next.session_id;
    latest.current = next;
    setSnapshot((old) => {
      const same = old && old.session_id === next.session_id && old.run_id === next.run_id;
      return { ...next, events: mergeTrace(same ? old.events : [], next),
        history: next.history || (same ? old.history : null) };
    });
    setStale('');
  }, []);

  // 已发出的查询可令服务端提升状态版本。后续命令在同一次读之后串行发送。
  const refresh = useCallback(async () => {
    if (!canEdit || mutation.current || reading.current) return;
    const controller = new AbortController();
    const poll = { controller };
    reading.current = poll;
    const ticket = version.current;
    try {
      poll.result = api.debugStatus(project, controller.signal);
      const reply = await poll.result;
      if (ticket !== version.current) return;
      if (session.current && session.current !== reply.session_id) {
        setFailure($t('原调试会话已结束或更换，请核实当前会话。'));
      }
      accept(reply);
    } catch (err) {
      if (ticket === version.current) setStale(detail(err));
    } finally {
      if (reading.current === poll) reading.current = null;
    }
  }, [canEdit, project, accept]);

  useEffect(() => {
    if (canEdit) refresh();
    else setSnapshot(null);
    return () => {
      version.current += 1;
      reading.current?.controller.abort();
      reading.current = null;
      mutation.current = '';
    };
  }, [canEdit, refresh]);

  const active = !!snapshot?.session_id && snapshot.state !== 'STOPPED';
  useEffect(() => {
    if (!canEdit || !active) return undefined;
    const timer = setInterval(refresh, 500);
    return () => clearInterval(timer);
  }, [canEdit, active, refresh]);

  async function openWithJob(fields) {
    setOpeningStep($t('准备中…'));
    try {
      const { job_id, title } = await api.startProjectJob(project, 'debug-open', fields);
      for (;;) {
        await new Promise((resolve) => setTimeout(resolve, 500));
        const job = await api.getJob(job_id);
        setOpeningStep(`${title}${$t('：')}${job.steps[job.steps.length - 1] || $t('准备中…')}`);
        if (job.state === 'done') return job.result;
        if (job.state === 'error') throw new Error(job.error || $t("{0}失败", [title]));
      }
    } finally {
      setOpeningStep('');
    }
  }

  async function send(op, fields = {}) {
    if (!canEdit || mutation.current || !snapshot) return false;
    const closing = op === 'close';
    const opening = op === 'open';
    if (opening ? snapshot.session_id : !snapshot.session_id) return false;
    if (stale && !closing && op !== 'stop') return false;
    mutation.current = op;
    const ticket = ++version.current;
    const pending = reading.current;
    const stopping = closing || op === 'stop';
    if (stopping) pending?.controller.abort();
    setBusy(op);
    setFailure('');
    commandId.current = Math.max(Date.now(), commandId.current + 1);
    try {
      let state = snapshot;
      if (!stopping) {
        const fresh = pending ? await pending.result : latest.current;
        if (ticket !== version.current) return false;
        if (fresh && (pending || fresh.state_revision !== snapshot.state_revision)) {
          accept(fresh);
          // 观察点延迟至拍首生效，允许该读刷新版本号，但不能将旧点击送入另一会话或停点。
          if (['session_id', 'run_id', 'pause_id', 'state', 'project_revision'].some((k) => fresh[k] !== snapshot[k])
              || ['watch', 'breakpoint'].some((k) => JSON.stringify(fresh[k]) !== JSON.stringify(snapshot[k]))) {
            setFailure($t('调试状态已变化，本次操作未发送，请在新状态下重新选择。'));
            return false;
          }
          state = fresh;
        }
      }
      const result = opening ? await openWithJob(fields)
        : closing ? await api.debugClose(project, snapshot.session_id)
          : await api.debugCommand(project, commandFields(state, op, fields, commandId.current));
      if (ticket !== version.current) return false;
      if (closing) {
        if (result?.ok !== true || result.complete === false) throw new Error($t('调试宿主未完整收尾，请刷新核实。'));
        onClose();
      } else {
        if (!result?.session_id || (!opening && result.session_id !== snapshot.session_id)) {
          throw new Error($t('状态回包不属于当前调试会话，请刷新核对。'));
        }
        accept(result);
      }
      return true;
    } catch (err) {
      if (ticket === version.current) {
        setFailure(detail(err));
        // 超时不自动重发推进、开声或会话创建，先向服务端核实当前状态。
        if (!err.response || err.response.status !== 400) setStale($t('操作结果待核对，请刷新状态'));
      }
      return false;
    } finally {
      if (ticket === version.current) {
        mutation.current = '';
        setBusy('');
      }
    }
  }

  return { s: snapshot, active, busy, failure, stale, refresh, send, openingStep };
}
