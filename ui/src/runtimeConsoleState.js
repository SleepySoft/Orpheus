import { useEffect, useState } from 'react';

const LIMIT = 1000;
export const emptyConsole = (projectKey = '') => ({
  projectKey, records: [], run: 0, sessionId: null, active: false,
  cursor: null, previousLogs: [], legacyIndex: 0, ended: false,
});

const comparableRange = (rt, lines) => Number.isSafeInteger(rt.logStartSeq) &&
  Number.isSafeInteger(rt.logEndSeq) && rt.logStartSeq >= 0 &&
  rt.logEndSeq - rt.logStartSeq === lines.length;

// Compatibility for servers lacking sequence IDs: match overlapping raw ring
// snapshots, not message text sets. Identical entire snapshots with new equal
// lines cannot be identified without a server cursor; do not invent repeats.
export function ringOverlap(previous, next) {
  for (let size = Math.min(previous.length, next.length); size > 0; size--) {
    if (previous.slice(-size).every((line, i) => Object.is(line, next[i]))) return size;
  }
  return 0;
}

export const clearConsole = state => ({ ...state, records: [] });
const sameLines = (a,b) => a.length===b.length && a.every((line,index)=>Object.is(line,b[index]));

export function ingestRuntimeConsole(previous, projectKey, rt, now = Date.now()) {
  let state = previous.projectKey === projectKey ? previous : emptyConsole(projectKey);
  // Offline result/fault-only snapshots do not open a fictitious live session.
  if (!state.active && !rt.running) return state;
  const rows = [];
  const add = (key, kind, payload = {}) => rows.push({ key: 'rt:' + state.run + ':' + key,
    kind, time: now, session: state.run, ...payload });
  if (rt.running && (!state.active || (state.sessionId && rt.sessionId && state.sessionId !== rt.sessionId))) {
    if (state.active) add('end', 'end', { execution: { stop_reason: 'replaced' } });
    state = { ...state, run: state.run + 1, active: true, ended: false,
      sessionId: rt.sessionId || null, cursor: null, previousLogs: [], legacyIndex: 0 };
    add('start', 'start', { execution: rt.execution, requestedEnvironment: rt.requestedEnvironment });
  } else if (state.active && !state.sessionId && rt.sessionId) {
    state = { ...state, sessionId: rt.sessionId };
  }
  if (rt.execution && state.records.some(row => row.key === 'rt:' + state.run + ':start' && (!row.execution || (row.execution.planned_seconds == null && rt.execution.planned_seconds != null) || (!row.execution.environment && rt.execution.environment)))) {
    state = { ...state, records: state.records.map(row => row.key === 'rt:' + state.run + ':start'
      ? { ...row, execution: rt.execution, requestedEnvironment: row.requestedEnvironment || rt.requestedEnvironment } : row) };
  }
  const lines = Array.isArray(rt.logs) ? rt.logs : [];
  if (comparableRange(rt, lines)) {
    const earliest = rt.logStartSeq;
    const end = rt.logEndSeq;
    const cursor = state.cursor === null ? 0 : state.cursor;
    if (earliest > cursor) add('gap:' + earliest, 'gap', { count: earliest - cursor });
    for (let seq = Math.max(cursor, earliest); seq < end; seq++) {
      add('seq:' + seq, 'line', { text: String(lines[seq - earliest]) });
    }
    const nextCursor=Math.max(cursor,end);
    // A repeated HTTP snapshot is not a new event. Return the previous state
    // object when neither its cursor nor fallback cache changed.
    if(state.cursor!==nextCursor || !sameLines(state.previousLogs,lines))
      state = { ...state, cursor: nextCursor, previousLogs: lines.slice() };
  } else if (lines.length || state.previousLogs.length) {
    const overlapped = ringOverlap(state.previousLogs, lines);
    for (const line of lines.slice(overlapped)) {
      state = { ...state, legacyIndex: state.legacyIndex + 1 };
      add('legacy:' + state.legacyIndex, 'line', { text: String(line) });
    }
    if(!sameLines(state.previousLogs,lines)) state = { ...state, previousLogs: lines.slice() };
  }
  if (!rt.running && state.active) {
    add('end', 'end', { execution: rt.execution, requestedEnvironment: rt.requestedEnvironment, exitCode: rt.exitCode, faulted: rt.endpointFaulted || (rt.exitCode != null && rt.exitCode !== 0) });
    state = { ...state, active: false, ended: true };
  }
  if (rows.length) state = { ...state, records: [...state.records, ...rows].slice(-LIMIT) };
  return state;
}

export function useRuntimeConsole(projectKey, rt) {
  const [state, setState] = useState(() => emptyConsole(projectKey));
  // A console snapshot has no geometry to measure. Defer its state update
  // until after layout, so Stop cannot add a synchronous update to React Flow's
  // layout/selection cascade.
  useEffect(() => {
    setState(previous => ingestRuntimeConsole(previous, projectKey, rt));
  }, [projectKey, rt]);
  // The passive ingestion effect runs after render. Never expose another
  // project's console during the intervening render, including Clear.
  const visible=state.projectKey===projectKey?state:emptyConsole(projectKey);
  return [visible, () => setState(previous=>previous.projectKey===projectKey?clearConsole(previous):emptyConsole(projectKey))];
}

export function consoleRows(entries, runtime) {
  // Each received snapshot has an observation time, not a fabricated per-line
  // device timestamp. Native sequence orders lines within each publication.
  const jobs = entries.map(entry => ({ ...entry, key: 'job:' + entry.id,
    kind: 'job', time: Number(entry.time) }));
  return [...jobs, ...runtime.records].sort((a,b) => a.time - b.time);
}
