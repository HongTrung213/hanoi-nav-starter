FROM python:3.11-slim
WORKDIR /srv
RUN pip install --no-cache-dir "fastapi>=0.116,<1" "uvicorn[standard]>=0.35,<1" \
    "psycopg[binary]>=3.2,<4" "requests>=2.32,<3" "shapely>=2.0,<3"
COPY app app
COPY web web
COPY seed/low_emission_hanoi.json seed/low_emission_south.json seed/
COPY android/app/src/north/assets/transit.txt android/app/src/north/assets/indoor.json android/app/src/north/assets/
COPY android/app/src/south/assets/transit.txt android/app/src/south/assets/indoor.json android/app/src/south/assets/
RUN useradd --system nav
USER nav
# One worker: navigation sessions live in this process's memory.
CMD ["uvicorn", "app.nav_api:app", "--host", "0.0.0.0", "--port", "8088", "--proxy-headers", "--forwarded-allow-ips", "*"]
