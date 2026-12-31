import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import SpectrumWidget from './SpectrumWidget';

let mockPlotProps;
jest.mock('./plot/Plot', () => function TestPlot(props) {
  mockPlotProps = props;
  return <div data-testid="plot">{props.emptyText}</div>;
});

function frame({ rate = 2000, level = 1e-9 } = {}) {
  const spectrum = Array(1023).fill(0);
  spectrum[1] = level;
  return { rate: { sample_rate: rate }, params: { window_size: 4096 }, probe: { spectrum } };
}

function change(select, value) {
  act(() => {
    select.value = value;
    select.dispatchEvent(new Event('change', { bubbles: true }));
  });
}

test('spectrum controls preserve real coordinates and levels while paused, then resume', () => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement('div');
  const root = createRoot(host);
  const render = data => act(() => root.render(<SpectrumWidget data={data} large />));
  try {
    render(frame());
    expect(mockPlotProps.x.domain).toEqual([0, 500]);
    expect(mockPlotProps.crosshair).toBe(true);
    expect(mockPlotProps.y.domain).toEqual([-250, -170]);
    expect(host.textContent).toContain('-180.0 dB');
    const pause = host.querySelector('button');
    act(() => pause.click());
    expect(pause.getAttribute('aria-pressed')).toBe('true');
    render(frame({ rate: 48000, level: 0.5 }));
    expect(mockPlotProps.series[0].y[1]).toBeCloseTo(-180);
    expect(host.textContent).toContain('Fs 2 kHz');
    change(host.querySelector('select[aria-label="频率坐标"]'), 'log');
    expect(mockPlotProps.x.scale).toBe('log');
    expect(mockPlotProps.series[0].x[0]).toBeGreaterThan(0);
    change(host.querySelector('select[aria-label="幅度量程"]'), 'deep');
    expect(mockPlotProps.y.domain).toEqual([-240, 0]);
    act(() => pause.click());
    expect(pause.getAttribute('aria-pressed')).toBe('false');
    expect(mockPlotProps.series[0].y[0]).toBeCloseTo(-6.0206);
    expect(host.textContent).toContain('Fs 48 kHz');
  } finally {
    act(() => root.unmount());
    delete global.IS_REACT_ACT_ENVIRONMENT;
  }
});

test('unknown input sample rate disables frequency controls instead of assigning 48 kHz', () => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement('div');
  const root = createRoot(host);
  try {
    const data = frame();
    delete data.rate;
    act(() => root.render(<SpectrumWidget data={data} />));
    expect(host.querySelector('select[aria-label="频率范围"]').disabled).toBe(true);
    expect(host.querySelector('select[aria-label="频率坐标"]').disabled).toBe(true);
    expect(mockPlotProps.x.domain).toEqual([0, 1022]);
    expect(mockPlotProps.crosshair).toBe(false);
    expect(mockPlotProps.x.unit).toBe('');
    expect(host.textContent).toContain('采样率待解析');
    expect(host.textContent).toContain('#1');
  } finally {
    act(() => root.unmount());
    delete global.IS_REACT_ACT_ENVIRONMENT;
  }
});
