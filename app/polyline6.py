from __future__ import annotations


def decode_polyline6(encoded: str) -> list[tuple[float, float]]:
    """Decode a Valhalla polyline6 string into (lon, lat) tuples."""
    coords: list[tuple[float, float]] = []
    index = 0
    lat = 0
    lon = 0
    length = len(encoded)

    while index < length:
        for axis in ("lat", "lon"):
            result = 0
            shift = 0
            while True:
                if index >= length:
                    raise ValueError("Invalid encoded polyline6")
                b = ord(encoded[index]) - 63
                index += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            delta = ~(result >> 1) if (result & 1) else (result >> 1)
            if axis == "lat":
                lat += delta
            else:
                lon += delta
        coords.append((lon / 1_000_000.0, lat / 1_000_000.0))

    return coords
