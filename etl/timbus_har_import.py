#!/usr/bin/env python3
"""Best-effort static Timbus HAR extractor.

It does not assume a specific current endpoint. It scans HAR response bodies for JSON-like
objects containing stop/route fields, normalizes common coordinate/name/id shapes, and writes
JSONL files for review/import.
"""
from __future__ import annotations
import argparse, base64, json, re
from pathlib import Path
from urllib.parse import unquote

LAT_KEYS = {"lat","latitude","y"}
LON_KEYS = {"lng","lon","longitude","x"}
ID_KEYS = {"objectid","stopid","stop_id","id","stationid","station_id"}
NAME_KEYS = {"name","stopname","stationname","title"}
STREET_KEYS = {"street","address","road"}
ROUTE_ID_KEYS = {"fleetid","routeid","route_id","fid"}
ROUTE_CODE_KEYS = {"code","routecode","route_code","fleetno","fleet_no"}


def ci_get(d, keys):
    if not isinstance(d, dict): return None
    lut={str(k).lower():v for k,v in d.items()}
    for k in keys:
        if k in lut and lut[k] not in (None,""):
            return lut[k]
    return None


def deep_coord(d):
    if not isinstance(d, dict): return (None,None)
    lat=ci_get(d,LAT_KEYS); lon=ci_get(d,LON_KEYS)
    if lat is not None and lon is not None: return lat,lon
    for k,v in d.items():
        if str(k).lower() in {"geo","location","coordinate","coordinates","position"} and isinstance(v,dict):
            lat=ci_get(v,LAT_KEYS); lon=ci_get(v,LON_KEYS)
            if lat is not None and lon is not None: return lat,lon
    return None,None


def to_float(v):
    try:
        x=float(str(v).strip())
        return x
    except Exception: return None


def walk(obj):
    if isinstance(obj,dict):
        yield obj
        for v in obj.values(): yield from walk(v)
    elif isinstance(obj,list):
        for v in obj: yield from walk(v)


def parse_jsonish(text):
    text=text.strip()
    candidates=[text, unquote(text)]
    for c in candidates:
        try: return json.loads(c)
        except Exception: pass
    # Extract obvious JSON object/array wrapper from mixed response.
    m=re.search(r'(\{.*\}|\[.*\])', text, re.S)
    if m:
        try: return json.loads(m.group(1))
        except Exception: pass
    return None


def decode_content(content):
    text=content.get("text","") or ""
    if content.get("encoding")=="base64":
        try: text=base64.b64decode(text).decode("utf-8","replace")
        except Exception: return ""
    return text


def normalize_stop(d, url):
    lat,lon=map(to_float, deep_coord(d))
    if lat is None or lon is None or not (20 <= lat <= 22.5 and 104 <= lon <= 107):
        return None
    sid=ci_get(d,ID_KEYS)
    name=ci_get(d,NAME_KEYS)
    street=ci_get(d,STREET_KEYS)
    # FleetOver is a known historic Timbus field; keep generic route memberships too.
    routes=ci_get(d,{"fleetover","routes","routeids","route_ids","fleets"})
    if sid is None and name is None: return None
    return {"source_stop_id":str(sid) if sid is not None else f"coord:{lat:.6f},{lon:.6f}",
            "name":name,"street":street,"lat":lat,"lon":lon,"routes":routes,
            "source_url":url,"raw":d}


def normalize_route(d, url):
    rid=ci_get(d,ROUTE_ID_KEYS)
    code=ci_get(d,ROUTE_CODE_KEYS)
    name=ci_get(d,{"name","routename","route_name","fleetname","fleet_name"})
    # Historic Timbus detail responses include Enterprise/Frequency/Cost/FirstStation/LastStation.
    evidence=sum(ci_get(d,{k}) is not None for k in ["enterprise","frequency","cost","firststation","laststation"])
    if rid is None and code is None: return None
    if name is None and evidence == 0: return None
    return {"source_route_id":str(rid if rid is not None else code),"route_code":code,"name":name,
            "operator":ci_get(d,{"enterprise","operator"}),"frequency":ci_get(d,{"frequency"}),
            "fare":ci_get(d,{"cost","fare"}),"first_station":ci_get(d,{"firststation","origin"}),
            "last_station":ci_get(d,{"laststation","destination"}),"source_url":url,"raw":d}


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("har",type=Path)
    ap.add_argument("--out",type=Path,default=Path("out/timbus"))
    args=ap.parse_args(); args.out.mkdir(parents=True,exist_ok=True)
    har=json.loads(args.har.read_text(encoding="utf-8"))
    stops={}; routes={}; endpoints=[]
    for e in har.get("log",{}).get("entries",[]):
        url=e.get("request",{}).get("url","")
        mime=e.get("response",{}).get("content",{}).get("mimeType","")
        text=decode_content(e.get("response",{}).get("content",{}))
        if not text: continue
        endpoints.append({"url":url,"mime":mime,"size":len(text)})
        obj=parse_jsonish(text)
        if obj is None: continue
        for d in walk(obj):
            s=normalize_stop(d,url)
            if s: stops[s["source_stop_id"]]=s
            r=normalize_route(d,url)
            if r: routes[r["source_route_id"]]=r
    for name,data in [("stops",stops.values()),("routes",routes.values()),("endpoints",endpoints)]:
        p=args.out/f"{name}.jsonl"
        with p.open("w",encoding="utf-8") as f:
            for x in data: f.write(json.dumps(x,ensure_ascii=False,default=str)+"\n")
    print(f"Extracted {len(stops)} candidate stops, {len(routes)} candidate routes")
    print(f"Review: {args.out/'endpoints.jsonl'}")

if __name__=="__main__": main()
