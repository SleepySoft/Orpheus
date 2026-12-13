import { useCallback, useEffect, useRef, useState } from 'react';
import * as api from './api';
import { commandFields, mergeTrace } from './audioDebugModel';

const detail = (err) => {
  const why = api.errorDetail(err);
  return typeof why === 'string' ? why : JSON.stringify(why);
};

export default function useDebugSession(project, canEdit, onClose) {
  const [snapshot, setSnapshot] = useState(null);
  const [busy, setBusy] = useState('');
  const [failure, setFailure] = useState('');
  const [stale, setStale] = useState('');
  const session = useRef(null);
  const mutation = useRef('');
  const reading = useRef(null);
  const version = useRef(0);
  const commandId = useRef(0);

  const accept = useCallback((next) => {
    if (!next?.ok || !next.state) throw new Error(next?.detail || next?.error || '调试端点未返回有效状态');
    session.current = next.session_id;
    setSnapshot((old) => {
      const same = old && old.session_id === next.session_id && old.run_id === next.run_id;
      return { ...next, events: mergeTrace(same ? old.events : [], next),
        history: next.history || (same ? old.history : null) };
    });
    setStale('');
  }, []);

  // 变更优先于读。旧轮询不得覆盖命令后的停点、代次或新会话。
  const refresh = useCallback(async () => {
    if (!canEdit || mutation.current || reading.current) return;
    const controller = new AbortController();
    reading.current = controller;
    const ticket = version.current;
    try {
      const reply = await api.debugStatus(project, controller.signal);
      if (ticket !== version.current) return;
      if (session.current && session.current !== reply.session_id) {
        setFailure('原调试会话已结束或更换，请核实当前会话。');
      }
      accept(reply);
    } catch (err) {
      if (ticket === version.current) setStale(detail(err));
    } finally {
      if (reading.current === controller) reading.current = null;
    }
  }, [canEdit, project, accept]);

  useEffect(() => {
    if (canEdit) refresh();
    else setSnapshot(null);
    return () => {
      version.current += 1;
      reading.current?.abort();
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

  async function send(op, fields = {}) {
    if (!canEdit || mutation.current || !snapshot) return false;
    const closing = op === 'close';
    const opening = op === 'open';
    if (opening ? snapshot.session_id : !snapshot.session_id) return false;
    if (stale && !closing && op !== 'stop') return false;
    mutation.current = op;
    const ticket = ++version.current;
    reading.current?.abort();
    reading.current = null;
    setBusy(op);
    setFailure('');
    commandId.current = Math.max(Date.now(), commandId.current + 1);
    try {
      const result = opening ? await api.debugOpen(project, fields)
        : closing ? await api.debugClose(project, snapshot.session_id)
          : await api.debugCommand(project, commandFields(snapshot, op, fields, commandId.current));
      if (ticket !== version.current) return false;
      if (closing) {
        if (result?.ok !== true || result.complete === false) throw new Error('调试宿主未完整收尾，请刷新核实。');
        onClose();
      } else {
        if (!result?.session_id || (!opening && result.session_id !== snapshot.session_id)) {
          throw new Error('状态回包不属于当前调试会话，请刷新核对。');
        }
        accept(result);
      }
      return true;
    } catch (err) {
      if (ticket === version.current) {
        setFailure(detail(err));
        // 超时不自动重发推进、开声或会话创建，先向服务端核实当前状态。
        if (!err.response || err.response.status !== 400) setStale('操作结果待核对，请刷新状态');
      }
      return false;
    } finally {
      if (ticket === version.current) {
        mutation.current = '';
        setBusy('');
      }
    }
  }

  return { s: snapshot, active, busy, failure, stale, refresh, send };
}
