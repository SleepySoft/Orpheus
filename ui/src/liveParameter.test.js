import { liveTarget, readTarget, parameterAddress, runtimeAddress, matchesRuntimeValue, sendLiveParameter } from './liveParameter';
import { docToViews } from './graphUtils';

function graph(extra = {}) {
  return docToViews({
    graph: { nodes: ['left', 'right'].map(id => ({ id, component: 'core' })), connections: [] },
    subcomponents: [{ id: 'core', public_parameters: [
      { id: 'air_db', direction: 'input', maps_to: 'air:gain_db' },
    ], graph: { nodes: [{ id: 'air', component: 'gain' }], connections: [] } }],
  }, [{ id: 'gain', parameters: [{ id: 'gain_db', ...extra }] }]).views;
}

test('public parameter and selected instance resolve to the same runtime address', () => {
  const views = graph();
  const target = { node: 'right__air', key: 'gain_db' };
  expect(liveTarget(views, 'main', 'right', 'air_db')).toEqual(target);
  const inner = (flat, trail) => liveTarget(views, 'sub:core', 'air', 'gain_db', flat, trail);
  expect(inner('right__air')).toEqual(target);
  expect(inner(undefined, [{ viewKey: 'main' }, { viewKey: 'sub:core', nodeId: 'right' }])).toEqual(target);
  expect(() => inner()).toThrow();
  expect(() => inner('missing__air')).toThrow();
  expect(() => inner(undefined, [{ viewKey: 'sub:core' }])).toThrow();
});

test.each([{ affects_signature: true }, { update_policy: 'restart_required' }, { form: 'BULK' },
  { readback: true }, { kind: 'probe', readback: true }, { access: 'read' }, { kind: 'state' }, { direction: 'output' }])(
  'mapped non-live leaf %j is never sent', extra => {
    expect(() => liveTarget(graph(extra), 'main', 'left', 'air_db')).toThrow();
  });

test('only a confirmed parameter write succeeds', async () => {
  const write = jest.fn().mockResolvedValueOnce({status:'saved'}).mockRejectedValueOnce(Error('NACK'))
    .mockResolvedValueOnce({status:'sent'});
  const send = () => sendLiveParameter(write, 'demo', {node:'right__air', key:'gain_db'}, 2, 'session');
  await expect(send()).rejects.toThrow();
  await expect(send()).rejects.toThrow('NACK');
  await send();
  expect(write).toHaveBeenCalledWith('demo', 'right__air', 'gain_db', 2, 'session');
});


test.each([{ kind: 'setting', readback: true }, { access: 'read_write', readback: true }, { persistent: true, readback: true }])
  ('explicit writable setting %j can also be read back', extra => {
    expect(liveTarget(graph(extra), 'main', 'right', 'air_db')).toEqual({node:'right__air', key:'gain_db'});
  });

test('two concrete instances read independent leaves without confusing design defaults', () => {
  const views = graph({ type: 'bool', default: true, kind: 'setting' });
  const left = readTarget(views, 'main', 'left', 'air_db');
  const right = readTarget(views, 'sub:core', 'air', 'gain_db', 'right__air');
  expect(left).toEqual({node:'left__air',key:'gain_db'});
  expect(right).toEqual({node:'right__air',key:'gain_db'});
  expect(runtimeAddress(left)).not.toBe(runtimeAddress(right));
  const values = {[runtimeAddress(left)]: false, [runtimeAddress(right)]: true};
  expect(values[runtimeAddress(left)]).toBe(false);
  expect(values[runtimeAddress(right)]).toBe(true);
  expect(() => readTarget(views, 'sub:core', 'air', 'gain_db')).toThrow();
});

test('initialization-only registered scalars can read but cannot hot write', () => {
  const views = graph({ update_policy: 'restart_required', type: 'float', default: 1 });
  expect(readTarget(views, 'main', 'right', 'air_db')).toEqual({node:'right__air',key:'gain_db'});
  expect(() => liveTarget(views, 'main', 'right', 'air_db')).toThrow();
  expect(matchesRuntimeValue(false, true)).toBe(false);
  expect(matchesRuntimeValue(false, false)).toBe(true);
  expect(matchesRuntimeValue(.002000000095, .002)).toBe(true);
  expect(matchesRuntimeValue(0, .002)).toBe(false);
});

test('nested aliases send concrete public origins but cache only the canonical leaf', () => {
  const views = docToViews({
    graph: {nodes: [{id:'left',component:'outer'}, {id:'right',component:'outer'}], connections: []},
    subcomponents: [
      {id:'outer', public_parameters:[{id:'level',direction:'input',maps_to:'child:inner'}],
       graph:{nodes:[{id:'child',component:'inner'}], connections:[]}},
      {id:'inner', public_parameters:[{id:'inner',direction:'input',maps_to:'leaf:gain_db'}],
       graph:{nodes:[{id:'leaf',component:'gain'}],connections:[]}},
    ],
  },[{id:'gain',parameters:[{id:'gain_db',type:'float',kind:'setting'}]}]).views;
  const outer = parameterAddress(views,'main','right','level',undefined,undefined,true);
  const middle = parameterAddress(views,'sub:outer','child','inner','right__child',undefined,true);
  const leaf = parameterAddress(views,'sub:inner','leaf','gain_db','right__child__leaf');
  expect(outer.origin).toEqual({node:'right',key:'level'});
  expect(middle.origin).toEqual({node:'right__child',key:'inner'});
  expect(leaf.origin).toEqual({node:'right__child__leaf',key:'gain_db'});
  expect(runtimeAddress(outer)).toEqual(runtimeAddress(middle));
  expect(runtimeAddress(middle)).toEqual(runtimeAddress(leaf));
  expect(runtimeAddress(parameterAddress(views,'main','left','level'))).not.toEqual(runtimeAddress(outer));
});
