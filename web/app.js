import * as maplibregl from 'https://unpkg.com/maplibre-gl@6.7.0/dist/maplibre-gl.mjs';

const $ = (id) => document.getElementById(id);
const BOUNDS = [[105.2787833, 20.593695], [106.096144, 21.39158]];
const KIND = { place: 'Khu vực', poi: 'Địa điểm', address: 'Địa chỉ', street: 'Đường', bus_stop: 'Trạm xe buýt' };

const state = {
  from: null, to: null, mode: 'motorcycle', sessionId: null, coords: [], follow: true,
  watchId: null, simTimer: null, sending: false, markers: {}, lastPos: null, active: 'to',
};

const map = new maplibregl.Map({
  container: 'map', style: '/style.json?platform=web', maxBounds: BOUNDS, maxPitch: 75, minZoom: 9,
  hash: true, attributionControl: { compact: false },
});
map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'bottom-right');

map.on('load', () => {
  map.setSky({ 'sky-color': '#8fc3ea', 'horizon-color': '#e6f0f7', 'fog-color': '#eef1f2',
    'sky-horizon-blend': 0.6, 'horizon-fog-blend': 0.6, 'fog-ground-blend': 0.75 });
  map.addSource('route', { type: 'geojson', data: line([]) });
  const layout = { 'line-cap': 'round', 'line-join': 'round' };
  // Under the buildings, so towers hide the road behind them as they do in reality.
  map.addLayer({ id: 'route-casing', type: 'line', source: 'route', layout, paint: { 'line-color': '#fff', 'line-width': 11 } }, 'building-flat');
  map.addLayer({ id: 'route-line', type: 'line', source: 'route', layout, paint: { 'line-color': '#1668d8', 'line-width': 7 } }, 'building-flat');
  drawRoute();
});
map.on('click', (e) => { if (!state.sessionId) pickPoint(e.lngLat); });
map.on('dragstart', () => { if (state.sessionId) { state.follow = false; $('followBtn').hidden = false; } });

const line = (coordinates) => ({ type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates } });
const drawRoute = () => map.getSource('route')?.setData(line(state.coords));

async function api(path, method = 'GET', body) {
  const res = await fetch(path, { method, headers: body && { 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(typeof data.detail === 'string' ? data.detail : data.detail?.valhalla?.error || `Lỗi máy chủ ${res.status}`);
    err.status = res.status;
    throw err;
  }
  return data;
}

function decodePolyline6(s) {
  const out = []; let i = 0, lat = 0, lon = 0;
  const next = () => { let r = 0, shift = 0, b; do { b = s.charCodeAt(i++) - 63; r |= (b & 31) << shift; shift += 5; } while (b >= 32); return r & 1 ? ~(r >> 1) : r >> 1; };
  while (i < s.length) { lat += next(); lon += next(); out.push([lon / 1e6, lat / 1e6]); }
  return out;
}

let toastTimer;
function toast(text) {
  $('toast').textContent = text; $('toast').hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { $('toast').hidden = true; }, 3500);
}
const guard = (fn) => (...a) => Promise.resolve(fn(...a)).catch((e) => toast(e.message));

// ---- Choosing places -------------------------------------------------------
function setPlace(which, place) {
  state[which] = place;
  $(`${which}Input`).value = place?.name || '';
  state.markers[which]?.remove(); delete state.markers[which];
  if (place) state.markers[which] = new maplibregl.Marker({ color: which === 'from' ? '#1d7fd6' : '#b3261e' }).setLngLat([place.lon, place.lat]).addTo(map);
  $('results').hidden = true;
  if (state.from && state.to) return planRoute();
  state.coords = []; drawRoute(); $('routeBox').hidden = true;
  if (place) { map.flyTo({ center: [place.lon, place.lat], zoom: 16.5 }); state.active = which === 'to' ? 'from' : 'to'; }
}

const pickPoint = guard(async ({ lat, lng }) => {
  const which = state.to && !state.from ? 'from' : 'to';
  const { result } = await api(`/api/reverse?lat=${lat}&lon=${lng}`);
  await setPlace(which, { name: result?.name || `${lat.toFixed(5)}, ${lng.toFixed(5)}`, lat, lon: lng });
});

let searchSeq = 0, searchTimer;
async function runSearch(which) {
  const q = $(`${which}Input`).value.trim(), seq = ++searchSeq;
  if (q.length < 2) { $('results').hidden = true; return []; }
  const c = map.getCenter();
  const { results } = await api(`/api/search?q=${encodeURIComponent(q)}&lat=${c.lat}&lon=${c.lng}`);
  if (seq !== searchSeq) return [];
  $('results').replaceChildren(...(results.length ? results.map((r) => {
    const li = document.createElement('li'), b = document.createElement('button'), name = document.createElement('b'), info = document.createElement('span');
    name.textContent = r.name;
    info.textContent = [KIND[r.kind], r.detail, r.distance_m < 1000 ? `${r.distance_m} m` : `${(r.distance_m / 1000).toFixed(1)} km`].filter(Boolean).join(' · ');
    b.type = 'button'; b.append(name, info); b.onclick = guard(() => setPlace(which, r)); li.append(b); return li;
  }) : [Object.assign(document.createElement('p'), { textContent: 'Không tìm thấy. Thử tên khác hoặc chạm vào bản đồ.' })]));
  $('results').hidden = false;
  return results;
}
for (const which of ['from', 'to']) {
  $(`${which}Input`).addEventListener('focus', () => { state.active = which; });
  $(`${which}Input`).addEventListener('input', () => {
    clearTimeout(searchTimer);
    if (!$(`${which}Input`).value) return void setPlace(which, null);
    searchTimer = setTimeout(guard(() => runSearch(which)), 220);
  });
}
$('searchForm').addEventListener('submit', guard(async (e) => {
  e.preventDefault(); clearTimeout(searchTimer);
  const which = state.active, results = await runSearch(which);
  if (results[0]) await setPlace(which, results[0]);
}));

function currentPosition() {
  if (!window.isSecureContext) throw new Error('Định vị trên web cần HTTPS hoặc localhost');
  return new Promise((ok, no) => navigator.geolocation.getCurrentPosition((p) => ok(p.coords),
    () => no(new Error('Không lấy được vị trí. Hãy cho phép trình duyệt dùng vị trí.')), { enableHighAccuracy: true, timeout: 12000 }));
}
$('locateBtn').onclick = guard(async () => {
  const c = await currentPosition();
  await setPlace('from', { name: 'Vị trí của tôi', lat: c.latitude, lon: c.longitude });
});
$('swapBtn').onclick = guard(async () => {
  const { from, to } = state; state.from = null; state.to = null;
  setPlace('from', to); await setPlace('to', from);
});
for (const b of document.querySelectorAll('.modes button')) {
  b.onclick = guard(async () => {
    document.querySelector('.modes .on').classList.remove('on'); b.classList.add('on'); state.mode = b.dataset.mode;
    if (state.from && state.to) await planRoute();
  });
}

// ---- Route and navigation --------------------------------------------------
const routeBody = () => ({ origin: { lat: state.from.lat, lon: state.from.lon }, destination: { lat: state.to.lat, lon: state.to.lon }, mode: state.mode, language: 'vi-VN' });

function showRoute(route) { state.coords = decodePolyline6(route.shape.encoded); drawRoute(); }

let planSeq = 0;
async function planRoute() {
  const seq = ++planSeq;
  const route = await api('/api/navigation/route', 'POST', routeBody());
  if (seq !== planSeq) return;
  showRoute(route);
  $('routeTime').textContent = `${Math.max(1, Math.round(route.summary.duration_s / 60))} phút`;
  $('routeDist').textContent = `${(route.summary.distance_m / 1000).toFixed(1)} km, chưa tính tắc đường`;
  $('routeBox').hidden = false;
  const box = state.coords.reduce((b, c) => b.extend(c), new maplibregl.LngLatBounds(state.coords[0], state.coords[0]));
  const wide = innerWidth > 760;
  map.fitBounds(box, { padding: wide ? { top: 60, right: 70, bottom: 60, left: 430 } : { top: 300, right: 50, bottom: 60, left: 50 }, pitch: 30, bearing: 0, maxZoom: 16.5 });
}

async function begin() {
  const data = await api('/api/navigation/session/start', 'POST', routeBody());
  state.sessionId = data.session_id; state.follow = true; state.lastPos = null;
  showRoute(data.route);
  document.body.classList.add('navigating');
  $('planner').hidden = true; $('navCard').hidden = false; $('stats').hidden = false;
  $('nextInstruction').textContent = data.route.maneuvers?.[0]?.instruction || 'Bắt đầu';
}

const stop = guard(async () => {
  const id = state.sessionId; state.sessionId = null;
  if (state.watchId !== null) navigator.geolocation.clearWatch(state.watchId);
  clearInterval(state.simTimer); state.watchId = null; state.simTimer = null;
  state.markers.me?.remove(); delete state.markers.me;
  document.body.classList.remove('navigating');
  for (const el of ['navCard', 'stats', 'followBtn']) $(el).hidden = true;
  $('planner').hidden = false;
  if (id) await api(`/api/navigation/session/${id}`, 'DELETE');
});

function bearingTo(a, b) {
  const r = Math.PI / 180, dl = (b[0] - a[0]) * r;
  const y = Math.sin(dl) * Math.cos(b[1] * r);
  const x = Math.cos(a[1] * r) * Math.sin(b[1] * r) - Math.sin(a[1] * r) * Math.cos(b[1] * r) * Math.cos(dl);
  return (Math.atan2(y, x) / r + 360) % 360;
}

const ICONS = { 9: '↗', 10: '→', 11: '↘', 12: '↶', 13: '↶', 14: '↙', 15: '←', 16: '↖', 4: '⚑', 5: '⚑', 6: '⚑', 26: '⟳', 27: '⟳' };

async function sendLocation(lat, lon, speedKmh, heading, accuracy) {
  if (!state.sessionId || state.sending) return;
  state.sending = true;
  try {
    const d = await api(`/api/navigation/session/${state.sessionId}/location`, 'POST',
      { lat, lon, speed_kmh: speedKmh, bearing: heading, accuracy_m: Math.min(200, accuracy), timestamp_ms: Date.now() });
    if (!state.sessionId) return;
    if (d.rerouted) { showRoute(d.route); toast('Đã tính lại đường đi'); }
    const at = d.off_route.candidate ? [lon, lat] : [d.snap.lon, d.snap.lat];
    if (!state.markers.me) state.markers.me = new maplibregl.Marker({ element: Object.assign(document.createElement('div'), { className: 'me' }) }).setLngLat(at).addTo(map);
    state.markers.me.setLngLat(at);
    const moved = state.lastPos && (Math.abs(at[0] - state.lastPos[0]) + Math.abs(at[1] - state.lastPos[1]) > 2e-5);
    const dir = heading ?? (moved ? bearingTo(state.lastPos, at) : map.getBearing());
    if (moved || !state.lastPos) state.lastPos = at;
    if (state.follow) map.easeTo({ center: at, zoom: 17.2, pitch: $('view3d').ariaPressed === 'true' ? 62 : 0, bearing: dir, duration: 600 });
    const m = d.next_maneuver;
    $('nextInstruction').textContent = d.progress.arrived ? 'Bạn đã tới nơi' : m?.instruction || 'Đi tiếp';
    $('maneuverDistance').textContent = m && !d.progress.arrived ? (m.distance_m < 1000 ? `${Math.round(m.distance_m)} m` : `${(m.distance_m / 1000).toFixed(1)} km`) : '';
    $('maneuverIcon').textContent = ICONS[m?.type] || '↑';
    const lanes = (d.lane_guidance?.lanes || []).filter((l) => l.recommended).map((l) => l.index);
    $('laneInfo').textContent = lanes.length ? `Đi làn ${lanes.join(', ')}` : '';
    $('eta').textContent = Math.round(d.progress.eta_remaining_s / 60);
    $('remaining').textContent = (d.progress.distance_remaining_m / 1000).toFixed(1);
    $('roadName').textContent = d.snap.current_route_edge?.road_name || 'Đường chưa có tên';
    const cam = d.events_ahead.find((e) => e.kind === 'CAMERA');
    $('eventInfo').textContent = cam ? `Camera sau ${Math.round(cam.distance_m)} m` : '';
    $('speedBadge').hidden = d.speed.limit_kmh == null;
    $('speedBadge').textContent = d.speed.limit_kmh ?? '';
    $('speedBadge').classList.toggle('over', d.speed.overspeed);
    if (d.progress.arrived) { clearInterval(state.simTimer); state.simTimer = null; }
  } catch (e) {
    if (e.status === 404) { await stop(); throw new Error('Phiên dẫn đường đã hết hạn. Hãy bắt đầu lại.'); }
    throw e;
  } finally { state.sending = false; }
}

$('goBtn').onclick = guard(async () => {
  await currentPosition();
  await begin();
  state.watchId = navigator.geolocation.watchPosition(guard(({ coords: c }) =>
    sendLocation(c.latitude, c.longitude, c.speed == null ? null : c.speed * 3.6, Number.isFinite(c.heading) ? c.heading : null, c.accuracy || 8)),
  () => toast('Mất tín hiệu GPS'), { enableHighAccuracy: true, maximumAge: 1000, timeout: 15000 });
});

$('simulateBtn').onclick = guard(async () => {
  await begin();
  // Walk the line at 40 km/h, played 3 times faster.
  const step = 20, points = [state.coords[0]];
  for (let i = 1; i < state.coords.length; i++) {
    const a = state.coords[i - 1], b = state.coords[i];
    const n = Math.ceil(new maplibregl.LngLat(...a).distanceTo(new maplibregl.LngLat(...b)) / step);
    for (let k = 1; k <= n; k++) points.push([a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n]);
  }
  let i = 0;
  state.simTimer = setInterval(guard(() => {
    if (state.sending) return undefined;
    const [lon, lat] = points[Math.min(i++, points.length - 1)];
    return sendLocation(lat, lon, 40, null, 5);
  }), 600);
});

$('stopBtn').onclick = stop;
$('clearBtn').onclick = () => { setPlace('from', null); setPlace('to', null); };
$('followBtn').onclick = () => { state.follow = true; $('followBtn').hidden = true; };
$('view3d').onclick = () => {
  const on = $('view3d').ariaPressed !== 'true';
  $('view3d').ariaPressed = String(on);
  map.setLayoutProperty('building-3d', 'visibility', on ? 'visible' : 'none');
  map.setLayoutProperty('building-flat', 'visibility', on ? 'none' : 'visible');
  map.easeTo({ pitch: on ? 60 : 0 });
};
