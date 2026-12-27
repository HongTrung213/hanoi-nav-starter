#!/usr/bin/env python3
from __future__ import annotations
import sys, time
from pathlib import Path
import psycopg

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.region import DATABASE_URL as DSN  # noqa: E402
files=[ROOT/'sql/001_extensions.sql',ROOT/'sql/010_core_schema.sql',ROOT/'sql/020_transit_schema.sql',ROOT/'sql/030_views.sql']
last=None
for _ in range(60):
    try:
        with psycopg.connect(DSN) as con:
            with con.cursor() as cur:
                for p in files:
                    cur.execute(p.read_text(encoding='utf-8'))
            con.commit()
        print('Database schema ready.')
        raise SystemExit(0)
    except Exception as e:
        last=e; time.sleep(1)
raise SystemExit(f'Database did not become ready: {last}')
