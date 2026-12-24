// Trace structural wiring, not execution order. Address each concrete graph instance.
const key = (a) => JSON.stringify([a.trail.map(p => p.nodeId || ''), a.node, a.port]);
const last = (a) => a.trail.at(-1).viewKey;
const subKey = (s) => 'sub:' + s.id;

export function tracePort(views, subs, trail, node, port, direction) {
  if (!trail?.length || trail[0].viewKey !== 'main' || !['input','output'].includes(direction)) return [];
  const byView = new Map(subs.map(s => [subKey(s), s]));
  const graphNode = (a) => views[last(a)]?.nodes.find(n => n.id === a.node);
  const origin = { trail, node, port };
  const results = [];
  const reverse = direction === 'input';
  const make = (a, n, p, t = a.trail) => ({ trail: t, node: n, port: p });
  for(let i=1;i<trail.length;i++) {
    const instance = views[trail[i-1].viewKey]?.nodes.find(n=>n.id===trail[i].nodeId);
    if(instance?.data.component!==trail[i].viewKey) return [];
  }

  function visit(a, steps, seen, wired, bindOnly) {
    if (steps.length > 64 || results.length >= 64 || seen.has(key(a))) return;
    const n = graphNode(a);
    if (!n) return;
    bindOnly = bindOnly || n.data.ports?.some(p=>p.id===a.port && p.propagate_drive===false) === true;
    const nextSeen = new Set(seen).add(key(a));
    const composite = byView.get(n.data.component);
    if (wired) {
      if (!composite) {
        results.push({ endpoint: a, steps, bindOnly, complete: !!n.data.ports?.some(p=>p.id===a.port) });
        return;
      }
      // After crossing a real wire, descend the reached composite port, never
      // travel through processing components or back out the original wire.
      const maps = (composite.ports || []).filter(p=>p.id===a.port && p.direction===(reverse?'output':'input'));
      if (maps.length !== 1 || !maps[0].maps_to?.includes(':')) return;
      const [ni, pi] = maps[0].maps_to.split(':');
      if (a.trail.some(p=>p.viewKey===n.data.component)) return;
      const b=make(a,ni,pi,[...a.trail,{viewKey:n.data.component,nodeId:n.id}]);
      visit(b,[...steps,{kind:'mapping',a,b}],nextSeen,true,bindOnly||maps[0].propagate_drive===false);
      return;
    }
    // Before crossing the wire, follow any exports on the current instance upwards.
    for(const e of views[last(a)]?.edges || []) {
      if(e.type && e.type!=='audio') continue;
      if(reverse ? e.target!==a.node || e.targetHandle!==a.port : e.source!==a.node || (e.data?.logicalSourceHandle||e.sourceHandle)!==a.port) continue;
      const b=reverse ? make(a,e.source,e.data?.logicalSourceHandle||e.sourceHandle) : make(a,e.target,e.targetHandle);
      visit(b,[...steps,{kind:'wire',a,b}],nextSeen,true,bindOnly||e.data?.propagate_drive===false);
    }
    if (a.trail.length>1) {
      const sub=byView.get(last(a));
      for(const p of sub?.ports||[]) {
        if(p.maps_to!==a.node+':'+a.port||p.direction!==direction) continue;
        const b=make(a,a.trail.at(-1).nodeId,p.id,a.trail.slice(0,-1));
        visit(b,[...steps,{kind:'mapping',a,b}],nextSeen,false,bindOnly||p.propagate_drive===false);
      }
    }
  }
  visit(origin,[],new Set(),false,false);
  return results;
}
export const traceName = (a) => [...a.trail.slice(1).map(p=>p.nodeId),a.node].join(' / ') + '.' + a.port;
export const crossesLayer = route => route.steps.some(s=>s.kind==='mapping');
