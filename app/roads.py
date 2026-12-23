"""Road rules shared by the web API and the offline pack: lanes, speed limits, access.

Everything is worked out per travel direction. "source" says where a value comes from, so
the apps can tell a posted limit from a legal default and a mapped lane from a guess.
"""
from __future__ import annotations

import re
from typing import Any

CAR, MOTO, BIKE, FOOT = 1, 2, 4, 8
MODE_BITS = {"car": CAR, "motorcycle": MOTO, "scooter": MOTO, "bicycle": BIKE, "walk": FOOT}
MODE_KEYS = {
    CAR: ("motorcar", "motor_vehicle", "vehicle", "access"),
    MOTO: ("motorcycle", "motor_vehicle", "vehicle", "access"),
    BIKE: ("bicycle", "vehicle", "access"),
    FOOT: ("foot", "access"),
}
CLASSES = ["motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential",
           "living_street", "service", "track", "path", "footway", "pedestrian", "steps", "cycleway",
           "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link", "road", "ferry"]
_ALL = CAR | MOTO | BIKE | FOOT
_BASE = {"motorway": CAR, "motorway_link": CAR, "trunk": _ALL, "footway": FOOT, "steps": FOOT,
         "pedestrian": FOOT, "path": FOOT | BIKE, "cycleway": BIKE | FOOT, "track": _ALL,
         "ferry": MOTO | BIKE | FOOT}  # small river boats: cars only where the map says so
_NO = {"no", "private", "agricultural", "forestry", "delivery", "emergency", "military"}
_YES = {"yes", "designated", "permissive", "destination", "customers"}
_LEFT = {"left", "slight_left", "sharp_left"}
_RIGHT = {"right", "slight_right", "sharp_right"}


def road_class(tags: dict[str, str]) -> str | None:
    c = tags.get("highway")
    return c if c in CLASSES else None


def guide_name(tags: dict[str, str]) -> str:
    """What to call the road when turning into it. A slip road is known by where its sign points."""
    if tags.get("highway", "").endswith("_link") and tags.get("destination"):
        return "hướng " + ", ".join(x.strip() for x in tags["destination"].split(";")[:2])
    name = tags.get("name") or tags.get("ref") or ""
    return "hướng " + name[3:] if name.startswith("Đi ") else name  # "Đi Quốc lộ 10" on a slip road


def oneway(tags: dict[str, str]) -> int:
    v = tags.get("oneway", "").lower()
    if v in ("yes", "1", "true"):
        return 1
    if v == "-1":
        return -1
    if v != "no" and (tags.get("junction") in ("roundabout", "circular")
                      or tags.get("highway") in ("motorway", "motorway_link")):
        return 1
    return 0


def access(tags: dict[str, str]) -> tuple[int, int]:
    """Modes allowed (forward, backward)."""
    cls = road_class(tags)
    if cls is None or tags.get("area") == "yes":
        return 0, 0
    base = _BASE.get(cls, _ALL)
    if tags.get("motorroad") == "yes":
        base = CAR
    modes = 0
    for bit, keys in MODE_KEYS.items():
        ok = bool(base & bit)
        for key in keys:
            v = tags.get(key, "").split(";")[0].strip()
            if v in _NO:
                ok = False
                break
            # A bare access=yes does not open a footway to cars.
            if v in _YES and key != "access":
                ok = ok or key in ("motorcycle", "motorcar", "bicycle", "foot", "motor_vehicle")
                break
        if ok:
            modes |= bit
    ow = oneway(tags)
    fwd = bwd = modes
    for bit, name in ((CAR, "motorcar"), (MOTO, "motorcycle"), (BIKE, "bicycle")):
        o = {"no": 0, "yes": 1, "-1": -1}.get(tags.get(f"oneway:{name}", ""), ow)
        if o == 1:
            bwd &= ~bit
        elif o == -1:
            fwd &= ~bit
    return fwd, bwd


def _int(v: str | None) -> int | None:
    m = re.match(r"\s*(\d+)", v or "")
    return int(m[1]) if m else None


def lanes(tags: dict[str, str], forward: bool) -> dict[str, Any] | None:
    """Lanes in one direction, left to right: count, arrows, and which lanes each vehicle may use."""
    ow = oneway(tags)
    if (ow == 1 and not forward) or (ow == -1 and forward):
        return None
    side = "forward" if forward else "backward"

    def per_lane(key: str) -> list[str]:
        v = tags.get(f"{key}:{side}")
        if v is None and ow:
            v = tags.get(key)
        return v.split("|") if v else []

    turns = per_lane("turn:lanes")
    count = len(turns) or _int(tags.get(f"lanes:{side}"))
    if not count:
        total = _int(tags.get("lanes"))
        if total and ow:
            count = total
        elif total and total % 2 == 0:
            count = total // 2
    if not count or count > 12:
        return None
    turns = ["" if t in ("none", "") else t for t in turns]

    def allowed(*keys: str) -> str:
        out = ["1"] * count
        for key in keys:  # general first, so a specific tag wins
            values = per_lane(key)
            if len(values) == count:
                for i, v in enumerate(values):
                    if v in _NO:
                        out[i] = "0"
                    elif v in ("yes", "designated"):
                        out[i] = "1"
        return "".join(out)

    car, moto = allowed("vehicle:lanes", "motor_vehicle:lanes", "motorcar:lanes"), \
        allowed("vehicle:lanes", "motor_vehicle:lanes", "motorcycle:lanes")
    if "1" not in car:
        car = "1" * count
    if "1" not in moto:
        moto = "1" * count
    return {"count": count, "turns": turns if any(turns) else [], "car": car, "moto": moto}


def turn_kind(angle: float) -> str:
    """angle: change of heading in degrees, right positive, -180..180."""
    if abs(angle) > 160:
        return "uturn"
    if abs(angle) < 25:
        return "through"
    return "right" if angle > 0 else "left"


def recommend(info: dict[str, Any], kind: str, moto: bool) -> tuple[list[bool], str]:
    """Which lanes to use for a turn. Second value: "mapped" (arrows on the map) or "rule".

    Kept identical to LaneAdvisor.java; seed/lane_cases.json is run against both.
    """
    n, usable = info["count"], [c == "1" for c in (info["moto"] if moto else info["car"])]
    if info["turns"]:
        want = {"left": _LEFT, "right": _RIGHT, "uturn": {"reverse"}, "through": {"through"}}[kind]
        pick = [usable[i] and bool(want & set(t.split(";"))) for i, t in enumerate(info["turns"])]
        if kind == "uturn" and not any(pick):
            pick = [usable[i] and bool(_LEFT & set(t.split(";"))) for i, t in enumerate(info["turns"])]
        if any(pick):
            return pick, "mapped"
    ok = [i for i in range(n) if usable[i]]
    if kind == "right":
        chosen = {ok[-1]}
    elif kind in ("left", "uturn"):
        chosen = {ok[0]}
    elif moto and len(ok) >= 3:
        chosen = set(ok[len(ok) // 2:])  # slower vehicles keep right
    else:
        chosen = set(ok)
    return [i in chosen for i in range(n)], "rule"


def lane_text(pick: list[bool], source: str, kind: str) -> str:
    """Advice in Vietnamese, word for word what LaneAdvisor.java says."""
    on, n = [i + 1 for i, u in enumerate(pick) if u], len(pick)
    if source == "rule" and kind == "right":
        return "nên đi sát bên phải"
    if source == "rule" and kind != "through":
        return "nên chuyển dần sang bên trái"
    verb = "đi " if source == "mapped" else "nên đi "
    if on == [n]:
        return verb + "làn ngoài cùng bên phải"
    if on == [1]:
        return verb + "làn ngoài cùng bên trái"
    if len(on) == 1:
        return f"{verb}làn thứ {on[0]} từ trái sang"
    if on[-1] - on[0] == len(on) - 1 and on[-1] == n:
        return f"{verb}{len(on)} làn bên phải"
    if on[-1] - on[0] == len(on) - 1 and on[0] == 1:
        return f"{verb}{len(on)} làn bên trái"
    return verb + "làn " + ", ".join(map(str, on[:-1])) + f" hoặc {on[-1]} từ trái sang"


def speed_limit(tags: dict[str, str], forward: bool, moto: bool) -> tuple[int, str]:
    """(km/h, "posted" | "default"). Default: Circular 38/2024/TT-BGTVT art. 6, built-up area.

    Built-up values are used everywhere without a posted limit: telling someone they may
    ride at 70 where the limit is 50 is worse than the opposite.
    """
    side = "forward" if forward else "backward"
    keys = [f"maxspeed:{side}", "maxspeed"]
    keys = ([f"maxspeed:motorcycle:{side}", "maxspeed:motorcycle"] if moto else ["maxspeed:motorcar"]) + keys
    for key in keys:
        v = _int(tags.get(key))
        if v and 5 <= v <= 120:
            return v, "posted"
    cls = tags.get("highway", "")
    if cls.startswith("motorway"):
        return 80, "default"
    info = lanes(tags, forward)
    return (60 if oneway(tags) and info and info["count"] >= 2 else 50), "default"
