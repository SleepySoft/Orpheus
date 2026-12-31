import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import WaveformWidget from './WaveformWidget';

jest.mock('./plot/Plot', () => ({
  __esModule: true,
  default: ({ series, x, y }) => <div data-testid="plot"
    data-values={JSON.stringify(series[0]?.data || [])}
    data-x={JSON.stringify(x.domain)} data-y={JSON.stringify(y.domain)} data-unit={x.unit}/>,
}));

test('node controls freeze one window and resume latest real capture', () => {
  const container = document.createElement('div');
  const root = createRoot(container);
  global.IS_REACT_ACT_ENVIRONMENT = true;
  const data = (waveform, sample_rate) => ({ probe: { waveform }, ports: [
    { direction: 'input', id: 'in', type: 'audio', sample_rate, resolution: { status: 'resolved' } },
  ] });
  const render = d => act(() => root.render(<WaveformWidget data={d}/>));
  const button = label => [...container.querySelectorAll('button')].find(b => b.textContent === label);
  const values = () => JSON.parse(container.querySelector('[data-testid=plot]').dataset.values);
  try {
    render(data([1, 2, 3, 4, 5, 6], 2000));
    expect(button('最新').getAttribute('aria-pressed')).toBe('true');
    expect(container.querySelector('.scope-widget').dataset.scopeState).toBe('latest');
    expect(values()).toEqual([4, 5, 6]);
    act(() => button('暂停').click());
    render(data([20, 30, 40, 50, 60, 70], 48000));
    expect(values()).toEqual([4, 5, 6]);
    expect(container.querySelector('.scope-rate').textContent.replace(/[^0-9]/g, '')).toBe('2000');
    expect(container.querySelector('.scope-widget').dataset.scopeState).toBe('paused');
    act(() => button('继续').click());
    expect(values()).toEqual([50, 60, 70]);
    expect(container.querySelector('.scope-rate').textContent.replace(/[^0-9]/g, '')).toBe('48000');
  } finally {
    act(() => root.unmount());
    delete global.IS_REACT_ACT_ENVIRONMENT;
  }
});

test('enlarged controls provide physical time bases only for the actual rate/window', () => {
  const container = document.createElement('div');
  const root = createRoot(container);
  global.IS_REACT_ACT_ENVIRONMENT = true;
  try {
    const waveform = Array.from({length: 1023}, (_, i) => Math.sin(i / 8));
    act(() => root.render(<WaveformWidget large data={{ probe: { waveform }, rate: { sample_rate: 48000 } }}/>));
    const select = container.querySelector('select[aria-label="显示跨度"]');
    expect([...select.options].map(o => o.value)).toContain('ms:20');
    expect([...select.options].map(o => o.value)).not.toContain('ms:50');
    expect(container.querySelector('[aria-label="触发迟滞"]')).not.toBeNull();
    expect(container.querySelector('[aria-label="触发方向"]')).not.toBeNull();
    expect(container.querySelector('[aria-label="垂直量程"]')).not.toBeNull();
    expect(container.querySelector('[data-testid=plot]').dataset.unit).toBe('ms');
    act(() => root.render(<WaveformWidget large data={{ probe: { waveform } }}/>));
    expect(container.querySelector('[data-testid=plot]').dataset.unit).toBe('样本');
    expect([...select.options].map(o => o.value).some(v => v.startsWith('ms:'))).toBe(false);
  } finally {
    act(() => root.unmount());
    delete global.IS_REACT_ACT_ENVIRONMENT;
  }
});

test('an existing explicit trigger preference is respected when opening a monitor', () => {
  const container=document.createElement('div'),root=createRoot(container);
  global.IS_REACT_ACT_ENVIRONMENT=true;
  try{
    const waveform=Array.from({length:1023},(_,i)=>Math.sin(i/8));
    const data={probe:{waveform},rate:{sample_rate:48000}};
    const settings={mode:'trigger',slope:'rising',level:0,hysteresis:0.005,timebase:'auto',vertical:'fixed'};
    const Wrapper=()=>{const [state,setState]=React.useState({'scope.settings':settings});return <WaveformWidget large data={data} monitor={{state,setState}}/>;};
    act(()=>root.render(<Wrapper/>));
    const buttons=[...container.querySelectorAll('button')];
    expect(buttons.find(b=>b.textContent==='触发').getAttribute('aria-pressed')).toBe('true');
    expect(container.querySelector('.scope-widget').dataset.scopeState).toBe('triggered');
  }finally{act(()=>root.unmount());delete global.IS_REACT_ACT_ENVIRONMENT;}
});
