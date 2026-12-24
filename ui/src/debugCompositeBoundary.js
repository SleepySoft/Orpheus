// Composite instances are source containers, not runtime calls. The host remains
// at the same real pause while the editor reveals its checked source address.
const eligibleReasons = new Set(['NextCall', 'NextAudio', 'AudioSink', 'StepPhase', 'StepInto', 'StepDelivery']);
export const compositeAdvanceOps = new Set(['next_call', 'next_audio', 'step_into', 'step_delivery']);

function sharedParents(path, other) {
  let i = 0;
  while (i < path.length - 1 && i < other.length - 1 && path[i] === other[i]) i += 1;
  return i;
}

export function compositeStops(status, pause, leaf, previous, events, byId) {
  if (!leaf || leaf.path.length < 2 || !eligibleReasons.has(status.reason)) return [];
  const sameRun = previous && previous.session === status.session_id && previous.run === status.run_id;
  const sameTick = sameRun && previous.tick === pause.tick;
  if (sameTick && Number.isSafeInteger(pause.call_id) && pause.call_id > 0
      && pause.call_id === previous.call && leaf.id === previous.leaf.id) return [];
  let common = sameTick ? sharedParents(leaf.path, previous.leaf.path) : 0;
  if (common && Number.isSafeInteger(previous.seq) && Number.isSafeInteger(pause.seq)) {
    // A real intervening call can leave and re-enter the same composite between
    // pauses. Shrink the retained prefix; never "visit" hidden scopes here.
    for (const event of events) {
      if (event.tick !== pause.tick || !Number.isSafeInteger(event.seq)
          || event.seq <= previous.seq || event.seq >= pause.seq
          || !['ENTER', 'PUBLISH', 'RESUME'].includes(event.kind)) continue;
      const other = byId.get(event.node);
      if (other) common = Math.min(common, sharedParents(leaf.path, other.path));
      if (!common) break;
    }
  }
  return leaf.path.slice(common, -1).map((id, offset) => {
    const depth = common + offset;
    return { id: leaf.id, leaf: id, path: leaf.path.slice(0, depth + 1),
      trail: leaf.trail.slice(0, depth + 1), viewKey: leaf.trail[depth].viewKey,
      compositeBoundary: true };
  });
}
