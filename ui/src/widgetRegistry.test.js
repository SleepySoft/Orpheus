import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { registerWidget, resolveWidget, normalizeOptions, registeredWidgets } from './widgetRegistry';
import ParamField from './widgets';

let container; let root;
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => { act(() => root.unmount()); container.remove(); });

test('注册表解析优先级：显式名 > 自动匹配 > 回退 null', () => {
  const Explicit = () => null;
  const AutoA = () => null;
  const AutoB = () => null;
  registerWidget('test_explicit_priority', Explicit);
  registerWidget('test_auto_a_priority', AutoA, { matches: (s) => s.id === 'auto_a' });
  registerWidget('test_auto_b_priority', AutoB, { matches: (s) => s.id === 'auto_b' });

  // 显式命名直接命中，不看 matches。
  expect(resolveWidget({ id: 'auto_a', widget: 'test_explicit_priority' }, {})).toBe(Explicit);
  // 未显式声明时按注册顺序首个 matches 命中。
  expect(resolveWidget({ id: 'auto_a', type: 'int' }, {})).toBe(AutoA);
  // matches 未命中返回 null，调用方回退类型推断。
  expect(resolveWidget({ id: 'other', type: 'string' }, {})).toBeNull();
  // 未知显式名同样回退，不抛错。
  expect(resolveWidget({ id: 'x', widget: 'no_such_widget' }, {})).toBeNull();
});

test('normalizeOptions 规整标量与 value/label 映射，并支持动态来源', () => {
  expect(normalizeOptions({ options: [0, 1] })).toEqual([{ value: 0, label: '0' }, { value: 1, label: '1' }]);
  expect(normalizeOptions({ options: [{ value: 0, label: '宿主输入' }] }))
    .toEqual([{ value: 0, label: '宿主输入' }]);
  expect(normalizeOptions({ options_source: 'devices' }, { dynamicOptions: { devices: [{ value: 'd', label: '设备' }] } }))
    .toEqual([{ value: 'd', label: '设备' }]);
});

test('segmented：2-4 个静态 options 零配置命中，点击选项提交原值类型', () => {
  const onChange = jest.fn();
  const schema = { id: 'mode', name: '方向', type: 'int', default: 0, options: [{ value: 0, label: '宿主输入' }, { value: 1, label: '宿主输出' }] };
  act(() => root.render(<ParamField schema={schema} value={0} onChange={onChange} />));
  const buttons = container.querySelectorAll('.segmented-widget button');
  expect(buttons).toHaveLength(2);
  expect(buttons[0].className).toContain('active');
  expect(buttons[1].className).not.toContain('active');
  act(() => buttons[1].click());
  expect(onChange).toHaveBeenCalledWith('mode', 1);
});

test('segmented：超过 4 个选项不自动命中，仍走下拉框', () => {
  const schema = { id: 'many', type: 'int', options: [1, 2, 3, 4, 5].map((v) => ({ value: v, label: `选项${v}` })) };
  act(() => root.render(<ParamField schema={schema} value={1} onChange={jest.fn()} />));
  expect(container.querySelector('.segmented-widget')).toBeNull();
  expect(container.querySelector('select')).not.toBeNull();
});

test('n_select：按节点组件与参数名自动命中，路数随 inputs 变化且当前路高亮', () => {
  const onChange = jest.fn();
  const schema = { id: 'select', name: '选择输入', type: 'int', default: 1 };
  const ctx = { nodeData: { component: 'orpheus.builtin.n_way_mux', params: { inputs: 4 } } };
  act(() => root.render(<ParamField schema={schema} value={3} onChange={onChange} ctx={ctx} />));
  const cells = container.querySelectorAll('.n-select-cell');
  expect(cells).toHaveLength(4);
  expect(cells[2].className).toContain('active');
  act(() => cells[0].click());
  expect(onChange).toHaveBeenCalledWith('select', 1);

  // 其它组件的同名参数不命中，回退数字框。
  const otherCtx = { nodeData: { component: 'orpheus.builtin.other', params: { inputs: 4 } } };
  act(() => root.render(<ParamField schema={schema} value={3} onChange={onChange} ctx={otherCtx} />));
  expect(container.querySelector('.n-select-widget')).toBeNull();
  expect(container.querySelector('input[type="number"]')).not.toBeNull();
});

test('内置控件已注册且 matches 不影响显式 select', () => {
  const names = registeredWidgets().map((w) => w.name);
  for (const builtin of ['number', 'text', 'slider', 'select', 'checkbox', 'file', 'placeholder_ports']) {
    expect(names).toContain(builtin);
  }
  const onChange = jest.fn();
  const schema = { id: 'm', type: 'int', widget: 'select', options: [{ value: 0, label: '甲' }, { value: 1, label: '乙' }] };
  act(() => root.render(<ParamField schema={schema} value={0} onChange={onChange} />));
  expect(container.querySelector('select')).not.toBeNull();
});


test('host input follows source category, output uses playback, default remains available', () => {
  const schema = {id:'device',type:'string',options_source:'devices',widget:'select'};
  const inventory={capture:[{name:'Mic'}],playback:[{name:'Speakers'}],enumerated:true};
  const context=(component,source)=>({dynamicOptions:{devices:inventory},nodeData:{component,params:{source}}});
  const inId='orpheus.builtin.device_in';
  expect(normalizeOptions(schema,context(inId,'microphone')).map(o=>o.value)).toEqual(['','Mic']);
  expect(normalizeOptions(schema,context(inId,'loopback')).map(o=>o.value)).toEqual(['','Speakers']);
  expect(normalizeOptions(schema,context('orpheus.builtin.device_out')).map(o=>o.value)).toEqual(['','Speakers']);
  const onChange=jest.fn();
  act(()=>root.render(<ParamField schema={schema} value="Mic" ctx={context(inId,'microphone')} onChange={onChange}/>));
  expect(container.querySelector('select').value).toBe('Mic');
  act(()=>root.render(<ParamField schema={schema} value="Mic" ctx={context(inId,'loopback')} onChange={onChange}/>));
  const select=container.querySelector('select');
  expect(select.value).toBe('Mic');
  expect(select.querySelector('option:checked').disabled).toBe(true);
  expect(container.querySelector('[role="status"]')).not.toBeNull();
  expect(onChange).not.toHaveBeenCalled();
  act(()=>{select.value='Speakers'; select.dispatchEvent(new Event('change',{bubbles:true}));});
  expect(onChange).toHaveBeenCalledWith('device','Speakers');
});
