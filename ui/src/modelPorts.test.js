import { validateTriggerConnection } from './interfaceModel';
import { docToViews, viewsToDoc } from './graphUtils';
import { bulkDraftValues, portSpec, placementPolicy, portBindings, portProjection, savedPort, staleBindings, switchEnvironment, withoutPort } from './modelPorts';

const port = savedPort(null, { id: 'mic', name: '输入', type: 'audio', direction: 'input',
  channels: 2, sample_rate: 48000, block_size: 24, maps_to: 'amp:in', position: { x: 25, y: 15 } });
const sub = { id: 'demo.amp', ports: [port], graph: { nodes: [{ id: 'amp', component: 'gain' }], connections: [] } };
const doc = {
  subcomponents: [sub], target: 'win', bridges: [{ id: 'tune' }], flow_mode: 'task_sequence',
  graph: { nodes: [{ id: 'm', component: sub.id }, { id: 'tone', component: 'tone' }],
    connections: [{ from: 'tone:out', to: 'm:mic' }] },
  layout: { edge_labels: { main: [{ label: 'PCM' }] }, node_ui: { 'sub:demo.amp': { amp: {} } } },
};

test('只有同源音频完成显式绑定后才能用本次发布驱动模型', () => {
  const nodes = [
    { id: 'source', data: { ports: [{ id: 'out', type: 'audio' }] } },
    { id: 'amp', data: { ports: [{ id: 'tick', type: 'trigger', model_port: { requires: ['mic'] } }] } },
  ];
  const link = { source: 'source', sourceHandle: 'out', target: 'amp', targetHandle: 'tick' };
  expect(validateTriggerConnection(nodes, link)).toBeTruthy();
  expect(validateTriggerConnection(nodes, link, [{ ...link, targetHandle: 'mic' }])).toBeNull();
  expect(validateTriggerConnection(nodes, link, [{ ...link, targetHandle: 'other' }])).toBeTruthy();
});

test('环境允许普通组件与复合组件，模型仍禁止环境组件及间接环境依赖', () => {
  const catalog = { mic: { graph_role: 'environment' }, gain: { graph_role: 'algorithm' },
    bridge: { graph_role: 'environment', bridge_config: {} } };
  const ordinary = { id: 'demo.shared', ports: [] };
  const envOnly = { id: 'demo.source', ports: [] };
  const nested = { id: 'demo.outer', ports: [] };
  const subs = [sub, ordinary, envOnly, nested];
  const views = {
    'sub:demo.amp': { nodes: [{ data: { component: 'sub:demo.shared' } }] },
    'sub:demo.shared': { nodes: [{ data: { component: 'gain' } }] },
    'sub:demo.source': { nodes: [{ data: { component: 'mic' } }] },
    'sub:demo.outer': { nodes: [{ data: { component: 'sub:demo.source' } }] },
  };
  const env = placementPolicy(doc, subs, 'main', catalog, views);
  const model = placementPolicy(doc, subs, 'sub:demo.amp', catalog, views);
  const choices = ['mic', 'gain', 'sub:demo.amp', 'sub:demo.shared', 'sub:demo.source', 'sub:demo.outer'];
  expect(choices.map(env.allows)).toEqual([true, true, true, true, true, true]);
  expect(choices.map(model.allows)).toEqual([false, true, false, true, false, false]);
  expect(placementPolicy(doc, subs, 'sub:demo.shared', catalog, views).allows('mic')).toBe(false);
  const envChild = placementPolicy(doc, subs, 'sub:demo.outer', catalog, views);
  expect(envChild.allows('mic')).toBe(true);
  expect(envChild.allows('bridge')).toBe(false);
  expect(envChild.allows('sub:demo.outer')).toBe(false);
  expect(placementPolicy({ models: [] }, [], 'main', catalog).allows('gain')).toBe(true);
  expect(placementPolicy({}, [], 'main', catalog).allows('gain')).toBe(true);
});

test('移除端口保留环境旧接线并清除模型内依赖', () => {
  const { views, subsMeta } = docToViews({ ...doc, bridges: [], models: [sub.id] }, []);
  const ports = withoutPort([...sub.ports, { id: 'tick', model_port: { requires: ['mic'] } }], 'mic');
  expect(ports[0].model_port.requires).toEqual([]);
  const updated = [{ ...subsMeta[0], ports: [] }];
  const stale = staleBindings(updated, views.main, new Set([sub.id]));
  expect(stale).toHaveLength(1);
  expect(stale[0].targetHandle).toBe('mic');
  const saved = viewsToDoc(views, updated, { ...doc, models: [sub.id] });
  expect(saved.graph.connections).toEqual(doc.graph.connections);
  expect(saved.models).toEqual([sub.id]);
});

test('切换环境只切换主图、布局和部署配置', () => {
  const next = switchEnvironment(doc, '部署', 'new');
  expect(next.subcomponents).toBe(doc.subcomponents);
  expect(next.graph.nodes).toHaveLength(0);
  expect(next.bridges).toBeUndefined();
  expect(next.layout.edge_labels.main).toBeUndefined();
  const restored = switchEnvironment({ ...next, target: 'dsp' }, '默认环境');
  expect(restored.graph).toEqual(doc.graph);
  expect(restored.layout.edge_labels.main).toEqual(doc.layout.edge_labels.main);
  expect(restored.bridges).toEqual(doc.bridges);
  expect(restored.environments[0].settings.target).toBe('dsp');
  expect(restored.environments[0].settings.subcomponents).toBeUndefined();
  expect(switchEnvironment(restored, '部署', 'copy')).toBe(restored);
});

test('模型端口画布和绑定清单复用同一份接口定义，投影不落入算法图', () => {
  const { views, subsMeta } = docToViews({ ...doc, bridges: [] }, []);
  const projection = portProjection(sub, views['sub:demo.amp'].nodes, true);
  expect(projection.nodes[0].position).toEqual(port.model_port.position);
  expect(projection.edges[0]).toMatchObject({ sourceHandle: 'mic', targetHandle: 'in' });
  expect(portBindings(subsMeta, views.main)[0].peers).toEqual(['tone:out']);
  const result = viewsToDoc(views, subsMeta, doc);
  expect(result.subcomponents[0].ports[0]).toEqual(port);
  expect(result.subcomponents[0].graph.nodes).toHaveLength(1);
});


test('data model boundary keeps f32 scalar/array semantics and initial state without any PCM cadence', () => {
  const base = { type: 'bulk', direction: 'input', id: 'rpm', name: 'RPM', maps_to: 'osc:rpm',
    channels: 1, block_size: 1, semantic: 'scalar', shapeText: '', unit: 'rpm', initialText: '850', owner: 'tick' };
  const values = bulkDraftValues(base);
  expect(values).toEqual({ shape: [], initial: 850 });
  const rpm = savedPort(null, { ...base, ...values });
  expect(rpm).toMatchObject({ type: 'bulk', timing: 'latest', process: false, channels: 1,
    block_size: 1, sample_format: 'f32', semantic: 'scalar', shape: [], unit: 'rpm',
    model_port: { initial: 850, owner: 'tick' } });
  expect(rpm).not.toHaveProperty('sample_rate');
  expect(portSpec(rpm)).toBe('标量 · f32 · rpm');
  const matrix = { ...base, id: 'weights', channels: 3, block_size: 2, semantic: 'matrix',
    shapeText: '2×3', unit: '', initialText: '[1,2,3,4,5,6]' };
  expect(bulkDraftValues(matrix)).toEqual({ shape: [2, 3], initial: [1,2,3,4,5,6] });
  const out = savedPort(null, { ...matrix, direction: 'output', ...bulkDraftValues({ ...matrix, direction: 'output' }) });
  expect(out).toMatchObject({ semantic: 'matrix', shape: [2,3] });
  expect(out.model_port).not.toHaveProperty('initial');
  expect(out).not.toHaveProperty('timing');
  expect(portSpec(out)).toBe('矩阵 · [2×3] · f32');
  const project = { ...doc, subcomponents: [{ ...sub, ports: [rpm, out] }] };
  const { views, subsMeta } = docToViews(project, []);
  expect(viewsToDoc(views, subsMeta, project).subcomponents[0].ports).toEqual([rpm, out]);
});

test('invalid data shape, allocation or initial values are rejected by the form', () => {
  const bulk = { direction: 'input', channels: 2, block_size: 2, semantic: 'matrix', shapeText: '2×2', initialText: '[0,0,0,0]' };
  for (const change of [{ shapeText: '4' }, { shapeText: '4×2' }, { channels: 1025 }, { channels: 129, block_size: 1, shapeText: '129×1' }, { semantic: 'scalar' },
    { initialText: '0' }, { initialText: '[0,0,0,1e300]' }, { initialText: '[0,0,false,0]' }]) {
    expect(bulkDraftValues({ ...bulk, ...change })).toBeNull();
  }
});


test('complex state model boundary explicitly rejected; audio metadata survives edit',()=>{
 const complex={direction:'input',channels:2,block_size:1,semantic:'scalar',shapeText:'',logical_type:'complex<f32>',initialText:'[1,2]'};
 expect(bulkDraftValues(complex)).toBeNull();
 const audio={id:'carrier',name:'Carrier',type:'audio',direction:'output',maps_to:'n:out',
   channels:2,block_size:24,sample_rate:48000,logical_type:'complex<f32>',semantic:'scalar',shape:[]};
 expect(savedPort(null,audio)).toMatchObject({logical_type:'complex<f32>',semantic:'scalar',shape:[],channels:2,block_size:24});
});
