# Hanoi SelfNav v0.11 — Android GPS client

This hotfix adds an Android client on top of the existing v0.10 backend. It does **not** rebuild OSM, PostGIS or Valhalla.

## Stack
- Map/navigation backend: existing FastAPI + Valhalla + PostGIS
- Android map: MapLibre Native Android 13.3.1 (OpenGL artifact)
- GPS: Android `LocationManager` while the Activity is visible
- Map tiles: public OSM raster only for development; replace with self-hosted tiles before production

## Open in Android Studio
Open:

`E:\CODE\GIS\hanoi-nav-starter\android`

Recommended build environment:
- Android Studio with Android 16 SDK (API 36)
- JDK 17+

The project uses AGP 9.0.1 and Gradle 9.1.0.

## Emulator
1. Keep `RUN_NAV_API.bat` running on the Windows PC.
2. In the Android app keep Backend URL:
   `http://10.0.2.2:8088`
3. Start the emulator, allow location, set a simulated location, press `GPS`, then `Bắt đầu`.

## Physical Android phone
1. PC and phone must be on the same Wi-Fi/LAN.
2. Keep backend running; it already listens on `0.0.0.0:8088`.
3. Run `scripts\SHOW_LAN_IP.bat` and note the PC IPv4 address.
4. If Windows Firewall blocks the phone, run `scripts\ALLOW_NAV_API_LAN.bat` as Administrator.
5. In the app change Backend URL, e.g.:
   `http://192.168.1.20:8088`
6. Press `GPS`, grant location permission, then press `Bắt đầu`.

Default destination is Hoan Kiem coordinates used by the previous smoke tests and can be edited in-app.

## Navigation flow
Phone GPS -> POST session location -> backend route progress/current edge/speed/next maneuver -> Android UI.
If backend returns `rerouted=true`, Android immediately redraws the new route.

## Current scope
v0.11 keeps GPS updates only while the Activity is visible. It deliberately does not request background-location permission yet. A later version can add a foreground navigation service for screen-off/background navigation.
