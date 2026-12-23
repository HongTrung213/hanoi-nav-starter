"""Place types on the map: icon, colour and how early each shows up when zooming in (1 = first)."""
from __future__ import annotations

GROUPS: dict[str, dict] = {
    "sight": {"icon": "attraction", "color": "#b4532a", "rank": 1, "types": ["attraction", "museum", "monument", "theatre", "gallery", "castle", "zoo", "theme_park", "viewpoint", "ruins"]},
    "health": {"icon": "hospital", "color": "#d93a3a", "rank": 1, "types": ["hospital"]},
    "station": {"icon": "rail-metro", "color": "#3b5fc4", "rank": 1, "types": ["station", "halt", "bus_station", "aerodrome", "terminal", "ferry_terminal"]},
    "mall": {"icon": "shop", "color": "#3f8f2f", "rank": 1, "types": ["mall", "department_store", "marketplace", "supermarket"]},
    "university": {"icon": "college", "color": "#8a6d3b", "rank": 1, "types": ["university", "college"]},
    "park": {"icon": "park", "color": "#3c9447", "rank": 1, "types": ["park", "garden", "nature_reserve", "golf_course"]},
    "stadium": {"icon": "stadium", "color": "#2f8f83", "rank": 1, "types": ["stadium"]},
    "government": {"icon": "town-hall", "color": "#5b6b80", "rank": 2, "types": ["government", "townhall", "courthouse", "diplomatic", "community_centre", "political_party"]},
    "police": {"icon": "police", "color": "#38577f", "rank": 2, "types": ["police", "fire_station"]},
    "worship": {"icon": "religious-buddhist", "color": "#a8772c", "rank": 2, "types": ["place_of_worship", "memorial", "tomb"]},
    "school": {"icon": "school", "color": "#8a6d3b", "rank": 2, "types": ["school", "kindergarten", "library", "language_school", "educational_institution", "research_institute"]},
    "hotel": {"icon": "lodging", "color": "#4f8f2f", "rank": 2, "types": ["hotel", "hostel", "guest_house", "motel", "apartment"]},
    "fuel": {"icon": "fuel", "color": "#e06a1b", "rank": 2, "types": ["fuel"]},
    "charging": {"icon": "charging-station", "color": "#17966b", "rank": 2, "types": ["charging_station"]},
    "bank": {"icon": "bank", "color": "#4d6f8f", "rank": 3, "types": ["bank", "atm", "bureau_de_change"]},
    "clinic": {"icon": "doctor", "color": "#d95757", "rank": 3, "types": ["clinic", "doctors", "dentist"]},
    "pharmacy": {"icon": "pharmacy", "color": "#2fa06b", "rank": 3, "types": ["pharmacy"]},
    "food": {"icon": "restaurant", "color": "#d9731a", "rank": 3, "types": ["restaurant", "fast_food", "food_court", "bbq"]},
    "cafe": {"icon": "cafe", "color": "#a3673f", "rank": 3, "types": ["cafe", "ice_cream", "bakery", "tea", "coffee"]},
    "bar": {"icon": "bar", "color": "#b0487d", "rank": 3, "types": ["bar", "pub", "nightclub", "karaoke_box"]},
    "cinema": {"icon": "cinema", "color": "#b0487d", "rank": 2, "types": ["cinema", "arts_centre", "events_venue"]},
    "grocery": {"icon": "grocery", "color": "#4f9a35", "rank": 3, "types": ["convenience", "greengrocer", "butcher", "general", "variety_store"]},
    "garage": {"icon": "car-repair", "color": "#66748a", "rank": 3, "types": ["motorcycle_repair", "car_repair", "motorcycle", "car", "car_wash", "tyres", "car_parts"]},
    "sport": {"icon": "fitness-centre", "color": "#2f8f83", "rank": 3, "types": ["sports_centre", "fitness_centre", "pitch", "swimming_pool", "playground"]},
    "post": {"icon": "post", "color": "#c98b16", "rank": 3, "types": ["post_office"]},
    "company": {"icon": "commercial", "color": "#7a8798", "rank": 4, "types": ["company", "estate_agent", "insurance", "it", "lawyer", "ngo", "travel_agency", "coworking"]},
    "clothes": {"icon": "clothing-store", "color": "#8f63c4", "rank": 4, "types": ["clothes", "shoes", "jewelry", "cosmetics", "beauty", "hairdresser", "boutique", "fashion_accessories"]},
    "parking": {"icon": "parking", "color": "#2467d6", "rank": 3, "types": ["parking", "motorcycle_parking"]},
    "bus": {"icon": "bus", "color": "#1d7fd6", "rank": 3, "types": []},
    "other": {"icon": "marker", "color": "#8a93a0", "rank": 4, "types": []},
}
# These have their own label style and no icon.
PLAIN = ("building", "lake", "residential")


def _lighter(color: str) -> str:
    """The same colour for text on the dark map."""
    return "#" + "".join(f"{int(int(color[i:i + 2], 16) * 0.5 + 127):02x}" for i in (1, 3, 5))


for _g in GROUPS.values():
    _g["dark"] = _lighter(_g["color"])
