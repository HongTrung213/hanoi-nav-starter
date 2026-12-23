//! Route search of the phone app, called by NavCore.java. No dependencies.
//!
//! Same search as Router.java, which stays as the fallback and as the reference for scripts/nav_check/.../CoreCheck.java:
//! A* over directed edges, so turn bans and turn delays are exact. Change costs in both places.
//! The road file is read in place. scripts/pack_nav.py describes its layout.

use std::ffi::c_void;
use std::panic::{catch_unwind, AssertUnwindSafe};

pub const CAR: i32 = 1;
pub const MOTO: i32 = 2;
pub const BIKE: i32 = 4;
pub const FOOT: i32 = 8;
const FERRY: usize = 21;
const F_ALLEY: i32 = 8;
const F_PRIVATE: i32 = 32;
const F_WINDING: i32 = 64;

const KMH_MOTO: [f64; 22] = [30., 38., 32., 29., 26., 22., 18., 14., 13., 10., 8., 5., 5., 3., 10., 30., 30., 26., 25., 22., 15., 7.];
const KMH_CAR: [f64; 22] = [80., 42., 31., 27., 23., 19., 14., 11., 10., 8., 5., 5., 5., 3., 5., 45., 33., 26., 23., 20., 12., 7.];
const OPEN_MOTO: [f64; 7] = [30., 45., 41., 38., 33., 27., 20.];
const OPEN_CAR: [f64; 7] = [84., 51., 46., 40., 34., 25., 17.];

const M_LAT: f64 = 110946.0 / 1e6;
const M_LON: f64 = 111319.49 / 1e6;
const LOCAL_M: f64 = 15000.0;
const MINOR_M: f64 = 40000.0;

const SHUT: usize = 72;

type Bytes = &'static [u8];

fn i32_at(b: &[u8], i: usize) -> i32 {
    i32::from_le_bytes(b[i * 4..i * 4 + 4].try_into().unwrap())
}

fn f64_at(b: &[u8], byte: usize) -> f64 {
    f64::from_le_bytes(b[byte..byte + 8].try_into().unwrap())
}

/// First row of a sorted table whose first number is not below `id`.
fn row_of(table: &[u8], width: usize, id: i32) -> usize {
    let (mut lo, mut hi) = (0, table.len() / 4 / width);
    while lo < hi {
        let mid = (lo + hi) / 2;
        if i32_at(table, mid * width) < id { lo = mid + 1 } else { hi = mid }
    }
    lo
}

struct Graph {
    node_base: Bytes,
    node_delta: Bytes,
    node_far: Bytes,
    first_base: Bytes,
    first_off: Bytes,
    in_base: Bytes,
    in_off: Bytes,
    in_seg: Bytes,
    segs: Bytes,
    lens: Bytes,
    len_long: Bytes,
    bearings: Bytes,
    attrs: Bytes,
    bans: Bytes,
    seg_count: usize,
}

#[derive(Clone, Copy)]
struct Seg {
    ends: [u32; 2],
    word: i32,
}

impl Seg {
    fn head(&self, e: u32) -> u32 { self.ends[1 - (e & 1) as usize] }
    fn allows(&self, e: u32, mode: i32) -> bool { self.word >> (18 + (e & 1) * 4) & mode != 0 }
    fn attr(&self) -> usize { (self.word & 0x3ffff) as usize }
    fn town(&self, e: u32) -> usize { (self.word >> (26 + (e & 1)) & 1) as usize }
}

impl Graph {
    fn open(all: Bytes) -> Option<Graph> {
        if all.get(..8)? != b"HNAV0002" || i32_at(all, 2) != 22 { return None; }
        let part = |k: usize| {
            let (off, len) = (i32_at(all, 3 + k * 2) as usize, i32_at(all, 4 + k * 2) as usize);
            all.get(off..off + len)
        };
        Some(Graph {
            node_base: part(1)?,
            node_delta: part(2)?,
            node_far: part(3)?,
            first_base: part(4)?,
            first_off: part(5)?,
            in_base: part(6)?,
            in_off: part(7)?,
            in_seg: part(8)?,
            segs: part(9)?,
            lens: part(10)?,
            len_long: part(11)?,
            bearings: part(12)?,
            attrs: part(15)?,
            bans: part(18)?,
            seg_count: i32_at(part(0)?, 6) as usize,
        })
    }

    fn seg(&self, e: u32) -> Seg {
        let i = (e >> 1) as usize * 12;
        let b = &self.segs[i..i + 12];
        Seg { ends: [i32_at(b, 0) as u32, i32_at(b, 1) as u32], word: i32_at(b, 2) }
    }

    fn length(&self, e: u32) -> f64 {
        let i = (e >> 1) as usize;
        let v = u16::from_le_bytes([self.lens[i * 2], self.lens[i * 2 + 1]]);
        (if v < 65535 { v as i32 } else { i32_at(self.len_long, row_of(self.len_long, 2, i as i32) * 2 + 1) }) as f64 / 10.0
    }

    fn bearing(&self, e: u32, end: bool) -> f64 {
        let back = e & 1 != 0;
        let b = self.bearings[(e >> 1) as usize * 2 + (end != back) as usize] as f64 * (360.0 / 256.0);
        if back { (b + 180.0) % 360.0 } else { b }
    }

    /// Latitude and longitude in millionths of a degree.
    fn node(&self, n: u32) -> (f64, f64) {
        let i = n as usize;
        let d = |k: usize| i16::from_le_bytes([self.node_delta[i * 4 + k], self.node_delta[i * 4 + k + 1]]);
        if d(0) == i16::MIN {
            let r = row_of(self.node_far, 3, n as i32) * 3;
            return (i32_at(self.node_far, r + 1) as f64, i32_at(self.node_far, r + 2) as f64);
        }
        let b = (i >> 4) * 2;
        ((i32_at(self.node_base, b) + d(0) as i32) as f64, (i32_at(self.node_base, b + 1) + d(2) as i32) as f64)
    }

    fn first(&self, n: usize) -> u32 { i32_at(self.first_base, n >> 4) as u32 + self.first_off[n] as u32 }
    fn arrivals(&self, n: usize) -> usize { i32_at(self.in_base, n >> 4) as usize + self.in_off[n] as usize }

    /// Vehicles for which going from edge a to edge b is forbidden.
    fn banned(&self, a: u32, b: u32) -> i32 {
        let mut r = row_of(self.bans, 3, a as i32);
        while r * 12 < self.bans.len() && i32_at(self.bans, r * 3) == a as i32 {
            if i32_at(self.bans, r * 3 + 1) == b as i32 { return i32_at(self.bans, r * 3 + 2); }
            r += 1;
        }
        0
    }

    fn class(&self, s: &Seg) -> usize { (i32_at(self.attrs, s.attr() * 6 + 3) & 0xff) as usize }

    /// Seconds per metre for a row of road attributes, private roads made four times as long.
    fn pace(&self, attr: usize, back: usize, town: bool, mode: i32) -> f64 {
        let look = i32_at(self.attrs, attr * 6 + 3);
        let (cls, flags) = ((look & 0xff) as usize, look >> 8 & 0xff);
        let mut v = match mode {
            FOOT => 4.8,
            BIKE => match cls { 11 | 13 => 4.0, FERRY => 7.0, _ => 13.0 },
            MOTO => KMH_MOTO[cls],
            _ => KMH_CAR[cls],
        };
        if mode == CAR || mode == MOTO {
            if cls < OPEN_CAR.len() && !town {
                v = v.max(if mode == MOTO { OPEN_MOTO[cls] } else { OPEN_CAR[cls] });
                if flags & F_WINDING != 0 { v = v.min(29.0) }
            }
            let limit = i32_at(self.attrs, attr * 6 + 5) >> ((back * 2 + (mode == MOTO) as usize) * 8) & 0xff;
            if limit & 128 != 0 { v = v.min((limit & 127) as f64 * 0.8) }
            if flags & F_ALLEY != 0 { v *= if mode == CAR { 0.45 } else { 0.8 } }
        }
        3.6 / v * if flags & F_PRIVATE != 0 { 4.0 } else { 1.0 }
    }
}

fn turn(a: f64, b: f64) -> f64 {
    let d = (b - a) % 360.0;
    if d > 180.0 { d - 360.0 } else if d < -180.0 { d + 360.0 } else { d }
}

fn vmax(mode: i32) -> f64 {
    (match mode { FOOT => 4.8, BIKE => 13.0, MOTO => 48.0, _ => 85.0 }) / 3.6
}

/// Metres between points in millionths of a degree. `k` is the cosine of the latitude.
fn metres(a: (f64, f64), b: (f64, f64), k: f64) -> f64 {
    let (y, x) = ((a.0 - b.0) * M_LAT, (a.1 - b.1) * M_LON * k);
    (x * x + y * y).sqrt()
}

fn cos_at(lat: f64) -> f64 { (lat / 1e6).to_radians().cos() }

/// A place on a segment. `t` is metres from the segment's first point.
#[derive(Clone, Copy)]
pub struct End {
    pub seg: u32,
    pub t: f64,
    pub lat: f64,
    pub lon: f64,
}

pub struct Engine {
    g: Graph,
    /// Per edge: cost as float bits, the edge before it, and the search that wrote them. Zero pages cost nothing until used.
    seen: Vec<[u32; 3]>,
    round: u32,
    heap: Vec<(f32, u32)>,
    paces: [Vec<f32>; 4],
}

impl Engine {
    pub fn open(all: Bytes) -> Option<Engine> {
        let g = Graph::open(all)?;
        let n = g.seg_count * 2;
        Some(Engine { g, seen: vec![[0; 3]; n], round: 0, heap: Vec::with_capacity(4096), paces: Default::default() })
    }

    fn push(&mut self, e: u32, from: u32, c: f32, left: f32) {
        let s = &mut self.seen[e as usize];
        if s[2] == self.round && f32::from_bits(s[0]) <= c { return; }
        *s = [c.to_bits(), from, self.round];
        let k = c + left;
        let mut i = self.heap.len();
        self.heap.push((k, e));
        while i > 0 {
            let p = (i - 1) / 2;
            if self.heap[p].0 <= k { break; }
            self.heap[i] = self.heap[p];
            i = p;
        }
        self.heap[i] = (k, e);
    }

    fn pop(&mut self) -> Option<(f32, u32)> {
        let last = self.heap.pop()?;
        let Some(&top) = self.heap.first() else { return Some(last) };
        let (n, mut i) = (self.heap.len(), 0);
        loop {
            let mut c = 2 * i + 1;
            if c >= n { break; }
            if c + 1 < n && self.heap[c + 1].0 < self.heap[c].0 { c += 1 }
            if self.heap[c].0 >= last.0 { break; }
            self.heap[i] = self.heap[c];
            i = c;
        }
        self.heap[i] = last;
        Some(top)
    }

    /// Edges of the best trip in order, or None. `shut` holds the segments in closed zones, sorted.
    pub fn search(&mut self, mode: i32, heading: f64, through: bool, a: End, b: End, shut: &[i32]) -> Option<Vec<u32>> {
        const NONE: u32 = u32::MAX;
        let slot = mode.trailing_zeros() as usize;
        if self.paces[slot].is_empty() {
            self.paces[slot] = (0..self.g.attrs.len() / 24 * 4).map(|i| self.g.pace(i / 4, i / 2 % 2, i % 2 != 0, mode) as f32).collect();
        }
        let paces = std::mem::take(&mut self.paces[slot]);
        self.round = self.round.wrapping_add(1);
        if self.round == 0 {
            self.seen.fill([0; 3]);
            self.round = 1;
        }
        self.heap.clear();

        let (from, to) = ((a.lat * 1e6, a.lon * 1e6), (b.lat * 1e6, b.lon * 1e6));
        let v = vmax(mode);
        // The smallest cosine in the area: never more than the true distance, so the search stays exact.
        let k_low = cos_at(23.6e6).min(cos_at(from.0)).min(cos_at(to.0));
        let left = |at: (f64, f64)| (metres(at, to, k_low) / v) as f32;
        let (k_from, k_to) = (cos_at(from.0), cos_at(to.0));
        let weight = |g: &Graph, s: &Seg, e: u32| {
            let w = g.length(e) * paces[s.attr() * 4 + (e & 1) as usize * 2 + s.town(e)] as f64;
            if !shut.is_empty() && shut.binary_search(&((e >> 1) as i32)).is_ok() { w * 40.0 } else { w }
        };

        let (len_a, len_b) = (self.g.length(a.seg * 2), self.g.length(b.seg * 2));
        let (t_a, t_b) = (a.t.min(len_a), b.t.min(len_b));
        let mut result = None;
        for dir in 0..2 {
            let e = a.seg * 2 + dir;
            let s = self.g.seg(e);
            if !s.allows(e, mode) { continue; }
            let done = if dir == 0 { t_a } else { len_a - t_a };
            let mut c = weight(&self.g, &s, e) * (1.0 - done / len_a);
            if !heading.is_nan() && turn(heading, self.g.bearing(e, false)).abs() > 100.0 { c += 90.0 }
            if a.seg == b.seg && (if dir == 0 { t_b >= t_a } else { t_b <= t_a }) {
                result = Some(vec![e]);
                break;
            }
            let near = left(self.g.node(s.head(e)));
            self.push(e, NONE, c as f32, near);
        }

        let (mut goal, mut goal_prev, mut goal_cost) = (NONE, NONE, f64::MAX);
        while result.is_none() {
            let Some((k, e)) = self.pop() else { break };
            if k as f64 >= goal_cost { break; }
            let s = self.g.seg(e);
            let node = s.head(e);
            let c = f32::from_bits(self.seen[e as usize][0]);
            if k > c + left(self.g.node(node)) + 0.5 { continue; } // stale entry
            let ferry = self.g.class(&s) == FERRY;
            let arriving = self.g.bearing(e, true);
            let mut moved = false;
            let n = node as usize;
            let (own, own_end, into, into_end) = (self.g.first(n), self.g.first(n + 1), self.g.arrivals(n), self.g.arrivals(n + 1));
            for i in 0..(own_end - own) as usize + into_end - into {
                let o = if i < (own_end - own) as usize {
                    (own + i as u32) * 2
                } else {
                    i32_at(self.g.in_seg, into + i - (own_end - own) as usize) as u32 * 2 + 1
                };
                let t = self.g.seg(o);
                if o == e ^ 1 || !t.allows(o, mode) || self.g.banned(e, o) & mode != 0 { continue; }
                moved = true;
                let cls = self.g.class(&t);
                let at = self.g.node(t.head(o));
                if through && (5..15).contains(&cls) {
                    let far = if cls == 5 { MINOR_M } else { LOCAL_M };
                    if metres(at, from, k_from) > far && metres(at, to, k_to) > far { continue; }
                }
                let same_way = (s.word ^ t.word) & 0x3ffff == 0
                    && s.word >> (if e & 1 == 0 { 29 } else { 28 }) & 1 != 0
                    && t.word >> (if o & 1 == 0 { 28 } else { 29 }) & 1 != 0;
                let delay = if cls == FERRY && !ferry {
                    480.0 // waiting and boarding
                } else if mode == FOOT || same_way {
                    0.0
                } else {
                    let d = turn(arriving, self.g.bearing(o, false));
                    if d.abs() > 150.0 { 25.0 } else if d < -40.0 { 8.0 } else if d > 40.0 { 3.0 } else { 0.0 }
                };
                let (base, w) = (c as f64 + delay, weight(&self.g, &t, o));
                if o >> 1 == b.seg {
                    let total = base + w * (if o & 1 == 0 { t_b } else { len_b - t_b }) / len_b;
                    if total < goal_cost { (goal, goal_prev, goal_cost) = (o, e, total) }
                }
                self.push(o, e, (base + w) as f32, left(at));
            }
            let back = e ^ 1;
            if !moved && s.allows(back, mode) {
                let near = left(self.g.node(s.head(back)));
                self.push(back, e, (c as f64 + 40.0 + weight(&self.g, &s, back)) as f32, near);
            }
        }
        self.paces[slot] = paces;
        if goal != NONE {
            let mut path = vec![goal];
            let mut e = goal_prev;
            while e != NONE {
                path.push(e);
                e = self.seen[e as usize][1];
            }
            path.reverse();
            result = Some(path);
        }
        result
    }
}

// ---- Java side ---------------------------------------------------------------------------------------------------------
// Only two functions of the JNI table are needed, so they are called by their fixed position in it (JNI specification, chapter 4).

unsafe fn direct<'a>(env: *mut *const *const c_void, buffer: *mut c_void) -> Option<&'a mut [u8]> {
    type Address = unsafe extern "system" fn(*mut *const *const c_void, *mut c_void) -> *mut u8;
    type Capacity = unsafe extern "system" fn(*mut *const *const c_void, *mut c_void) -> i64;
    let table = *env;
    let address = std::mem::transmute::<*const c_void, Address>(*table.add(230))(env, buffer);
    let size = std::mem::transmute::<*const c_void, Capacity>(*table.add(231))(env, buffer);
    if address.is_null() || size <= 0 { None } else { Some(std::slice::from_raw_parts_mut(address, size as usize)) }
}

/// Returns a handle, or 0. The buffer has to stay reachable for as long as the handle is used.
#[no_mangle]
pub unsafe extern "system" fn Java_com_hanoiselfnav_nav_NavCore_open(env: *mut *const *const c_void, _: *mut c_void, nav: *mut c_void) -> i64 {
    catch_unwind(AssertUnwindSafe(|| {
        let all: &'static [u8] = match direct(env, nav) { Some(b) => b, None => return 0 };
        Engine::open(all).map_or(0, |e| Box::into_raw(Box::new(e)) as i64)
    }))
    .unwrap_or(0)
}

/// Reads the question from `io` and writes the edges over it. Returns their number, 0 without a trip, -1 when something is wrong.
#[no_mangle]
pub unsafe extern "system" fn Java_com_hanoiselfnav_nav_NavCore_search(env: *mut *const *const c_void, _: *mut c_void, handle: i64, io: *mut c_void) -> i32 {
    catch_unwind(AssertUnwindSafe(|| {
        let (Some(io), Some(engine)) = (direct(env, io), (handle as *mut Engine).as_mut()) else { return -1 };
        let end = |k: usize| End { seg: i32_at(io, 4 + k) as u32, t: f64_at(io, 24 + k * 24), lat: f64_at(io, 32 + k * 24), lon: f64_at(io, 40 + k * 24) };
        let shut: Vec<i32> = (0..i32_at(io, SHUT / 4) as usize).map(|i| i32_at(io, SHUT / 4 + 1 + i)).collect();
        let found = engine.search(i32_at(io, 0), f64_at(io, 8), i32_at(io, 1) != 0, end(0), end(1), &shut);
        let edges = found.unwrap_or_default();
        if edges.len() * 4 > io.len() { return -1; }
        for (i, e) in edges.iter().enumerate() { io[i * 4..i * 4 + 4].copy_from_slice(&e.to_le_bytes()) }
        edges.len() as i32
    }))
    .unwrap_or(-1)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn finds_rows_in_a_sorted_table() {
        let table: Vec<u8> = [2, 20, 5, 50, 9, 90].iter().flat_map(|v: &i32| v.to_le_bytes()).collect();
        assert_eq!([0, 1, 1, 2, 3], [2, 3, 5, 9, 10].map(|id| row_of(&table, 2, id)));
    }

    #[test]
    fn measures_turns_the_short_way_round() {
        assert_eq!(turn(350.0, 10.0), 20.0);
        assert_eq!(turn(10.0, 350.0), -20.0);
    }

    #[test]
    fn refuses_other_files() {
        assert!(Engine::open(b"HNAV0001\x16\0\0\0").is_none());
        assert!(Engine::open(b"").is_none());
    }
}
