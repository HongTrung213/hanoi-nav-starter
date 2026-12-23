import * as maplibregl from 'https://unpkg.com/maplibre-gl@6.7.0/dist/maplibre-gl.mjs';

const $ = (id) => document.getElementById(id);
const BOUNDS = [[101.5, 19.2], [108.9, 23.9]];
const KIND = { place: 'Khu vực', poi: 'Địa điểm', address: 'Địa chỉ', street: 'Đường', bus_stop: 'Trạm xe buýt' };

let inside = null, plans = null, floor = 0;  // floor plans, see lookInside
const state = {
  trips: [], trip: null, less: false,
  from: null, to: null, mode: 'motorcycle', sessionId: null, coords: [], follow: true,
  watchId: null, simTimer: null, sending: false, markers: {}, lastPos: null, active: 'to', found: [],
};

const dark = () => localStorage.dark === '1';
function styleUrl() { return `/style.json?platform=web&theme=${dark() ? 'dark' : 'light'}`; }

const map = new maplibregl.Map({
  container: 'map', style: styleUrl(), maxBounds: BOUNDS, maxPitch: 75, minZoom: 5,
  hash: true, attributionControl: { compact: false },
});
map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'bottom-right');

// Runs again after a switch between the light and the dark map, which removes everything drawn on top.
map.on('style.load', () => {
  map.setSky({ ...(dark() ? { 'sky-color': '#0f1520', 'horizon-color': '#263041', 'fog-color': '#1b212b' } : { 'sky-color': '#8fc3ea', 'horizon-color': '#e6f0f7', 'fog-color': '#eef1f2' }),
    'sky-horizon-blend': 0.6, 'horizon-fog-blend': 0.6, 'fog-ground-blend': 0.75 });
  map.addSource('route', { type: 'geojson', data: line([]) });
  const layout = { 'line-cap': 'round', 'line-join': 'round' };
  // Under the buildings, so towers hide the road behind them as they do in reality.
  map.addLayer({ id: 'route-casing', type: 'line', source: 'route', layout, paint: { 'line-color': '#0b4fc0', 'line-width': 11 } }, 'building-flat');
  map.addLayer({ id: 'route-line', type: 'line', source: 'route', layout, paint: { 'line-color': '#3b8bff', 'line-width': 7 } }, 'building-flat');
  drawRoute();
  const badge = (icon, ring) => {
    const c = document.createElement('canvas'), g = c.getContext('2d'); c.width = c.height = 56;
    for (const [color, r] of [[ring, 28], ['#fff', 23]]) { g.fillStyle = color; g.beginPath(); g.arc(28, 28, r, 0, 7); g.fill(); }
    g.font = '26px sans-serif'; g.textAlign = 'center'; g.fillStyle = '#000'; g.fillText(icon, 28, 37);
    return g.getImageData(0, 0, 56, 56);
  };
  map.addImage('cam', badge('📷', '#d92d20'), { pixelRatio: 2 }); map.addImage('cam-maybe', badge('📷', '#9aa3af'), { pixelRatio: 2 });
  map.addImage('cam-speed', badge('📸', '#d92d20'), { pixelRatio: 2 });
  map.addSource('cameras', { type: 'geojson', data: '/api/cameras.geojson' });
  map.addLayer({ id: 'cameras', type: 'symbol', source: 'cameras', minzoom: 12.5, layout: {
    'icon-image': ['case', ['get', 'speed'], 'cam-speed', ['get', 'sure'], 'cam', 'cam-maybe'], 'icon-allow-overlap': true,
    'icon-size': ['interpolate', ['linear'], ['zoom'], 12, 0.6, 16, 1.1] } });
  map.addSource('found', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
  map.addLayer({ id: 'found', type: 'circle', source: 'found', paint: { 'circle-radius': 8, 'circle-color': '#1ba94c', 'circle-stroke-color': '#fff', 'circle-stroke-width': 3 } });
  const what = (v) => ['==', ['get', 'what'], v], font = ['Noto Sans Regular'];
  map.addSource('trip', { type: 'geojson', data: tripData() });
  map.addLayer({ id: 'trip-walk', type: 'line', source: 'trip', filter: what('walk'), layout, paint: { 'line-color': dark() ? '#b8c2d0' : '#5b6675', 'line-width': 5, 'line-dasharray': [0.1, 1.7] } });
  map.addLayer({ id: 'trip-edge', type: 'line', source: 'trip', filter: what('ride'), layout, paint: { 'line-color': '#fff', 'line-width': 10 } });
  map.addLayer({ id: 'trip-ride', type: 'line', source: 'trip', filter: what('ride'), layout, paint: { 'line-color': ['get', 'colour'], 'line-width': 6.5 } });
  map.addLayer({ id: 'trip-stops', type: 'circle', source: 'trip', filter: what('stop'), paint: { 'circle-radius': 6, 'circle-color': '#fff', 'circle-stroke-width': 3, 'circle-stroke-color': ['get', 'colour'] } });
  map.addLayer({ id: 'trip-names', type: 'symbol', source: 'trip', filter: what('stop'), layout: { 'text-field': ['get', 'text'], 'text-font': font, 'text-size': 14, 'text-offset': [0, 0.9], 'text-anchor': 'top', 'text-max-width': 12 },
    paint: { 'text-color': dark() ? '#fff' : '#1a2230', 'text-halo-color': dark() ? '#1b212b' : '#fff', 'text-halo-width': 2 } });
  const room = dark() ? ['#252c37', '#54432f', '#2f4a39', '#2f3540', '#39424f'] : ['#f7f4ec', '#fbe2c4', '#d6eed9', '#e4e4e7', '#dce6f6'];
  map.addSource('indoor', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
  map.addLayer({ id: 'indoor-rooms', type: 'fill', source: 'indoor', paint: { 'fill-color': ['match', ['get', 'kind'], 'hall', room[0], 'food', room[1], 'large', room[2], 'service', room[3], room[4]] } }, 'trip-walk');
  map.addLayer({ id: 'indoor-walls', type: 'line', source: 'indoor', paint: { 'line-color': dark() ? '#5b6675' : '#b3bac6', 'line-width': 1 } }, 'trip-walk');
  map.addLayer({ id: 'indoor-names', type: 'symbol', source: 'indoor', layout: { 'icon-image': ['coalesce', ['get', 'icon'], ''], 'icon-size': 0.8, 'text-field': ['coalesce', ['get', 'name'], ''], 'text-font': font, 'text-size': 12,
    'text-offset': [0, 1.1], 'text-anchor': 'top', 'text-optional': true, 'text-max-width': 7 }, paint: { 'text-color': dark() ? '#e8ecf2' : '#2b3442', 'text-halo-color': dark() ? '#1b212b' : '#fff', 'text-halo-width': 1.2 } }, 'trip-walk');
  showFound(state.found);
  inside = null;
  showLayers();
  lookInside();
});
map.on('moveend', () => lookInside());
map.on('click', (e) => {
  if (state.sessionId) return;
  const layers = ['cameras', 'found'].filter((l) => map.getLayer(l)), hit = map.queryRenderedFeatures(e.point, { layers })[0];
  if (hit?.layer.id === 'cameras') toast(`${hit.properties.speed ? 'Camera bắn tốc độ' : hit.properties.sure ? 'Camera phạt nguội' : 'Có thể có camera'}${hit.properties.note ? `: ${hit.properties.note}` : ''}`);
  else if (hit) setPlace('to', state.found[hit.properties.i]); else pickPoint(e.lngLat);
});
map.on('dragstart', () => { if (state.sessionId) { state.follow = false; $('followBtn').hidden = false; } });

const line = (coordinates) => ({ type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates } });
// ---- Voice: the browser's own Vietnamese voice, when the device has one ----
const voice = { said: new Set(), muted: localStorage.muted === '1', lastOver: 0, posted: null };
const viVoice = () => window.speechSynthesis?.getVoices().find((v) => v.lang.toLowerCase().startsWith('vi'));
function say(text, key) {
  if (key) { if (voice.said.has(key)) return; voice.said.add(key); }
  if (voice.muted || !('speechSynthesis' in window) || !viVoice()) return;
  const u = new SpeechSynthesisUtterance(text); u.lang = 'vi-VN'; u.voice = viVoice(); u.rate = 1.1; speechSynthesis.speak(u);
}
const metres = (m) => (m < 1000 ? `${Math.max(10, Math.round(m / 10) * 10)} m` : `${(m / 1000).toFixed(1).replace('.', ',')} km`);
const spoken = (m) => metres(m).replace(' km', ' ki lô mét').replace(' m', ' mét');
const lower = (t) => t[0].toLowerCase() + t.slice(1);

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
  $('results').hidden = true; showFound([]);
  if (which === 'to') showDetails(place);
  if (state.from && state.to) return planRoute();
  state.coords = []; drawRoute(); $('routeBox').hidden = true; $('busBox').hidden = true; showTrip(null);
  if (place) { map.flyTo({ center: [place.lon, place.lat], zoom: 16.5 }); state.active = which === 'to' ? 'from' : 'to'; }
}

const pickPoint = guard(async ({ lat, lng }) => {
  const which = state.to && !state.from ? 'from' : 'to';
  const { result } = await api(`/api/reverse?lat=${lat}&lon=${lng}`);
  await setPlace(which, { name: result?.name || `${lat.toFixed(5)}, ${lng.toFixed(5)}`, lat, lon: lng });
});

// ---- Categories and place details -----------------------------------------
const CATS = [['⛽ Xăng', 'fuel'], ['🍜 Ăn uống', 'restaurant,fast_food,bbq,food_court'], ['☕ Cà phê', 'cafe'], ['🅿️ Gửi xe', 'parking,motorcycle_parking'],
  ['🔧 Sửa xe', 'motorcycle_repair,car_repair,motorcycle'], ['🏧 ATM', 'atm,bank'], ['💊 Nhà thuốc', 'pharmacy'], ['🏥 Bệnh viện', 'hospital,clinic'],
  ['🛒 Siêu thị', 'supermarket,convenience,mall,department_store'], ['⚡ Trạm sạc', 'charging_station'], ['🏨 Khách sạn', 'hotel,hostel,guest_house'], ['🏛️ Tham quan', 'attraction,museum,monument']];
$('cats').append(...CATS.map(([label, types]) => {
  const b = Object.assign(document.createElement('button'), { type: 'button', textContent: label });
  b.onclick = guard(async () => {
    const c = map.getCenter();
    const { results } = await api(`/api/category?types=${types}&lat=${c.lat}&lon=${c.lng}`);
    showResults('to', results);
    if (results.length) map.fitBounds(results.slice(0, 8).reduce((x, r) => x.extend([r.lon, r.lat]), new maplibregl.LngLatBounds(c, c)),
      { padding: innerWidth > 760 ? { top: 60, right: 70, bottom: 60, left: 430 } : { top: 420, right: 40, bottom: 40, left: 40 }, maxZoom: 16.5 });
  });
  return b;
}));
function showFound(list) {
  state.found = list;
  map.getSource('found')?.setData({ type: 'FeatureCollection', features: list.map((r, i) => ({ type: 'Feature', properties: { i }, geometry: { type: 'Point', coordinates: [r.lon, r.lat] } })) });
}
function showDetails(p) {
  const i = p?.info || {}, rows = [[p?.detail, '📍'], [i.hours?.replace('24/7', 'Mở cả ngày'), '🕒'], [i.phone, '📞'], [i.web, '🌐'], [i.levels && `${i.levels} tầng`, '🏢']].filter(([v]) => v);
  const rides = p && matchMedia('(pointer: coarse)').matches ? rideLinks(p) : [];
  $('place').hidden = !p || !(rows.length || rides.length);
  $('place').replaceChildren(...rows.map(([v, icon]) => {
    const href = icon === '📞' ? `tel:${v.split(';')[0].replace(/[^+\d]/g, '')}` : icon === '🌐' && /^https?:\/\//.test(v) ? v : null;
    const el = document.createElement(href ? 'a' : 'span'); el.textContent = `${icon} ${v}`;
    if (href) { el.href = href; el.target = '_blank'; el.rel = 'noopener'; }
    return el;
  }), ...rides);
}
// Ride apps on a phone. The rider books inside the app: none of them has a public booking API.
// Grab's link is not documented by Grab, so the address is copied as well.
function rideLinks(p) {
  const address = [p.name, p.detail].filter(Boolean).join(', ');
  const row = Object.assign(document.createElement('div'), { className: 'rides' });
  const grab = `grab://open?screenType=BOOKING&dropOffLatitude=${p.lat}&dropOffLongitude=${p.lon}&dropOffKeywords=${encodeURIComponent(address)}`;
  for (const [name, href] of [['🚕 Green SM', 'https://vn.greensm.com/3eCA/8li1xfm7'], ['🚕 Grab', grab]]) {
    const a = Object.assign(document.createElement('a'), { textContent: name, href });
    a.onclick = () => { navigator.clipboard?.writeText(address).then(() => toast('Đã sao chép điểm đến. Nếu ứng dụng để trống, hãy dán vào.'), () => {}); };
    row.append(a);
  }
  return [row];
}

let searchSeq = 0, searchTimer;
async function runSearch(which) {
  const q = $(`${which}Input`).value.trim(), seq = ++searchSeq;
  if (q.length < 2) { $('results').hidden = true; return []; }
  const c = map.getCenter();
  const { results } = await api(`/api/search?q=${encodeURIComponent(q)}&lat=${c.lat}&lon=${c.lng}`);
  if (seq !== searchSeq) return [];
  showResults(which, results);
  return results;
}
function showResults(which, results) {
  showFound(which === 'to' ? results : []);
  $('results').replaceChildren(...(results.length ? results.map((r) => {
    const li = document.createElement('li'), b = document.createElement('button'), name = document.createElement('b'), info = document.createElement('span');
    name.textContent = r.name;
    info.textContent = [KIND[r.kind], r.detail, r.distance_m < 1000 ? `${r.distance_m} m` : `${(r.distance_m / 1000).toFixed(1)} km`].filter(Boolean).join(' · ');
    b.type = 'button'; b.append(name, info); b.onclick = guard(() => setPlace(which, r)); li.append(b); return li;
  }) : [Object.assign(document.createElement('p'), { textContent: 'Không tìm thấy. Thử tên khác hoặc chạm vào bản đồ.' })]));
  $('results').hidden = false;
}
for (const which of ['from', 'to']) {
  $(`${which}Input`).addEventListener('focus', () => {
    // A list opened for the other field must not fill this one.
    if (state.active !== which || !$(`${which}Input`).value) $('results').hidden = true;
    state.active = which;
  });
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
    document.querySelector('.modes .on').classList.remove('on'); b.classList.add('on'); state.mode = b.dataset.mode; showVehicles();
    if (state.from && state.to) await planRoute();
  });
}

// Which petrol or electric vehicle, for the low-emission zones.
let vehicles = {};
function showVehicles() {
  const list = vehicles[state.mode] || [];
  $('vehicleBox').hidden = !list.length;
  $('vehicle').replaceChildren(...list.map(([id, name]) => new Option(name, id, false, localStorage[`vehicle_${state.mode}`] === id)));
}
$('vehicle').onchange = guard(async () => {
  localStorage[`vehicle_${state.mode}`] = $('vehicle').value;
  if (state.from && state.to) await planRoute();
});
api('/api/low-emission').then((d) => { vehicles = d.vehicles; showVehicles(); }).catch(() => { $('vehicleBox').hidden = true; });

// ---- Route and navigation --------------------------------------------------
const routeBody = () => ({ origin: { lat: state.from.lat, lon: state.from.lon }, destination: { lat: state.to.lat, lon: state.to.lon }, mode: state.mode, language: 'vi-VN', vehicle: $('vehicle').value || null });

function showRoute(route) { state.coords = decodePolyline6(route.shape.encoded); drawRoute(); }

let planSeq = 0;
async function planRoute() {
  const seq = ++planSeq, bus = state.mode === 'bus';
  $('busBox').hidden = !bus; $('routeBox').hidden = bus;
  if (bus) return planBus(seq);
  showTrip(null);
  const route = await api('/api/navigation/route', 'POST', routeBody());
  if (seq !== planSeq) return;
  showRoute(route);
  $('routeTime').textContent = `${Math.max(1, Math.round(route.summary.duration_s / 60))} phút`;
  const count = (k) => route.events.filter((e) => e.kind === k).length;
  $('routeDist').textContent = `${(route.summary.distance_m / 1000).toFixed(1)} km, chưa tính tắc đường · 📷 ${count('CAMERA')} camera · 🚦 ${count('SIGNAL')} đèn`;
  const z = route.low_emission;
  $('zoneInfo').hidden = !z.entered.length;
  $('zoneInfo').textContent = z.entered.length ? `🚫 Điểm đi hoặc đến nằm trong ${z.entered.join('; ')}` : '';
  $('routeBox').hidden = false;
  fitTo(state.coords);
}
function fitTo(coords) {
  const box = coords.reduce((b, c) => b.extend(c), new maplibregl.LngLatBounds(coords[0], coords[0]));
  const wide = innerWidth > 760;
  map.fitBounds(box, { padding: wide ? { top: 60, right: 70, bottom: 60, left: 430 } : { top: 300, right: 50, bottom: 60, left: 50 }, pitch: 30, bearing: 0, maxZoom: 16.5 });
}

// ---- Bus and metro -----------------------------------------------------------
const clockText = (m) => `${Math.floor(m / 60) % 24}:${String(Math.round(m) % 60).padStart(2, '0')}`;
const colourOf = (g) => (/^#[0-9a-f]{6}$/i.test(g.colour) ? g.colour : g.kind === 'metro' ? '#c2410c' : '#1b8f4a');
const inkOn = (c) => ([1, 3, 5].reduce((s, i, k) => s + parseInt(c.slice(i, i + 2), 16) * [0.3, 0.59, 0.11][k], 0) > 150 ? '#1b2430' : '#fff');
const el = (tag, textContent, className = '') => Object.assign(document.createElement(tag), { textContent, className });
function tripData() {
  const features = [];
  for (const g of state.trip?.legs || []) {
    const coordinates = g.shape.map(([a, b]) => [b, a]), walk = g.kind === 'walk', colour = colourOf(g);
    if (coordinates.length > 1) features.push({ type: 'Feature', properties: { what: walk ? 'walk' : 'ride', colour }, geometry: { type: 'LineString', coordinates } });
    if (!walk) for (const [at, text] of [[0, `${g.kind === 'metro' ? 'Metro' : 'Xe'} ${g.refs.join(', ')}\n${g.board}`], [-1, g.alight]]) features.push({ type: 'Feature', properties: { what: 'stop', colour, text }, geometry: { type: 'Point', coordinates: coordinates.at(at) } });
  }
  return { type: 'FeatureCollection', features };
}
function showTrip(t) {
  state.trip = t;
  map.getSource('trip')?.setData(tripData());
  if (!t) return;
  [...$('trips').children].forEach((b, i) => { b.ariaPressed = String(state.trips[i] === t); });
  let at = state.clock;
  $('steps').replaceChildren(...t.legs.map((g) => {
    const text = g.kind === 'walk' ? `Đi bộ ${metres(g.metres)}, ${Math.max(1, Math.round(g.minutes))} phút`
      : `${g.kind === 'metro' ? 'Metro' : 'Xe'} ${g.refs.join(' hoặc ')} lúc khoảng ${clockText(at + g.wait)}\nLên: ${g.board}\nXuống: ${g.alight} (${g.stops} trạm, ${Math.round(g.minutes)} phút)${g.every ? `\n${g.refs[0]} chạy khoảng ${Math.round(g.every)} phút một chuyến, chuyến cuối rời bến ${clockText(g.last)}` : ''}`;
    at += g.minutes + (g.wait || 0);
    return el('li', text);
  }));
  fitTo(t.legs.flatMap((g) => g.shape.map(([a, b]) => [b, a])));
}
async function planBus(seq) {
  state.coords = []; drawRoute();
  $('trips').replaceChildren(el('p', 'Đang tìm chuyến…'));
  const q = new URLSearchParams({ from_lat: state.from.lat, from_lon: state.from.lon, to_lat: state.to.lat, to_lon: state.to.lon, less_walking: state.less });
  if ($('busTime').value) { const [h, m] = $('busTime').value.split(':'); q.set('clock', h * 60 + +m); }
  const { clock, trips } = await api(`/api/transit?${q}`);
  if (seq !== planSeq) return;
  state.trips = trips; state.clock = clock;
  $('trips').replaceChildren(...(trips.length ? trips.map((t) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.append(el('b', `${Math.round(t.minutes)} phút, đến ${clockText(clock + t.minutes)}`), `${t.fare ? `${t.fare.toLocaleString('vi-VN')} đ` : 'chưa rõ giá vé'}, ${t.changes ? `đổi xe ${t.changes} lần` : 'không phải đổi xe'}`, document.createElement('br'),
      ...t.legs.filter((g) => g.kind !== 'walk' || g.minutes >= 1.5 || t.legs.length <= 3).map((g) => {
        const i = el('i', g.kind === 'walk' ? `🚶 ${Math.max(1, Math.round(g.minutes))}` : g.refs.slice(0, 3).join(' '), g.kind);
        if (g.kind !== 'walk') { i.style.background = colourOf(g); i.style.color = inkOn(colourOf(g)); }
        return i;
      }));
    b.onclick = () => showTrip(t);
    return b;
  }) : [el('p', 'Không có tuyến phù hợp. Có thể đã hết giờ chạy, hoặc không có trạm nào gần. Thử đổi giờ đi.')]));
  showTrip(trips[0] || null);
}
$('busTime').onchange = guard(() => state.from && state.to && planRoute());
$('lessWalk').onclick = guard(() => { state.less = !state.less; $('lessWalk').ariaPressed = String(state.less); return state.from && state.to && planRoute(); });

// ---- Floor plans: near a building that has one, a floor picker appears ----------
const showFloor = (level) => {
  floor = level;
  for (const id of ['indoor-rooms', 'indoor-walls', 'indoor-names']) map.setFilter(id, ['==', ['get', 'level'], level]);
  for (const b of $('floors').children) b.ariaChecked = String(+b.dataset.level === level);
};
async function lookInside() {
  if (!map.getSource('indoor')) return;
  const { lat, lng } = map.getCenter(), close = map.getZoom() >= 15.7 && !state.sessionId;
  if (close && !plans) plans = await fetch('/api/indoor.json').then((r) => r.json()).catch(() => []);
  const b = (close && plans.find(({ bounds: [s, w, n, e] }) => lat > s && lat < n && lng > w && lng < e)) || null;
  if (b === inside || !map.getSource('indoor')) return;
  inside = b;
  $('floors').hidden = !b;
  map.getSource('indoor').setData({ type: 'FeatureCollection', features: b?.features || [] });
  if (b) {
    // Signs in Vietnam call the ground floor 1 and the floors below it B1, B2.
    $('floors').replaceChildren(...b.levels.toReversed().map((l) => {
      const x = el('button', l < 0 ? `B${-l}` : `${l + 1}`); x.role = 'radio'; x.dataset.level = l; x.title = `Tầng ${x.textContent}`; x.onclick = () => showFloor(l); return x;
    }));
    showFloor(b.levels.includes(0) ? 0 : b.levels.at(-1));
  }
  showLayers();
}

async function begin() {
  const data = await api('/api/navigation/session/start', 'POST', routeBody());
  state.sessionId = data.session_id; state.follow = true; state.lastPos = null;
  showRoute(data.route); voice.said.clear(); voice.posted = null;
  if ('speechSynthesis' in window && !viVoice() && !voice.muted) toast('Thiết bị chưa có giọng đọc tiếng Việt, cảnh báo chỉ hiện trên màn hình');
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
  if ('speechSynthesis' in window) speechSynthesis.cancel();
  for (const el of ['navCard', 'stats', 'followBtn', 'warnings']) $(el).hidden = true;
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

const ARROWS = { left: '↰', slight_left: '↖', sharp_left: '↙', right: '↱', slight_right: '↗', sharp_right: '↘', through: '↑', reverse: '↶', uturn: '↶' };
function showLanes(g) {
  $('laneBox').hidden = !g;
  if (!g) return;
  $('lanes').className = g.source;
  $('lanes').replaceChildren(...g.lanes.map((l) => {
    const el = document.createElement('i');
    el.className = l.recommended ? 'use' : '';
    el.textContent = l.turns.map((t) => ARROWS[t] || '').join('') || (g.source === 'rule' && l.recommended ? ARROWS[g.kind] : '↑');
    return el;
  }));
  $('laneInfo').textContent = g.text[0].toUpperCase() + g.text.slice(1) + (g.source === 'rule' ? ' (ước đoán, hãy nhìn vạch kẻ)' : '');
}
function showWarnings(events) {
  const near = events.filter((e) => e.distance_m < 600).slice(0, 3);
  $('warnings').hidden = !near.length;
  $('warnings').replaceChildren(...near.map((e) => Object.assign(document.createElement('li'), { textContent: `${e.icon} ${e.title} · ${metres(e.distance_m)}` })));
}
function speakState(d, m, lane, speedKmh) {
  if (d.progress.arrived) return say('Bạn đã tới nơi', 'arrived');
  if (m?.instruction) {
    const id = `${d.reroute_count}/${m.maneuver_index}`, near = Math.max(35, (speedKmh || 20) / 3.6 * 5);
    if (m.distance_m <= near) say(m.instruction, `now ${id}`);
    else if (m.distance_m <= 250 && m.distance_m > near * 1.5) say(`Sau ${spoken(m.distance_m)}, ${lower(m.instruction).replace(/\.$/, '')}${lane?.maneuver_index === m.maneuver_index ? `, ${lane.text}` : ''}`, `far ${id}`);
  }
  const cams = d.events_ahead.filter((e) => e.kind === 'CAMERA');
  for (const e of d.events_ahead) {
    if (e.kind === 'SIGNAL' || e.distance_m < 10 || e.distance_m > (e.kind === 'ZONE' ? 300 : e.kind === 'CAMERA' ? 200 : e.kind === 'BUMP' ? 60 : 120) || voice.said.has(e.id)) continue;
    // Several cameras close together are announced once.
    const run = e.kind === 'CAMERA' ? cams.filter((c, i) => c.distance_m >= e.distance_m && (i === 0 || c.distance_m - cams[i - 1].distance_m < 700)) : [e];
    if (run.length > 2) {
      for (const c of run) voice.said.add(c.id);
      say(`Đoạn ${spoken(run.at(-1).distance_m - e.distance_m)} sắp tới có ${run.length} điểm camera`);
    } else say(`Phía trước ${spoken(e.distance_m)}, ${lower(e.title)}`, e.id);
  }
  const posted = d.speed.source === 'posted' ? d.speed.limit_kmh : null;
  if (posted && posted !== voice.posted) { if (voice.posted) say(`Tốc độ tối đa ${posted}`); voice.posted = posted; }
  if (posted && d.speed.overspeed && Date.now() - voice.lastOver > 20000) { voice.lastOver = Date.now(); say(`Quá tốc độ, tối đa ${posted}`); }
  return undefined;
}

async function sendLocation(lat, lon, speedKmh, heading, accuracy) {
  if (!state.sessionId || state.sending) return;
  state.sending = true;
  try {
    const d = await api(`/api/navigation/session/${state.sessionId}/location`, 'POST',
      { lat, lon, speed_kmh: speedKmh, bearing: heading, accuracy_m: Math.min(200, accuracy), timestamp_ms: Date.now() });
    if (!state.sessionId) return;
    if (d.rerouted) { showRoute(d.route); voice.said.clear(); toast('Đã tính lại đường đi'); }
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
    const lane = d.lane_guidance?.distance_m < 500 && !d.progress.arrived ? d.lane_guidance : null;
    showLanes(lane);
    showWarnings(d.events_ahead);
    speakState(d, m, lane, speedKmh);
    $('eta').textContent = Math.round(d.progress.eta_remaining_s / 60);
    $('remaining').textContent = (d.progress.distance_remaining_m / 1000).toFixed(1);
    $('roadName').textContent = d.snap.current_route_edge?.road_name || 'Đường chưa có tên';
    $('limitInfo').textContent = d.speed.source === 'legal_default' ? 'Theo luật, chưa có biển' : d.speed.source ? 'Theo biển báo' : '';
    $('speedBadge').classList.toggle('default', d.speed.source === 'legal_default');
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
const showMute = () => { $('muteBtn').textContent = voice.muted ? '🔇' : '🔊'; };
$('muteBtn').onclick = () => { voice.muted = !voice.muted; localStorage.muted = voice.muted ? '1' : '0'; if (voice.muted && 'speechSynthesis' in window) speechSynthesis.cancel(); showMute(); };
showMute();
$('clearBtn').onclick = () => { setPlace('from', null); setPlace('to', null); };
$('followBtn').onclick = () => { state.follow = true; $('followBtn').hidden = true; };
$('view3d').onclick = () => {
  const on = $('view3d').ariaPressed !== 'true';
  $('view3d').ariaPressed = String(on);
  map.easeTo({ pitch: on ? 60 : 0 });
};

// ---- "Lớp bản đồ": light or dark map, and what is drawn on it. The list comes with the map style. ----
const layerOn = (g) => (localStorage[`layer_${g.id}`] ?? (g.on ? '1' : '0')) === '1';
function showLayers() {
  const groups = map.getStyle().metadata.groups.filter((g) => g.id !== 'signs');  // the web draws no signs on the map
  const show = (id, on) => { if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none'); };
  const apply = (g) => {
    // Around a floor plan the buildings are flat and the places of other floors are hidden.
    for (const id of g.id === 'cameras' ? ['cameras'] : g.layers) show(id, layerOn(g) && !(inside && /^(building-3d|poi-\d)$/.test(id)));
    if (g.id === 'buildings') show('building-flat', !layerOn(g) || !!inside);
  };
  groups.forEach(apply);
  $('layerGrid').replaceChildren(...groups.map((g) => {
    const b = document.createElement('button');
    b.append(Object.assign(document.createElement('i'), { textContent: g.icon }), g.name);
    b.ariaPressed = String(layerOn(g));
    b.onclick = () => { localStorage[`layer_${g.id}`] = layerOn(g) ? '0' : '1'; b.ariaPressed = String(layerOn(g)); apply(g); };
    return b;
  }));
  for (const b of document.querySelectorAll('#layerThemes button')) b.ariaPressed = String((b.dataset.theme === 'dark') === dark());
}
$('layersBtn').onclick = () => { $('layerPanel').hidden = !$('layerPanel').hidden; };
$('layerClose').onclick = () => { $('layerPanel').hidden = true; };
for (const b of document.querySelectorAll('#layerThemes button')) {
  b.onclick = () => { localStorage.dark = b.dataset.theme === 'dark' ? '1' : '0'; map.setStyle(styleUrl(), { diff: false }); };
}
