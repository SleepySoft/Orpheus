import React from 'react';

// One node can present a mini plot and an enlarged portal at the same time.
// They share the captured frame and controls, while only the active view feeds
// new frames to state; this avoids two autoscale/trigger updates for one poll.
export function useMonitorField(monitor, key, initial) {
  const [local, setLocal] = React.useState(initial);
  const setter = monitor?.setState;
  const fallback = React.useRef(local);
  const value = monitor && Object.prototype.hasOwnProperty.call(monitor.state, key)
    ? monitor.state[key] : local;
  const set = React.useCallback(update => {
    if (!setter) return setLocal(update);
    setter(previous => {
      const old = Object.prototype.hasOwnProperty.call(previous, key) ? previous[key] : fallback.current;
      const next = typeof update === 'function' ? update(old) : update;
      return Object.is(next, old) ? previous : { ...previous, [key]: next };
    });
  }, [setter, key]);
  return [value, set];
}
