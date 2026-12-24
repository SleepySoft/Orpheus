import { useCallback, useEffect, useRef, useState } from 'react';

const EMPTY = { capture: [], playback: [], enumerated: false, loading: false, error: null };

/** Host-wide discovery; never modifies project, node, or running device state. */
export default function useDeviceInventory(listDevices) {
  const [inventory, setInventory] = useState(EMPTY);
  const inFlight = useRef(null);
  const refresh = useCallback(async (force = true) => {
    if (inFlight.current) return;
    const request = new AbortController();
    inFlight.current = request;
    setInventory(prev => ({ ...prev, loading: true, error: null }));
    try {
      const result = await listDevices({ signal: request.signal, ...(force ? { params: { refresh: 1 } } : {}) });
      if (!result || !Array.isArray(result.capture) || !Array.isArray(result.playback)) {
        throw new Error('invalid device inventory');
      }
      if (inFlight.current === request && !request.signal.aborted) {
        setInventory({ capture: result.capture, playback: result.playback, enumerated: true, loading: false, error: null });
      }
    } catch (error) {
      if (inFlight.current === request && !request.signal.aborted) {
        setInventory(prev => ({ ...prev, loading: false, error: error?.response?.data?.detail || error?.message || 'Unknown error' }));
      }
    } finally {
      if (inFlight.current === request) inFlight.current = null;
    }
  }, [listDevices]);
  useEffect(() => {
    refresh(false);
    return () => { inFlight.current?.abort(); inFlight.current = null; };
  }, [refresh]);
  return { inventory, refresh };
}
