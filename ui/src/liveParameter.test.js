import { liveTarget, sendLiveParameter } from './liveParameter';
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
