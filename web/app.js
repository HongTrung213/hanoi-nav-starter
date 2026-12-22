import * as maplibregl from 'https://unpkg.com/maplibre-gl@6.7.0/dist/maplibre-gl.mjs';

const $ = (id) => document.getElementById(id);
const API = window.location.origin;
const state = {
  sessionId: null,
  route: null,
  routeCoords: [],
  gpsWatchId: null,
  simulationTimer: null,
  userMarker: null,
  snapMarker: null,
  follow: true,
  simulationIndex: 0,
};

const mapStyle = {
  version: 8,
  sources: {
    osm: {
      type: 'raster',
      tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
      tileSize: 256,
      attribution: '© OpenStreetMap contributors',
      maxzoom: 19,
    },
  },
  layers: [{ id: 'osm', type: 'raster', source: 'osm' }],
};

const map = new maplibregl.Map({
  container: 'map',
  style: mapStyle,
  center: [105.8342, 21.0278],
  zoom: 12.3,
  pitch: 0,
  attributionControl: true,
});
map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'bottom-right');

map.on('load', () => {
  map.addSource('route', { type: 'geojson', data: emptyLine() });
  map.addLayer({
    id: 'route-casing', type: 'line', source: 'route',
    paint: { 'line-color': '#ffffff', 'line-width': 9, 'line-opacity': 0.9 },
    layout: { 'line-cap': 'round', 'line-join': 'round' },
  });
  map.addLayer({
    id: 'route-line', type: 'line', source: 'route',
    paint: { 'line-color': '#2563eb', 'line-width': 6 },
    layout: { 'line-cap': 'round', 'line-join': 'round' },
  });
  if (state.routeCoords.length) {
    map.getSource('route').setData({ type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: state.routeCoords } });
  }
});

function emptyLine() {
  return { type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: [] } };
}

function decodePolyline6(encoded) {
  let index = 0, lat = 0, lon = 0;
  const coords = [];
  while (index < encoded.length) {
    let result = 0, shift = 0, b;
    do { b = encoded.charCodeAt(index++) - 63; result |= (b & 0x1f) << shift; shift += 5; } while (b >= 0x20);
    lat += (result & 1) ? ~(result >> 1) : (result >> 1);
    result = 0; shift = 0;
    do { b = encoded.charCodeAt(index++) - 63; result |= (b & 0x1f) << shift; shift += 5; } while (b >= 0x20);
    lon += (result & 1) ? ~(result >> 1) : (result >> 1);
    coords.push([lon / 1e6, lat / 1e6]);
  }
  return coords;
}

function fitRoute(coords) {
  if (!coords.length) return;
  const bounds = coords.reduce((b, c) => b.extend(c), new maplibregl.LngLatBounds(coords[0], coords[0]));
  map.fitBounds(bounds, { padding: { top: 150, right: 60, bottom: 150, left: 60 }, duration: 700, maxZoom: 16 });
}

function setRoute(route, fit = true) {
  state.route = route;
  state.routeCoords = decodePolyline6(route.shape.encoded);
  const src = map.getSource('route');
  if (src) src.setData({ type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: state.routeCoords } });
  if (fit) fitRoute(state.routeCoords);
}

async function jsonFetch(path, options = {}) {
  const res = await fetch(`${API}${path}`, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail || data));
  return data;
}

function requestBody() {
  return {
    origin: { lat: Number($('originLat').value), lon: Number($('originLon').value) },
    destination: { lat: Number($('destLat').value), lon: Number($('destLon').value) },
    mode: $('mode').value,
    language: 'vi-VN',
  };
}

async function startSession() {
  await stopSession(true);
  toast('Đang tính tuyến...');
  const data = await jsonFetch('/api/navigation/session/start', { method: 'POST', body: JSON.stringify(requestBody()) });
  state.sessionId = data.session_id;
  setRoute(data.route);
  $('stopBtn').disabled = false;
  $('instructionCard').classList.remove('hidden');
  $('statsPanel').classList.remove('hidden');
  $('roadPanel').classList.remove('hidden');
  updateInitialRoute(data.route);
  toast(`Đã tạo tuyến ${(data.route.summary.distance_m / 1000).toFixed(2)} km`);
  return data;
}

async function stopSession(deleteRemote = true) {
  if (state.gpsWatchId !== null) {
    navigator.geolocation.clearWatch(state.gpsWatchId);
    state.gpsWatchId = null;
  }
  if (state.simulationTimer) {
    clearInterval(state.simulationTimer);
    state.simulationTimer = null;
  }
  if (deleteRemote && state.sessionId) {
    try { await jsonFetch(`/api/navigation/session/${state.sessionId}`, { method: 'DELETE' }); } catch (_) {}
  }
  state.sessionId = null;
  $('stopBtn').disabled = true;
}

function updateInitialRoute(route) {
  $('remaining').textContent = `${(route.summary.distance_m / 1000).toFixed(2)} km`;
  $('eta').textContent = `${Math.round(route.summary.duration_s / 60)} phút`;
  $('progress').textContent = '0%';
  $('offset').textContent = '-- m';
  const first = route.maneuvers?.[0];
  $('nextInstruction').textContent = first?.instruction || 'Bắt đầu hành trình';
  $('maneuverDistance').textContent = 'Bắt đầu';
  updateSpeed(null, false);
}

function updateSpeed(limit, overspeed) {
  const el = $('speedBadge');
  el.textContent = limit ?? '--';
  el.classList.toggle('unknown', limit == null);
  el.classList.toggle('overspeed', !!overspeed);
}

function maneuverSymbol(type) {
  if ([10, 11, 12].includes(type)) return '↱';
  if ([15, 16, 17].includes(type)) return '↰';
  if ([24].includes(type)) return '↖';
  if ([9].includes(type)) return '↗';
  if ([13, 14].includes(type)) return '↶';
  if ([26, 27].includes(type)) return '⟳';
  return '↑';
}

function setMarker(kind, lon, lat) {
  const key = kind === 'user' ? 'userMarker' : 'snapMarker';
  if (!state[key]) {
    const el = document.createElement('div');
    el.className = kind === 'user' ? 'user-dot' : 'snap-dot';
    state[key] = new maplibregl.Marker({ element: el, anchor: 'center' }).setLngLat([lon, lat]).addTo(map);
  } else {
    state[key].setLngLat([lon, lat]);
  }
}

async function sendLocation(lat, lon, speedKmh = null, bearing = null, accuracyM = 8) {
  if (!state.sessionId) return;
  const data = await jsonFetch(`/api/navigation/session/${state.sessionId}/location`, {
    method: 'POST',
    body: JSON.stringify({ lat, lon, speed_kmh: speedKmh, bearing, accuracy_m: accuracyM, timestamp_ms: Date.now() }),
  });
  setMarker('user', lon, lat);
  if (data.snap) setMarker('snap', data.snap.lon, data.snap.lat);
  if (state.follow && data.snap) map.easeTo({ center: [data.snap.lon, data.snap.lat], zoom: Math.max(map.getZoom(), 16), duration: 350 });
  if (data.rerouted && data.route) {
    setRoute(data.route, false);
    toast(`Đã tính lại tuyến · lệch ${data.reroute.trigger_offset_m} m`);
  }
  renderLocation(data);
  return data;
}

function renderLocation(data) {
  $('remaining').textContent = `${(data.progress.distance_remaining_m / 1000).toFixed(2)} km`;
  $('eta').textContent = `${Math.max(0, Math.round(data.progress.eta_remaining_s / 60))} phút`;
  $('progress').textContent = `${data.progress.percent.toFixed(1)}%`;
  $('offset').textContent = `${data.snap.route_offset_m.toFixed(1)} m`;
  const m = data.next_maneuver;
  $('nextInstruction').textContent = m?.instruction || (data.progress.arrived ? 'Bạn đã tới nơi.' : 'Tiếp tục đi thẳng');
  $('maneuverDistance').textContent = m ? `${Math.round(m.distance_m)} m` : '--';
  $('maneuverIcon').textContent = maneuverSymbol(m?.type);
  updateSpeed(data.speed.limit_kmh, data.speed.overspeed);
  const edge = data.snap.current_route_edge;
  $('roadName').textContent = edge?.road_name || edge?.road_names?.[0] || 'Chưa có tên';
  $('wayId').textContent = edge?.osm_way_id ?? '--';
  const lane = data.lane_guidance;
  $('laneInfo').textContent = lane ? laneLabel(lane) : 'Chưa có dữ liệu';
  $('eventInfo').textContent = `${data.events_ahead?.length || 0}`;
  if (data.off_route.candidate && !data.rerouted) toast(`Đang kiểm tra lệch tuyến ${data.off_route.consecutive_samples}/${data.off_route.required_samples}`);
  if (data.speed.overspeed) toast(`Quá tốc độ: ${data.speed.current_kmh} / ${data.speed.limit_kmh} km/h`);
}

function laneLabel(lane) {
  const recommended = (lane.lanes || []).filter((x) => x.recommended).map((x) => x.index);
  if (recommended.length) return `Ưu tiên làn ${recommended.join(', ')}`;
  if (lane.turn_lanes) return lane.turn_lanes;
  return lane.lane_count ? `${lane.lane_count} làn` : 'Có dữ liệu làn';
}

async function startGps() {
  if (!state.sessionId) await startSession();
  if (!navigator.geolocation) return toast('Trình duyệt không hỗ trợ Geolocation');
  if (!window.isSecureContext) return toast('GPS web cần localhost hoặc HTTPS');
  if (state.gpsWatchId !== null) return;
  state.gpsWatchId = navigator.geolocation.watchPosition(async (pos) => {
    const c = pos.coords;
    try {
      await sendLocation(c.latitude, c.longitude, c.speed == null ? null : c.speed * 3.6, c.heading, c.accuracy || 8);
    } catch (e) { toast(`GPS/API: ${e.message}`); }
  }, (err) => toast(`GPS: ${err.message}`), { enableHighAccuracy: true, maximumAge: 1000, timeout: 10000 });
  toast('Đang theo dõi GPS thật');
}

async function simulate() {
  if (!state.sessionId) await startSession();
  if (!state.routeCoords.length) return;
  if (state.simulationTimer) { clearInterval(state.simulationTimer); state.simulationTimer = null; }
  state.simulationIndex = 0;
  const stride = Math.max(1, Math.floor(state.routeCoords.length / 120));
  state.simulationTimer = setInterval(async () => {
    if (!state.sessionId || state.simulationIndex >= state.routeCoords.length) {
      clearInterval(state.simulationTimer); state.simulationTimer = null; return;
    }
    const [lon, lat] = state.routeCoords[state.simulationIndex];
    state.simulationIndex += stride;
    try { await sendLocation(lat, lon, 35, null, 5); } catch (e) { toast(`Mô phỏng: ${e.message}`); }
  }, 550);
  toast('Mô phỏng GPS trên tuyến');
}

let toastTimer;
function toast(message) {
  const el = $('toast');
  el.textContent = message;
  el.classList.remove('hidden');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add('hidden'), 3000);
}

async function checkHealth() {
  try {
    const h = await jsonFetch('/health');
    $('apiStatus').textContent = h.ok ? `API v${h.version}` : 'API lỗi';
    $('apiStatus').className = `status ${h.ok ? 'status-ok' : 'status-bad'}`;
  } catch (e) {
    $('apiStatus').textContent = 'API offline';
    $('apiStatus').className = 'status status-bad';
  }
}

$('startBtn').addEventListener('click', () => startSession().catch((e) => toast(e.message)));
$('gpsBtn').addEventListener('click', () => startGps().catch((e) => toast(e.message)));
$('simulateBtn').addEventListener('click', () => simulate().catch((e) => toast(e.message)));
$('stopBtn').addEventListener('click', () => stopSession(true).then(() => toast('Đã dừng navigation')));
$('collapsePlanner').addEventListener('click', () => {
  const body = $('plannerBody');
  body.classList.toggle('hidden');
  $('collapsePlanner').textContent = body.classList.contains('hidden') ? '+' : '−';
});
map.on('dragstart', () => { state.follow = false; });
map.on('dblclick', () => { state.follow = true; toast('Follow camera: ON'); });
window.addEventListener('beforeunload', () => stopSession(false));
checkHealth();
