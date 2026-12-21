// Connection scanning on one dated timetable in the Europe/Luxembourg timezone.
export function plan(network, origin, destination, start) {
  const {stops, edges, labels} = network;
  const origins = [];
  const destinations = new Set();
  for (let i = 0; i < stops.length; i++) {
    if (stops[i][3] === origin) origins.push(i);
    if (stops[i][3] === destination) destinations.add(i);
  }
  if (origin === destination || !origins.length || !destinations.size) return null;
  const reach = Array(stops.length);
  const onboard = new Map();
  const grid = new Map();
  const gcd = 0.006;
  const tile = (lon, lat) => [Math.floor(lon / gcd), Math.floor(lat / gcd)];
  const key = (x, y) => x + '/' + y;
  stops.forEach((s, i) => {
    const id = key(...tile(s[1], s[2]));
    if (!grid.has(id)) grid.set(id, []);
    grid.get(id).push(i);
  });
  const update = (node, state, allowWalk) => {
    if (reach[node] && reach[node].time <= state.time) return;
    reach[node] = state;
    if (!allowWalk) return;
    const [, lon, lat] = stops[node];
    const [x, y] = tile(lon, lat);
    for (let i = -1; i <= 1; i++) for (let j = -1; j <= 1; j++) {
      for (const neighbor of grid.get(key(x + i, y + j)) || []) {
        if (neighbor === node) continue;
        const [, otherLon, otherLat] = stops[neighbor];
        const distance = Math.hypot((lon-otherLon)*72000, (lat-otherLat)*111000);
        if (distance > 360) continue;
        const time = state.time + Math.ceil(distance / 1.2) + 35;
        const walk = {kind:'marche', dep:state.time, arr:time, from:node, to:neighbor};
        update(neighbor, {time, steps:[...state.steps, walk]}, false);
      }
    }
  };
  origins.forEach(node => update(node, {time:start, steps:[]}, false));
  let best = null;
  for (const [dep, arr, from, to, trip, label, pickup, dropoff] of edges) {
    if (dep < start) continue;
    if (best && dep > best.time) break;
    const waiting = reach[from];
    const riding = onboard.get(trip);
    const continuing = riding && riding.node === from;
    const canBoard = pickup && waiting && waiting.time + (waiting.steps.length ? 240 : 0) <= dep;
    if (!continuing && !canBoard) continue;
    let steps;
    if (continuing) {
      const current = riding.steps.at(-1);
      steps = [...riding.steps.slice(0, -1), {...current, arr, to}];
    } else {
      steps = [...waiting.steps, {kind:labels[label][1], service:labels[label], dep, arr, from, to}];
    }
    onboard.set(trip, {node:to, steps});
    if (dropoff) {
      update(to, {time:arr, steps}, true);
      // Walking may reach a different stop in the destination municipality.
      if (destinations.has(to) && (!best || arr < best.time)) best = {time:arr, steps};
    }
  }
  for (const node of destinations) {
    const candidate = reach[node];
    if (candidate?.steps.length && (!best || candidate.time < best.time)) best = candidate;
  }
  return best;
}
