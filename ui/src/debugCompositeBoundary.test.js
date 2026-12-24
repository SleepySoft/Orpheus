import { compositeStops } from './debugCompositeBoundary';

const path = (id, parts) => ({ id, leaf: parts.at(-1), path: parts,
  trail: parts.map((nodeId, i) => i === 0 ? { viewKey: 'main' } : { viewKey: 'sub:' + parts[i - 1], nodeId: parts[i - 1] }) });
const one = path('one', ['left', 'nested', 'a']);
const two = path('two', ['left', 'nested', 'b']);
const other = path('other', ['right', 'nested', 'a']);
const root = path('root', ['root']);
const byId = new Map([one, two, other, root].map((item) => [item.id, item]));
const status = { session_id: 's', run_id: 2, reason: 'StepPhase' };
const pause = { seq: 12, tick: 5, call_id: 3 };
const previous = { session: 's', run: 2, seq: 8, tick: 5, call: 2, leaf: one };
const boundaries = (to, from, events = [], event = pause, state = status) =>
  compositeStops(state, event, to, from, events, byId).map((x) => x.path);

test('reveals each composite from outer to inner, on its actual parent canvas', () => {
  const stops = compositeStops(status, pause, one, null, [], byId);
  expect(stops).toEqual([
    expect.objectContaining({ path: ['left'], viewKey: 'main', leaf: 'left', compositeBoundary: true }),
    expect.objectContaining({ path: ['left', 'nested'], viewKey: 'sub:left', leaf: 'nested', compositeBoundary: true }),
  ]);
  expect(boundaries(root, previous)).toEqual([]);
  expect(boundaries(other, previous)).toEqual([['right'], ['right', 'nested']]);
});

test('same scope does not restart; repeated crossing only uses intervening events of this tick', () => {
  const crossing = { kind: 'ENTER', seq: 10, tick: 5, node: root.id };
  expect(boundaries(two, previous)).toEqual([]);
  expect(boundaries(two, previous, [crossing])).toEqual([['left'], ['left', 'nested']]);
  expect(boundaries(two, previous, [{ ...crossing, tick: 4 }])).toEqual([]);
  expect(boundaries(one, previous, [crossing], { ...pause, call_id: 2 })).toEqual([]);
  expect(boundaries(one, previous, [], { ...pause, tick: 6 })).toEqual([['left'], ['left', 'nested']]);
  expect(boundaries(one, previous, [], pause, { ...status, run_id: 3 })).toEqual([['left'], ['left', 'nested']]);
});

test('real breakpoint and fault stops are never replaced by a visual boundary', () => {
  for (const reason of ['Breakpoint', 'FAULT', 'Pause']) {
    expect(boundaries(one, null, [], pause, { ...status, reason })).toEqual([]);
  }
});
