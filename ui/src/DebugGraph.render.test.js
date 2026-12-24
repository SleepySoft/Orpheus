import React, { act, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { useDebugTrace } from './DebugGraph';

beforeEach(() => { global.IS_REACT_ACT_ENVIRONMENT = true; });
afterEach(() => { delete global.IS_REACT_ACT_ENVIRONMENT; });

const graph = { revision: 'A', views: { main: { nodes: [] } } };
const base = { project_revision: 'A', session_id: 's', run_id: 1,
  nodes: [], events: [], state: 'READY_PAUSED', paused: false };
test.each([base, { ...base, state: 'PAUSED', paused: true,
  pause_id: 1, current: { kind: 'TICK_BEGIN', seq: 1, tick: 0 } }])(
  'publishing an unbound initial debugger frame settles instead of recursively updating the parent', status => {
    const el = document.createElement('div');
    const root = createRoot(el);
    let renders = 0;
    function Host() {
      const [frame, publish] = useState(null);
      if (++renders > 20) throw Error('debugger parent render loop');
      useDebugTrace({ ...graph, publish }, status, false, false);
      return <span>{frame ? 'ready' : 'waiting'}</span>;
    }
    try {
      act(() => root.render(<Host />));
      expect(el.textContent).toBe('ready');
      expect(renders).toBeLessThan(10);
    } finally {
      act(() => root.unmount());
    }
  });
