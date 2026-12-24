import { parentPublication } from './audioDebugModel';

const isEvent = (event) => !!event?.kind && Number.isSafeInteger(event.seq) && event.seq > 0
  && Number.isSafeInteger(event.tick) && event.tick >= 0;

// The browser's history is bounded and polling can leave holes. Inspect only
// the observed prefix of this tick; never fill it with compiled candidates.
export function executionTrace(status) {
  const current = isEvent(status.current) ? status.current : null;
  const observed = new Map();
  (status.events || []).forEach((event) => { if (isEvent(event)) observed.set(event.seq, event); });
  if (current) observed.set(current.seq, current);
  const events = [...observed.values()].sort((a, b) => a.seq - b.seq);
  const tick = current?.tick ?? events.at(-1)?.tick;
  const inTick = events.filter((event) => event.tick === tick && (!current || event.seq <= current.seq));
  const activeSeq = status.state === 'PAUSED' && status.paused && !status.draining ? current?.seq : undefined;
  const items = [];
  let previous;
  for (const event of inTick) {
    if ((!previous && event.kind !== 'TICK_BEGIN') || (previous && event.seq > previous.seq + 1)) {
      items.push({ key: 'gap:' + event.seq, gap: true });
    }
    previous = event;
    // BEFORE_BIND is preparatory, not a second execution of the same call.
    if (event.kind === 'BEFORE_BIND' && event.seq !== activeSeq) continue;
    items.push({ key: event.seq, event, active: event.seq === activeSeq });
  }
  return { items, tick, events: inTick, activeSeq };
}

export function callDelivery(events, event) {
  if (!event?.node) return null;
  const pub = parentPublication(events, event);
  const driver = event.inspection?.driver;
  if (!pub?.node || !pub.port || !driver?.port || !['delivery', 'trigger'].includes(driver.kind)) return null;
  return { pub, node: event.node, inlet: driver.port, kind: driver.kind };
}

export function returnParent(events, event) {
  if (!event?.parent_call_id) return null;
  const pub = parentPublication(events, event);
  if (pub?.node) return pub;
  // Legacy calls can lack a named output. A recorded parent call still
  // identifies the return destination but provides no exact edge.
  return events.find((candidate) => candidate.tick === event.tick && candidate.seq < event.seq
    && candidate.kind === 'ENTER' && candidate.call_id === event.parent_call_id && candidate.node) || null;
}

export function activeTraceEdge(events, event) {
  if (event?.kind === 'BEFORE_BIND' || event?.kind === 'ENTER')
    return callDelivery(events, event);
  if (event?.kind === 'RETURN' || event?.kind === 'ENTRY_REJECTED') {
    const delivery = callDelivery(events, event);
    return delivery && { ...delivery, returning: true };
  }
  if (event?.kind === 'RESUME' && event.emit_id && event.call_id) {
    // RESUME proves the parent resumed, not which child ran last. Only light
    // a specific reverse wire with a contiguous, matching child return.
    const child = events.find((candidate) => candidate.tick === event.tick && candidate.seq === event.seq - 1
      && ['RETURN', 'ENTRY_REJECTED'].includes(candidate.kind) && candidate.parent_call_id === event.call_id
      && candidate.parent_emit_id === event.emit_id);
    const delivery = child && callDelivery(events, child);
    return delivery && delivery.pub.node === event.node ? { ...delivery, returning: true } : null;
  }
  return null;
}
