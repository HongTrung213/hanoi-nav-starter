#!/usr/bin/env python3
from __future__ import annotations
import argparse, json
from collections import defaultdict
from pathlib import Path


def rows(p: Path):
    if not p.exists(): return []
    return [json.loads(x) for x in p.read_text(encoding='utf-8').splitlines() if x.strip()]


def main():
    ap=argparse.ArgumentParser(); ap.add_argument('folder',type=Path); args=ap.parse_args()
    stops=rows(args.folder/'stops.jsonl')
    routes=rows(args.folder/'routes.jsonl')
    route_stops=rows(args.folder/'route_stops.jsonl')
    errors=[]; warnings=[]

    stop_ids={str(x['source_stop_id']) for x in stops}
    route_ids={str(x['source_route_id']) for x in routes}
    for s in stops:
        lat=s.get('lat'); lon=s.get('lon')
        if not isinstance(lat,(int,float)) or not isinstance(lon,(int,float)) or not (20<=lat<=22.5 and 104<=lon<=107):
            errors.append(f"Invalid stop coordinate: {s.get('source_stop_id')} {lat},{lon}")

    groups=defaultdict(list)
    for x in route_stops:
        rid=str(x['source_route_id']); sid=str(x['source_stop_id']); direction=int(x.get('direction',0)); seq=int(x['stop_sequence'])
        if rid not in route_ids: warnings.append(f"route_stop references route not present in routes.jsonl: {rid}")
        if sid not in stop_ids: errors.append(f"route_stop references missing stop: {sid}")
        groups[(rid,direction)].append((seq,sid))

    for key, arr in groups.items():
        seqs=[x[0] for x in arr]
        if len(seqs)!=len(set(seqs)):
            errors.append(f"Duplicate stop_sequence in route/direction {key}")
        if seqs != sorted(seqs):
            warnings.append(f"Output order not sorted for route/direction {key}; loader still uses explicit sequence")

    if not stops: errors.append('No stops discovered')
    if not routes: errors.append('No routes discovered')
    if routes and directions and len(routes) > max(500, len(directions) * 4):
        errors.append(
            f'Suspicious route count: {len(routes)} routes vs {len(directions)} directions; possible route misclassification'
        )
    if routes and len(routes) > 1000:
        warnings.append(f'Unusually high static route count: {len(routes)}')
    if routes and not route_stops: warnings.append('Routes found but no ordered route-stop list was exposed; bus turn-by-turn is not ready yet')

    report={
        'ok': not errors,
        'counts': {'stops':len(stops),'routes':len(routes),'route_stops':len(route_stops),'route_directions':len(rows(args.folder/'route_directions.jsonl'))},
        'errors': errors[:100], 'warnings': warnings[:100]
    }
    (args.folder/'validation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    raise SystemExit(0 if not errors else 3)

if __name__=='__main__': main()
