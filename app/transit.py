"""Trips by bus and metro. Lines, stops and running hours come from scripts/transit.py; Transit.java does the same on the phone.

There is no timetable and no live position, only how often a line runs, so waiting is half the time between two buses.
"""
from __future__ import annotations

import math
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Any

FILE = Path(__file__).resolve().parent.parent / "android" / "app" / "src" / "main" / "assets" / "transit.txt"
WALK = 75.0 / 1.3        # metres in a straight line per minute on foot, streets being longer than that
REACH, CHANGE = 1200.0, 350.0   # how far to walk to a stop, and between two stops
LESS_REACH, LESS_CHANGE = 450.0, 120.0  # the same when the rider wants to walk less
RIDES, CHANGE_COST = 3, 4.0     # most vehicles in one trip; a change must save this many minutes
UNKNOWN_EVERY = 30.0
CELL = 0.01


def metres(a: float, b: float, c: float, d: float) -> float:
    return math.hypot((b - d) * 111320 * math.cos(math.radians(a)), (a - c) * 110946)


class Line:
    def __init__(self, f: list[str]):
        self.kind, self.ref, self.name, self.colour = f[1:5]
        self.fare, self.every, self.first, self.last = int(f[5]), float(f[6]), int(f[7]), int(f[8])
        self.stops: list[int] = []
        self.at: list[int] = []
        self.ride: list[float] = []
        self.lat: list[float] = []
        self.lon: list[float] = []

    @property
    def gap(self) -> float:
        return self.every or UNKNOWN_EVERY

    def timing(self) -> None:
        self.ride = [0.0]
        for a, b in zip(self.at, self.at[1:]):
            km = max(0, b - a) / 1000
            # City buses average about 16 km/h with their stops. A long way without a stop goes faster.
            self.ride.append(self.ride[-1] + (km / 45 * 60 + 0.5 if self.kind == "metro" else min(km, 3) / 16.5 * 60 + max(0.0, km - 3) / 30 * 60))


class Network:
    def __init__(self, text: str):
        self.lat: list[float] = []
        self.lon: list[float] = []
        self.names: list[str] = []
        self.lines: list[Line] = []
        self.grid: dict[tuple[int, int], list[int]] = defaultdict(list)
        for row in text.splitlines():
            f = row.split("\t")
            if f[0] == "S":
                self.grid[int(float(f[1]) / CELL), int(float(f[2]) / CELL)].append(len(self.lat))
                self.lat.append(float(f[1]))
                self.lon.append(float(f[2]))
                self.names.append(f[3])
            elif f[0] == "R":
                self.lines.append(Line(f))
            elif f[0] == "T":
                for x in f[1].split(" "):
                    s, m = x.split(":")
                    self.lines[-1].stops.append(int(s))
                    self.lines[-1].at.append(int(m))
                self.lines[-1].timing()
            elif f[0] == "G":
                a = b = 0
                for x in f[1].split(" "):
                    p, q = x.split(",")
                    a, b = a + int(p), b + int(q)
                    self.lines[-1].lat.append(a / 1e5)
                    self.lines[-1].lon.append(b / 1e5)

    def near(self, lat: float, lon: float, reach: float) -> list[tuple[int, float]]:
        r, y, x = int(reach / 1000) + 1, int(lat / CELL), int(lon / CELL)
        out = [(s, metres(lat, lon, self.lat[s], self.lon[s])) for i in range(y - r, y + r + 1) for j in range(x - r, x + r + 1)
               for s in self.grid.get((i, j), ())]
        return [(s, d) for s, d in out if d <= reach]

    def _wait(self, line: Line, pos: int, clock: float) -> float | None:
        """Minutes until the line comes past this stop, or None when it has stopped for the day."""
        t = (clock - line.ride[pos]) % 1440  # when that vehicle left its first stop
        if line.last > 1440 and t <= line.last - 1440:
            t += 1440
        if line.first <= t <= line.last:
            return line.gap / 2
        early = line.first - t
        return early if 0 < early <= 45 else None

    def _search(self, a: list, b: dict[int, float], clock: float, banned: set, change: float) -> list[tuple[float, list]]:
        inf = float("inf")
        n = len(self.lat)
        ready = [[inf] * n for _ in range(RIDES + 1)]
        came: list[dict[int, tuple]] = [{} for _ in range(RIDES + 1)]
        for s, d in a:
            ready[0][s] = d / WALK
        found, limit = [], inf
        for k in range(1, RIDES + 1):
            touched = {}
            for li, line in enumerate(self.lines):
                if (line.kind, line.ref) in banned:
                    continue
                cur, board = inf, -1
                for i, s in enumerate(line.stops):
                    if board >= 0:
                        t = cur + line.ride[i]
                        if t < ready[k][s] and t < limit:
                            ready[k][s] = t
                            came[k][s] = (li, board, i, s)
                            touched[s] = t
                    t0 = ready[k - 1][s]
                    if t0 < inf and t0 - line.ride[i] < cur:
                        w = self._wait(line, i, clock + t0)
                        if w is not None and t0 + w - line.ride[i] < cur:
                            cur, board = t0 + w - line.ride[i], i
            for s, t in list(touched.items()):
                if ready[k][s] != t or came[k][s][3] != s:
                    continue  # reached sooner on foot from another stop
                for q, d in self.near(self.lat[s], self.lon[s], change):
                    if q != s and t + d / WALK < ready[k][q]:
                        ready[k][q] = t + d / WALK
                        came[k][q] = came[k][s]
            best, end = inf, -1
            for s, d in b.items():
                if ready[k][s] + d / WALK < best:
                    best, end = ready[k][s] + d / WALK, s
            if best < limit:
                rides, s = [], end
                for r in range(k, 0, -1):
                    ride = came[r][s]
                    rides.append(ride[:3])
                    s = self.lines[ride[0]].stops[ride[1]]
                rides.reverse()
                found.append((best, rides))
                limit = best - CHANGE_COST
        return found

    def plan(self, lat1: float, lon1: float, lat2: float, lon2: float, clock: float, less_walking: bool = False) -> list[dict[str, Any]]:
        """Up to four trips, quickest first. clock = minutes after midnight."""
        reach = LESS_REACH if less_walking else REACH
        a, b = self.near(lat1, lon1, reach), dict(self.near(lat2, lon2, reach))
        if not a or not b:
            return self.plan(lat1, lon1, lat2, lon2, clock) if less_walking else []
        out, seen, banned = [], set(), set()
        for _ in range(4):
            found = self._search(a, b, clock, banned, LESS_CHANGE if less_walking else CHANGE)
            if not found:
                break
            for _t, rides in found:
                j = self._journey(rides, lat1, lon1, lat2, lon2, clock)
                key = tuple((self.lines[li].kind, min(leg["refs"]), i) for (li, i, _), leg in zip(rides, [x for x in j["legs"] if x["kind"] != "walk"]))
                if key not in seen:
                    seen.add(key)
                    out.append(j)
            longest = max(found[-1][1], key=lambda r: self.lines[r[0]].ride[r[2]] - self.lines[r[0]].ride[r[1]])
            banned |= {(self.lines[x].kind, self.lines[x].ref) for x in self.together(*longest)}
        if less_walking and not out:
            return self.plan(lat1, lon1, lat2, lon2, clock)
        out.sort(key=lambda j: j["minutes"])
        return [j for j in out if j["minutes"] <= out[0]["minutes"] * 1.6 + 10][:4]

    def together(self, li: int, i: int, j: int) -> list[int]:
        """This line and the others that go from the same stop to the same stop about as fast."""
        line = self.lines[li]
        a, b, ride = line.stops[i], line.stops[j], line.ride[j] - line.ride[i]
        out, refs = [li], {line.ref}
        for x, other in enumerate(self.lines):
            if other.ref in refs or other.kind != line.kind or a not in other.stops:
                continue
            p = other.stops.index(a)
            if b in other.stops[p + 1:] and other.ride[other.stops.index(b, p + 1)] - other.ride[p] <= ride * 1.15 + 1:
                out.append(x)
                refs.add(other.ref)
        return out

    def _journey(self, rides: list, lat1: float, lon1: float, lat2: float, lon2: float, clock: float) -> dict[str, Any]:
        legs, t, at, fare = [], 0.0, (lat1, lon1), 0

        def walk(lat: float, lon: float) -> float:
            d = metres(*at, lat, lon)
            if d > 15:
                legs.append({"kind": "walk", "minutes": d / WALK, "metres": d * 1.3, "from": list(at), "to": [lat, lon]})
            return d / WALK
        for li, i, j in rides:
            line = self.lines[li]
            a, b = line.stops[i], line.stops[j]
            t += walk(self.lat[a], self.lon[a])
            same = [x for x in self.together(li, i, j) if x == li or self._wait(self.lines[x], self.lines[x].stops.index(a), clock + t) == self.lines[x].gap / 2]
            wait = self._wait(line, i, clock + t) or line.gap / 2
            if wait <= line.gap / 2:
                wait = 0.5 / sum(1 / self.lines[x].gap for x in same)
            ride = line.ride[j] - line.ride[i]
            legs.append({"kind": line.kind, "refs": [self.lines[x].ref for x in same], "name": line.name, "colour": line.colour, "every": line.every,
                         "wait": wait, "minutes": ride, "stops": j - i, "board": self.names[a], "alight": self.names[b], "last": line.last,
                         "metres": line.at[j] - line.at[i], "fare": line.fare, "shape": self.shape(line, i, j)})
            t += wait + ride
            fare = fare + line.fare if line.fare and fare >= 0 else -1
            at = (self.lat[b], self.lon[b])
        t += walk(lat2, lon2)
        return {"minutes": t, "fare": max(0, fare), "changes": len(rides) - 1, "legs": legs}

    def shape(self, line: Line, i: int, j: int) -> list[list[float]]:
        """The part of the drawn line between two of its stops."""
        out, walked, lo, hi = [], 0.0, line.at[i], line.at[j]
        for k in range(len(line.lat) - 1):
            step = metres(line.lat[k], line.lon[k], line.lat[k + 1], line.lon[k + 1])
            if walked + step >= lo and walked <= hi and step > 0:
                for m in (max(lo, walked), min(hi, walked + step)):
                    f = (m - walked) / step
                    p = [line.lat[k] + f * (line.lat[k + 1] - line.lat[k]), line.lon[k] + f * (line.lon[k + 1] - line.lon[k])]
                    if not out or out[-1] != p:
                        out.append(p)
            walked += step
        return out


@lru_cache(maxsize=1)
def network() -> Network:
    return Network(FILE.read_text(encoding="utf-8"))
