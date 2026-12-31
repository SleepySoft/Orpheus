/** graphUtils 纯函数测试：形状求值/比较、控制 handle、doc↔views 往返（含 control_connections）。 */

import {
  CTL_PREFIX,
  alterGroupScreenBounds,
  alterGroups,
  ctlParamId,
  docToViews,
  manualNodeSizes,
  isControlHandle,
  resolveShape,
  resolvePorts,
  resolvedDriveEdges,
  shapeEquals,
  shapeText,
  subCatalogEntry,
  viewsToDoc,
} from './graphUtils';

test('只传数据的连接保存后仍保留，不派生调用', () => {
  const component = { id: 'test.stage', ports: [
    { id: 'in', direction: 'input', type: 'audio', process: true },
    { id: 'out', direction: 'output', type: 'audio', drive_port_no: 1 },
  ] };
  const connection = { from: 'a:out', to: 'b:in', propagate_drive: false };
  const document = { graph: {
    nodes: ['a', 'b'].map((id) => ({ id, component: component.id, position: { x: 0, y: 0 } })),
    connections: [connection],
  } };
  const { views, subsMeta } = docToViews(document, [component]);
  expect(viewsToDoc(views, subsMeta, document).graph.connections).toEqual([connection]);
  expect(resolvedDriveEdges(views.main.nodes, views.main.edges)).toEqual([]);
  const normal = { ...views.main.edges[0], data: {} };
  expect(resolvedDriveEdges(views.main.nodes, [normal])).toHaveLength(1);
});

describe('显式可选数据端口', () => {
  const component = {
    ports: [{ id: 'value', direction: 'output', type: 'control', channels: 1, block_size: 1,
      count: 'param:enabled', optional: true }],
    parameters: [{ id: 'enabled', type: 'int', default: 0 }],
  };
  test('默认关闭不生成引脚，启用后保持标量元数据', () => {
    expect(resolvePorts(component, {})).toEqual([]);
    expect(resolvePorts(component, { enabled: 0 })).toEqual([]);
    const [port] = resolvePorts(component, { enabled: 1 });
    expect(port).toMatchObject({ id: 'value0', type: 'control', channels: 1, block_size: 1 });
  });
  test('复合组件目录保留非音频端口类型与尺寸', () => {
    const port = { id: 'level', direction: 'output', type: 'control', channels: 1, block_size: 1 };
    expect(subCatalogEntry({ id: 'test', ports: [port] }).ports).toEqual([port]);
  });
});

describe('动态出口的局部驱动编号', () => {
  const component = {
    ports: [
      { id: 'head', direction: 'output', drive_port_no: 1 },
      { id: 'items', direction: 'output', count: 'param:ports', optional: true,
        drive_port_no: 5, drive_divide: 999 },
      { id: 'tail', direction: 'output', drive_port_no: 100 },
    ],
    parameters: [{ id: 'ports', type: 'int', default: 1 }],
  };
  test.each([0, 1, 3])('数量%s仅改变组内引脚，不改变后续固定出口编号', (count) => {
    const ports = resolvePorts(component, { ports: count });
    expect(ports.map(({ id, drive_port_no }) => [id, drive_port_no])).toEqual([
      ['head', 1],
      ...Array.from({ length: count }, (_, i) => [`items${i}`, 5 + i]),
      ['tail', 100],
    ]);
    expect(ports.filter(({ id }) => id.startsWith('items'))
      .every(({ drive_divide }) => drive_divide === 999)).toBe(true);
  });
});

// 最小组件目录：gain（bindable gain_db）/ level_detect（control_source level）/ matrix（shape 表达式）
const catalog = [
  {
    id: 'orpheus.builtin.gain',
    name: '增益',
    ports: [
      { id: 'in', direction: 'input', type: 'audio' },
      { id: 'out', direction: 'output', type: 'audio' },
    ],
    parameters: [
      { id: 'gain_db', type: 'float', default: 0.0, bindable: true },
      { id: 'channels', type: 'int', default: 2 },
    ],
  },
  {
    id: 'orpheus.builtin.level_detect',
    name: '电平检测',
    ports: [
      { id: 'in', direction: 'input', type: 'audio' },
      { id: 'out', direction: 'output', type: 'audio' },
    ],
    parameters: [
      { id: 'level', type: 'float', default: 0.0, readback: true, control_source: true },
      { id: 'channels', type: 'int', default: 2 },
    ],
  },
  {
    id: 'orpheus.builtin.matrix_mul',
    name: '矩阵乘法',
    ports: [
      { id: 'in', direction: 'input', type: 'audio' },
      { id: 'out', direction: 'output', type: 'audio' },
    ],
    parameters: [
      { id: 'rows', type: 'int', default: 2 },
      { id: 'cols', type: 'int', default: 2 },
      { id: 'matrix', type: 'string', default: '1, 0, 0, 1', shape: ['param:rows', 'param:cols'] },
    ],
  },
  {
    id: 'orpheus.builtin.access_bridge',
    name: '访问桥',
    bridge_config: true,
    ports: [],
    parameters: [
      { id: 'transport', type: 'string', default: 'uart' },
      { id: 'codec', type: 'string', default: 'olink' },
      { id: 'enabled', type: 'bool', default: true },
      { id: 'resource', type: 'string', default: '' },
      { id: 'baud', type: 'int', default: 921600 },
      { id: 'probe_interval_ms', type: 'float', default: 200 },
    ],
  },
  {
    id: 'orpheus.builtin.uart_link',
    name: '串口链路',
    ports: [],
    parameters: [
      { id: 'link_name', type: 'string', default: '' },
      { id: 'baud', type: 'int', default: 921600 },
      { id: 'probe_interval_ms', type: 'float', default: 200 },
    ],
  },
];

describe('resolveShape', () => {
  const matrix = catalog[2];

  test('空/缺省声明 = 标量 []', () => {
    expect(resolveShape(undefined, {}, matrix)).toEqual([]);
    expect(resolveShape([], {}, matrix)).toEqual([]);
  });

  test('整数常量直接通过', () => {
    expect(resolveShape([4], {}, matrix)).toEqual([4]);
  });

  test('param: 引用按节点参数求值', () => {
    expect(resolveShape(matrix.parameters[2].shape, { rows: 2, cols: 3 }, matrix)).toEqual([2, 3]);
  });

  test('节点未给值时回退 manifest 默认值', () => {
    expect(resolveShape(matrix.parameters[2].shape, {}, matrix)).toEqual([2, 2]);
  });

  test('求值失败（未知参数且无默认值）返回 null', () => {
    expect(resolveShape(['param:nope'], {}, matrix)).toBeNull();
    expect(resolveShape(['abc'], {}, matrix)).toBeNull();
  });
});

describe('shapeText / shapeEquals', () => {
  test('标量 ·、数组 [n]、矩阵 [r×c]、未知 ?', () => {
    expect(shapeText([])).toBe('·');
    expect(shapeText([2])).toBe('[2]');
    expect(shapeText([2, 2])).toBe('[2×2]');
    expect(shapeText(null)).toBe('?');
    expect(shapeText(undefined)).toBe('?');
  });

  test('严格相等（null 不相等）', () => {
    expect(shapeEquals([], [])).toBe(true);
    expect(shapeEquals([2, 2], [2, 2])).toBe(true);
    expect(shapeEquals([2], [2, 2])).toBe(false);
    expect(shapeEquals([], [1])).toBe(false);
    expect(shapeEquals(null, [])).toBe(false);
    expect(shapeEquals(null, null)).toBe(false);
  });
});

describe('alter 组可视化', () => {
  const nodes = [
    { id: 'a', position: { x: 10, y: 20 }, width: 100, height: 60, data: { alters: ['b'] } },
    { id: 'b', position: { x: 210, y: 120 }, width: 120, height: 80, data: { alters: ['a', 'c'] } },
    { id: 'c', position: { x: 380, y: 40 }, width: 90, height: 70, data: { alters: [] } },
    { id: 'solo', position: { x: 0, y: 0 }, data: { alters: [] } },
  ];

  test('按无向 alters 引用求连通组', () => {
    expect(alterGroups(nodes)).toEqual([['a', 'b', 'c']]);
  });

  test('包围盒随 viewport 平移缩放且包含节点尺寸', () => {
    expect(alterGroupScreenBounds(nodes, ['a', 'b', 'c'], { x: 5, y: 7, zoom: 2 }, 10))
      .toEqual({ left: 15, top: 15, width: 940, height: 402 });
  });
});

describe('控制 handle 工具', () => {
  test('isControlHandle / ctlParamId', () => {
    expect(isControlHandle(`${CTL_PREFIX}gain_db`)).toBe(true);
    expect(isControlHandle('in')).toBe(false);
    expect(isControlHandle(undefined)).toBe(false);
    expect(ctlParamId(`${CTL_PREFIX}gain_db`)).toBe('gain_db');
    expect(ctlParamId('in')).toBe('in');
  });
});

describe('docToViews → viewsToDoc 往返（含 control_connections）', () => {
  const doc = {
    version: '0.1.0',
    metadata: { name: 't' },
    graph: {
      nodes: [
        { id: 'lvl', component: 'orpheus.builtin.level_detect', params: { channels: 2 } },
        { id: 'g', component: 'orpheus.builtin.gain', params: { channels: 2 } },
      ],
      connections: [{ from: 'lvl:out', to: 'g:in' }],
    },
    control_connections: [{ from: 'lvl:level', to: 'g:gain_db' }],
  };

  test('音频边与控制边同时进 views，控制边 id 前缀 ec-、handle 带 ctl:', () => {
    const { views } = docToViews(doc, catalog);
    const edges = views.main.edges;
    expect(edges).toHaveLength(2);
    const audio = edges.find((e) => e.type !== 'control');
    const ctlEdge = edges.find((e) => e.type === 'control');
    expect(audio.id).toBe('e-lvl:out-g:in');
    expect(ctlEdge.id).toBe('ec-lvl:level-g:gain_db');
    expect(ctlEdge.sourceHandle).toBe('ctl:level');
    expect(ctlEdge.targetHandle).toBe('ctl:gain_db');
  });

    test('节点 Task 归属往返保持不变', () => {
      const taskDoc = {
        ...doc,
        graph: {
          ...doc.graph,
          nodes: doc.graph.nodes.map((node, index) => ({
            ...node,
            task: index === 0 ? 'producer' : 'consumer',
          })),
        },
      };
      const { views, subsMeta } = docToViews(taskDoc, catalog);
      const out = viewsToDoc(views, subsMeta, taskDoc);
      expect(out.graph.nodes.map((node) => node.task)).toEqual(['producer', 'consumer']);
    });

  test('写回：控制边剥 ctl: 前缀回 control_connections，音频边进 connections', () => {
    const { views, subsMeta } = docToViews(doc, catalog);
    const out = viewsToDoc(views, subsMeta, doc);
    expect(out.graph.connections).toEqual([{ from: 'lvl:out', to: 'g:in' }]);
    expect(out.control_connections).toEqual([{ from: 'lvl:level', to: 'g:gain_db' }]);
  });

  test('无控制边时省略 control_connections 段', () => {
    const noCtl = {
      ...doc,
      control_connections: undefined,
    };
    const { views, subsMeta } = docToViews(noCtl, catalog);
    expect(views.main.edges.every((e) => e.type !== 'control')).toBe(true);
    const out = viewsToDoc(views, subsMeta, noCtl);
    expect('control_connections' in out).toBe(false);
  });

  test('子组件公开参数成为控制 handle 并无损往返', () => {
    const subDoc = {
      ...doc,
      graph: {
        nodes: [{ id: 'chain1', component: 'chain', params: { gain: -12 } }],
        connections: [],
      },
      control_connections: [{ from: 'chain1:level', to: 'chain1:gain' }],
      subcomponents: [{
        id: 'chain',
        ports: [],
        public_parameters: [
          { id: 'level', direction: 'output', maps_to: 'meter:level', type: 'float', control_source: true },
          { id: 'gain', direction: 'input', maps_to: 'gain:gain_db', type: 'float', default: -6, bindable: true },
        ],
        graph: { nodes: [], connections: [] },
      }],
    };
    const { views, subsMeta } = docToViews(subDoc, catalog);
    expect(views.main.nodes[0].data.component).toBe('sub:chain');
    const params = views.main.nodes[0].data.parameters;
    expect(params.find((p) => p.id === 'level').control_source).toBe(true);
    expect(params.find((p) => p.id === 'gain').bindable).toBe(true);
    const out = viewsToDoc(views, subsMeta, subDoc);
    expect(out.graph.nodes[0].component).toBe('chain');
    expect(out.subcomponents[0].public_parameters).toEqual(subDoc.subcomponents[0].public_parameters);
  });

  test('子组件视图中的复合节点仍可递归打开并无损往返', () => {
    const recursiveDoc = {
      ...doc,
      graph: {
        nodes: [{ id: 'system', component: 'parent', params: {} }],
        connections: [],
      },
      subcomponents: [
        {
          id: 'parent',
          ports: [],
          graph: {
            nodes: [{ id: 'bank', component: 'child', params: {} }],
            connections: [],
          },
        },
        {
          id: 'child',
          ports: [],
          graph: {
            nodes: [{ id: 'gain', component: 'orpheus.builtin.gain', params: {} }],
            connections: [],
          },
        },
      ],
    };
    const { views, subsMeta } = docToViews(recursiveDoc, catalog);
    expect(views.main.nodes[0].data.component).toBe('sub:parent');
    expect(views['sub:parent'].nodes[0].data.component).toBe('sub:child');
    const out = viewsToDoc(views, subsMeta, recursiveDoc);
    expect(out.subcomponents.find((sub) => sub.id === 'parent').graph.nodes[0].component).toBe('child');
  });

  test('placeholder 组件把阻塞原因传给画布节点', () => {
    const placeholder = {
      id: 'external.pending',
      name: '待蒸馏算法',
      package_type: 'placeholder',
      blockers: [{ id: 'golden', gate: 'golden', reason: '尚未对拍' }],
      ports: [],
      parameters: [],
    };
    const placeholderDoc = {
      ...doc,
      graph: { nodes: [{ id: 'pending', component: placeholder.id }], connections: [] },
    };
    const { views } = docToViews(placeholderDoc, [...catalog, placeholder]);
    expect(views.main.nodes[0].data.packageType).toBe('placeholder');
    expect(views.main.nodes[0].data.blockers).toEqual(placeholder.blockers);
  });

  test('typed bus 元数据不生成第三种边，标准音频连接正常往返', () => {
    const projection = {
      runtime_nodes: { runtime_a: 'a', runtime_b: 'b' },
      types: [
        { id: 'audio320', kind: 'audio', shape: [10, 32] },
        { id: 'audio1024', kind: 'audio', shape: [32, 32] },
        { id: 'state168', kind: 'bulk', shape: [168] },
        { id: 'state169', kind: 'event', shape: [169] },
      ],
      buses: [
        { id: 'a_to_b', producer_runtime: 'runtime_a', consumer_runtime: 'runtime_b', total_words: 488, semantic_summary: {
          audio: '自适应音频 10ch × 32帧', control: '当前增益 26/70/70 + Fade 2',
        }, fields: [
          { id: 'audio', type_ref: 'audio320', offset_words: 0 },
          { id: 'current', type_ref: 'state168', offset_words: 320 },
        ], atomicity: 'unverified' },
        { id: 'b_to_a', producer_runtime: 'runtime_b', consumer_runtime: 'runtime_a', total_words: 1193, semantic_summary: {
          audio: '多组音频 1/2/7/22ch × 32帧', control: '目标增益 26/70/70 + Sequence',
        }, fields: [
          { id: 'audio', type_ref: 'audio1024', offset_words: 0 },
          { id: 'targets', type_ref: 'state169', offset_words: 1024 },
        ], atomicity: 'unverified' },
      ],
    };
    const busDoc = {
      ...doc,
      graph: {
        nodes: [
          { id: 'a', component: 'orpheus.builtin.gain' },
          { id: 'b', component: 'orpheus.builtin.gain' },
        ],
        connections: [{ from: 'a:out', to: 'b:in' }],
      },
      control_connections: [],
      algorithm_projection: projection,
    };
    const { views, subsMeta } = docToViews(busDoc, catalog);
    expect(views.main.edges).toHaveLength(1);
    expect(views.main.edges[0]).toMatchObject({
      source: 'a', target: 'b', sourceHandle: 'out', targetHandle: 'in',
    });
    const out = viewsToDoc(views, subsMeta, busDoc);
    expect(out.graph.connections).toEqual([{ from: 'a:out', to: 'b:in' }]);
    expect(out.algorithm_projection).toEqual(projection);
  });

  test('顶层 bridges 投影为无端口节点并保存回顶层', () => {
    const bridgeDoc = {
      ...doc,
      graph: { nodes: [], connections: [] },
      bridges: [{
        id: 'debug_uart', transport: 'uart', codec: 'olink', enabled: true,
        params: { resource: 'uart2', baud: 115200, probe_interval_ms: 50 },
        position: { x: 40, y: 80 },
      }],
    };
    const { views, subsMeta } = docToViews(bridgeDoc, catalog);
    const node = views.main.nodes[0];
    expect(node.id).toBe('debug_uart');
    expect(node.data.component).toBe('orpheus.builtin.access_bridge');
    expect(node.data.ports).toEqual([]);
    expect(node.data.params.transport).toBe('uart');
    const out = viewsToDoc(views, subsMeta, bridgeDoc);
    expect(out.graph.nodes).toEqual([]);
    expect(out.bridges).toEqual(bridgeDoc.bridges);
  });

  test('旧 uart_link 节点首次保存迁移到 bridges', () => {
    const legacy = {
      ...doc,
      graph: {
        nodes: [{
          id: 'legacy_link', component: 'orpheus.builtin.uart_link',
          params: { link_name: 'uart0', baud: 921600, probe_interval_ms: 100 },
          position: { x: 20, y: 30 },
        }],
        connections: [],
      },
    };
    const { views, subsMeta } = docToViews(legacy, catalog);
    const out = viewsToDoc(views, subsMeta, legacy);
    expect(out.graph.nodes).toEqual([]);
    expect(out.bridges[0]).toMatchObject({
      id: 'legacy_link', transport: 'uart', codec: 'olink', enabled: true,
      params: { link_name: 'uart0', baud: 921600, probe_interval_ms: 100 },
      position: { x: 20, y: 30 },
    });
  });
});

test('manual node sizes round trip in layout without persisting observer measurements', () => {
  const doc = { graph: { nodes: [{ id: 'x', component: 'test.demo' }, { id: 'y', component: 'test.demo' }], connections: [] },
    layout: { version: 1, views: {}, node_ui: { main: { x: { exposedPorts: ['out'] } } } } };
  const { views, subsMeta } = docToViews(doc, []);
  const nodes = manualNodeSizes(views.main.nodes, [
    { id: 'x', type: 'dimensions', updateStyle: true, dimensions: { width: 440, height: 280 } },
    { id: 'y', type: 'dimensions', dimensions: { width: 260, height: 120 } },
  ]);
  const next = viewsToDoc({ main: { ...views.main, nodes } }, subsMeta, doc);
  expect(next.layout.node_ui.main).toEqual({ x: { exposedPorts: ['out'], size: { width: 440, height: 280 } } });
  expect(next.graph.nodes[0]).not.toHaveProperty('size');
  const restored = docToViews(next, []).views.main.nodes;
  expect(restored[0].style).toEqual({ width: 440, height: 280 });
  expect(restored[1].style).toBeUndefined();
});
