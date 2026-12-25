"""Drive the installed Android app on an emulator with the network off, the way a rider would.

Usage: python scripts/android_smoke.py path/to/app.apk out_dir     (needs adb and one running device)
"""
from __future__ import annotations

import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

APK, OUT = sys.argv[1], Path(sys.argv[2])
APP = "com.hanoiselfnav.app"
OUT.mkdir(parents=True, exist_ok=True)


def adb(*args: str, check: bool = True) -> str:
    r = subprocess.run(["adb", *args], capture_output=True, timeout=240)
    if check and r.returncode:
        raise SystemExit(f"adb {args}: {r.stderr.decode(errors='replace')}{r.stdout.decode(errors='replace')}")
    return r.stdout.decode("utf-8", "replace")


def shot(name: str) -> None:
    (OUT / f"{name}.png").write_bytes(subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True, timeout=60).stdout)


def keep_logs() -> None:
    """Why did it stop? The app's lines, crashes, and what the system killed."""
    (OUT / "logcat.txt").write_text(log(), encoding="utf-8")
    (OUT / "crash.txt").write_text(adb("logcat", "-d", "-b", "crash", check=False), encoding="utf-8")
    system = adb("logcat", "-d", "-b", "main,system,events", check=False).splitlines()
    (OUT / "system.txt").write_text("\n".join([x for x in system if "AccessibilityNodeInfoDumper" not in x and re.search(r"hanoiselfnav|lowmemorykiller|am_kill|am_proc_died|am_crash|am_anr|DEBUG|Force finishing", x)][-400:]), encoding="utf-8")


def log() -> str:
    return adb("logcat", "-d", "-v", "raw", "-s", "HanoiNav:*")


def wait_log(pattern: str, seconds: int, since: int = 0) -> str:
    for _ in range(seconds * 2):
        text = log()[since:]
        if m := re.search(pattern, text):
            return m[0]
        time.sleep(0.5)
    shot("failed")
    keep_logs()
    raise SystemExit(f"never logged: {pattern}\n{log()[-1500:]}")


def nodes():
    for _ in range(6):
        adb("shell", "rm", "-f", "/sdcard/ui.xml")
        adb("shell", "uiautomator", "dump", "/sdcard/ui.xml", check=False)
        raw = adb("shell", "cat", "/sdcard/ui.xml", check=False)
        if raw.startswith("<?xml"):
            return list(ET.fromstring(raw).iter("node"))
        time.sleep(1)
    raise SystemExit("no UI dump")


def find(text: str = "", rid: str = ""):
    for _ in range(25):
        found = nodes()
        for n in found:  # the exact label first: "Hủy" is also inside "Xuân Thủy"
            if (text and n.get("text", "").casefold() == text.casefold() and "EditText" not in n.get("class", "")) or (rid and n.get("resource-id", "").endswith("/" + rid)):
                return n
        for n in found:
            if text and text in n.get("text", ""):
                return n
        time.sleep(1.5)
    shot("failed")
    keep_logs()
    raise SystemExit(f"not on screen: {text or rid}")


def tap(**kw: str) -> None:
    x0, y0, x1, y1 = map(int, re.findall(r"\d+", find(**kw).get("bounds")))
    adb("shell", "input", "tap", str((x0 + x1) // 2), str((y0 + y1) // 2))
    time.sleep(1.5)


def write(text: str) -> None:
    """Types into the search box. A busy emulator sometimes drops a key, so look and try again."""
    for _ in range(4):
        adb("shell", "input", "text", text.replace(" ", "%s"))
        time.sleep(3)
        got = find(rid="searchText").get("text", "")
        if got == text:
            return
        print(f"typed {text!r}, got {got!r}")
        adb("shell", "input", "keyevent", "KEYCODE_MOVE_END")
        adb("shell", "input", "keyevent", *["DEL"] * (len(got) + 2))
        time.sleep(1)


def first_button() -> None:
    """Scrolls the row under the search box back to its start. A slow emulator may take the start of a swipe for a tap, and "Nhà" plans a trip,
    so it swipes only while that button is out of sight."""
    for _ in range(14):
        if any(n.get("text", "").endswith("Nhà") for n in nodes()):
            break
        adb("shell", "input", "swipe", "300", y, "700", y, "200")
    time.sleep(1)


def stop_driving() -> None:
    """The map moves all the time while driving and uiautomator cannot read it, so tap by position."""
    start = len(log())
    w, h = map(int, re.findall(r"(\d+)x(\d+)", adb("shell", "wm", "size"))[-1])
    adb("shell", "input", "tap", str(int(w * 0.858)), str(int(h * 0.922)))
    wait_log("screen (?!DRIVE)", 20, start)
    time.sleep(2)


def fix(lat: float, lon: float, knots: float = 0) -> None:
    adb("emu", "geo", "fix", str(lon), str(lat), "10", "9", str(knots))


adb("uninstall", APP, check=False)  # no saved home from the run before
adb("install", "-g", APK)
adb("shell", "cmd", "connectivity", "airplane-mode", "enable")
fix(21.0287, 105.8522)
adb("logcat", "-c")
adb("shell", "am", "start", "-W", "-n", f"{APP}/.MainActivity")
wait_log("map ready", 120)
tap(text="Để sau")  # the one-time question about recording in the background
time.sleep(2)
for n in range(6):  # it must open every time, not only the first
    adb("shell", "am", "force-stop", APP)
    start = len(log())
    adb("shell", "am", "start", "-W", "-n", f"{APP}/.MainActivity")
    if n < 3:  # what a rider sees before the map data is open; there is no loading page
        for k in range(3):
            shot(f"0_start_{n}_{k}")
            print("start", n, k, "map ready" if "map ready" in log()[start:] else "still opening")
    wait_log("map ready", 60, start)
    time.sleep(8)
    if not adb("shell", "pidof", APP, check=False).strip():
        shot("failed")
        keep_logs()
        raise SystemExit(f"the app closed by itself after start {n + 2}")
print("opened 7 times")
print(wait_log(r"voice ready in \d+ ms", 60))
print(wait_log(r"route search in \w+", 5))
assert "route search in Rust" in log()
for attempt in range(5):
    for _ in range(8):
        fix(21.0287, 105.8522)
        time.sleep(1)
    if "first position" in log():
        break
    # The emulator's own GPS sometimes stops sending after a busy start. Switching location off and on restarts it.
    print("no position yet, restarting the emulator's GPS")
    for on in ("false", "true"):
        adb("shell", "cmd", "location", "set-location-enabled", on, "--user", "0", check=False)
        time.sleep(3)
wait_log("first position", 5)
time.sleep(10)
shot("1_map")

tap(rid="layersButton")
time.sleep(1)
shot("1b_layers")
for name, layer in (("Giới hạn tốc độ", "limits"), ("Xe buýt, metro", "transit"), ("Bãi đỗ xe", "parking")):
    tap(text=name)
    wait_log(f"layer {layer} on", 10)
for state in ("off", "on"):
    start = len(log())
    tap(text="Vùng phát thải thấp")
    wait_log(f"layer zones {state}", 10, start)
adb("shell", "input", "keyevent", "BACK")
time.sleep(6)
shot("1c_layers_on")
tap(rid="layersButton")
for name in ("Giới hạn tốc độ", "Xe buýt, metro", "Bãi đỗ xe"):
    tap(text=name)
tap(text="Bản đồ tối")
wait_log("map changed", 30)
adb("shell", "input", "keyevent", "BACK")
time.sleep(10)
shot("1d_dark")
tap(rid="layersButton")
tap(text="Bản đồ sáng")
time.sleep(3)
adb("shell", "input", "keyevent", "BACK")
time.sleep(2)

x0, y0, x1, y1 = map(int, re.findall(r"\d+", find(text="Xăng").get("bounds")))
y = str((y0 + y1) // 2)
for _ in range(14):
    adb("shell", "input", "swipe", "600", y, "60", y, "200")
tap(text="Vùng phát thải thấp")
time.sleep(5)
shot("1e_zones")
tap(text="Đổi loại xe")
tap(text="Xe máy xăng chạy ứng dụng")
wait_log("vehicle moto_app", 10)
find(text="Vùng phát thải thấp Hà Nội")
tap(text="Đóng")
shot("1f_zones_map")
first_button()

tap(text="Xăng")
time.sleep(4)
shot("2_fuel")
adb("shell", "input", "keyevent", "BACK")
time.sleep(1)

# Floor plans: the picker appears near a mall and goes away again.
tap(rid="searchText")
write("aeon mall long bien")
time.sleep(5)
start = len(log())
tap(text="AEON Mall Long Biên")
wait_log("inside AEON Mall Long Biên", 30, start)
time.sleep(8)
shot("2d_indoor")
tap(text="2")
wait_log("floor 1", 10, start)
time.sleep(4)
shot("2e_indoor_floor2")

# Keep it as home, then ask for the way home.
tap(rid="savePlace")
tap(text="Đặt làm nhà")
wait_log("saved 1", 10, start)
for _ in range(2):
    adb("shell", "input", "keyevent", "BACK")
    time.sleep(1.5)
first_button()
start = len(log())
tap(text="Nhà")
print("home:", wait_log(r"route \d+ m in \d+ ms", 60, start), wait_log(r"bus \d+ trips in \d+ ms", 60, start))
wait_log("also 4: ", 60, start)
time.sleep(4)
shot("2f_modes")


BUSES = r"bus [1-4] trips" if 6 <= (time.gmtime().tm_hour + 7) % 24 <= 20 else r"bus \d trips"  # few lines run at night


def tap_mode(n: int) -> None:
    row = [x for x in find(rid="modes")]
    x0, y0, x1, y1 = map(int, re.findall(r"\d+", row[n].get("bounds")))
    adb("shell", "input", "tap", str((x0 + x1) // 2), str((y0 + y1) // 2))
    time.sleep(1.5)


tap_mode(2)
find(text="không đổi xe") if "bus 0" not in log()[start:] else None
time.sleep(6)
shot("2g_bus")
tap(text="Chi tiết")
time.sleep(5)
find(text="Đến nơi khoảng")
shot("2h_bus_steps")
tap(text="Chi tiết")
tap(rid="swapTrip")
wait_log(rf"{BUSES}(?s:.*){BUSES}", 40, start)
time.sleep(6)
shot("2i_bus_back")
tap(rid="tripFrom")
time.sleep(2)
shot("2j_pick_start")
write("royal city")
time.sleep(5)
start = len(log())
tap(text="Royal City")
wait_log(BUSES, 40, start)
time.sleep(5)
shot("2k_bus_change")
tap_mode(0)
wait_log("screen ROUTE", 10, start)
adb("shell", "input", "keyevent", "BACK")
adb("shell", "input", "keyevent", "BACK")
time.sleep(2)

tap(rid="searchText")
write("sa pa")
time.sleep(5)
shot("2b_search_far")
tap(text="Sa Pa")
time.sleep(4)
start = len(log())
tap(text="Chỉ đường")
print("Hanoi to Sa Pa:", wait_log(r"route \d{6} m in \d+ ms", 120, start))
time.sleep(12)
shot("2c_route_far")
for _ in range(3):  # route, place, search text
    adb("shell", "input", "keyevent", "BACK")
    time.sleep(1)
tap(rid="searchText")
write("xuan thuy")
time.sleep(4)
shot("3_search")
tap(text="Xuân Thủy")
time.sleep(3)
shot("4_place")
tap(text="Gọi xe")
find(text="Green SM")
shot("4b_ride")
tap(text="Hủy")
start = len(log())
tap(text="Chỉ đường")
print(wait_log(r"route \d+ m in \d+ ms", 60, start))
time.sleep(4)
shot("5_route")

tap(text="Chạy thử")
time.sleep(7)
shot("6_drive")
for i in range(4):
    time.sleep(8)
    shot(f"7_drive_{i}")
said = [x[4:] for x in log().splitlines() if x.startswith("say ")]
print("\n".join(said))
assert any("camera" in s for s in said), "no camera warning was spoken"
assert any("rẽ" in s or "nhánh" in s for s in said), "no turn was spoken"

made = re.findall(r"voice made ([\d.]+) s in (\d+) ms", log())
print("built-in voice:", made)
assert len(made) >= 2 and "no sound for" not in log(), "the built-in voice did not speak every word"

stop_driving()
tap(text="Bắt đầu")
time.sleep(4)
start = len(log())
for _ in range(8):  # a wrong turn: the app must find a new way by itself
    fix(21.0245, 105.8570, 15)
    time.sleep(1.2)
shot("8_reroute")
print("reroute:", wait_log(r"rerouted \d+ m", 20, start))
stop_driving()
adb("shell", "input", "keyevent", "BACK")
adb("shell", "input", "keyevent", "BACK")
adb("shell", "input", "keyevent", "BACK")
time.sleep(2)
shot("8b_home")
for _ in range(4):
    fix(21.0282, 105.8500)
    time.sleep(1)
tap(text="Lái xe")
wait_log("drive service on", 20)
start = len(log())
for i in range(12):  # west along Tràng Thi, too fast
    fix(21.0282, 105.8500 - i * 0.00012, 45)
    time.sleep(1.1)
shot("9_free")
print("too fast:", [x[4:] for x in log()[start:].splitlines() if x.startswith("say ")])
# Another app in front: the trip goes on. Not with Vulkan, which only the emulator uses: its software drawing is half a minute behind and holds up the app.
away = "vulkan" not in APK
if away:
    adb("shell", "input", "keyevent", "HOME")
    time.sleep(2)
for i in range(12, 28):
    fix(21.0282, 105.8500 - i * 0.00012, 15)
    time.sleep(1.1)
if away:
    adb("shell", "am", "start", "-W", "-n", f"{APP}/.MainActivity")
    time.sleep(3)
start = len(log())
stop_driving()
trip = wait_log(r"trip \d+ m, moving \d+ s, top \d+", 20, start)
print(trip)
assert int(trip.split()[1]) > 250, "the trip was not recorded while another app was in front"
tap(text="Lịch sử")
time.sleep(2)
shot("10_history")
start = len(log())
tap(text="km/h")
print(wait_log(r"history shows \d+ trips, \d+ points", 20, start))
time.sleep(4)
shot("11_track")
tap(text="Đóng")
SWITCH = "Tự ghi đường đi khi chạy ngầm"


def ride_west() -> None:
    for k in range(36):
        fix(21.0282, 105.8500 - k * 0.00012, 15)
        time.sleep(1.1)


def switch_off() -> str:
    """Opens the app, looks at the trip in the history and turns the recording off, which ends the trip."""
    begin = len(log())
    adb("shell", "am", "start", "-W", "-n", f"{APP}/.MainActivity")
    time.sleep(8)
    tap(text="Lịch sử")
    find(text="đang ghi")
    shot("13_auto_history")
    tap(text=SWITCH)
    trip = wait_log(r"auto trip \d+ m \w+", 20, begin)
    wait_log("track service off", 20, begin)
    assert trip.endswith("saved") and int(trip.split()[2]) > 300, trip
    return trip


if away:  # Recording by itself: turned on once, then with the app never opened.
    time.sleep(2)
    tap(text="Lịch sử")
    start = len(log())
    tap(text=SWITCH)
    print(wait_log("track service on.*", 30, start), "/", wait_log("auto awake.*", 10, start))
    shot("12_auto_on")
    adb("shell", "input", "keyevent", "HOME")
    start = len(log())
    adb("install", "-r", APK)  # closes the app, then Android starts only the service, the same way as after a restart of the phone
    has_sensor = "sensor true" in wait_log("track service on.*", 60, start)
    wait_log("auto awake: start", 10, start)
    ride_west()
    assert "map ready" not in log()[start:], "the screen was open: this proves nothing"
    print("app closed:", switch_off())
    # Without "allow all the time": GPS must still work after a rest, when only the alarm has run.
    if not has_sensor:
        adb("shell", "pm", "revoke", APP, "android.permission.ACCESS_BACKGROUND_LOCATION")
        time.sleep(3)
        start = len(log())
        adb("shell", "am", "start", "-W", "-n", f"{APP}/.MainActivity")
        wait_log("map ready", 60, start)
        time.sleep(6)
        tap(text="Lịch sử")
        tap(text=SWITCH)
        find(text="Chọn Luôn cho phép")
        shot("14_always")
        tap(text="Để sau")
        adb("shell", "input", "keyevent", "HOME")
        print("standing still:", wait_log(r"auto trip 0 m dropped", 420, start))
        print("after a rest:", wait_log("auto awake: look", 660, start))  # Android may run a 5-minute alarm 75% late
        ride_west()
        print("only while in use:", switch_off())
crash = adb("logcat", "-d", "-b", "crash")
keep_logs()
assert APP not in crash, crash[:3000]
used = int(adb("shell", "run-as", APP, "du", "-sk", ".").split()[0]) / 1024
print(f"copied to the phone's storage: {used:.0f} MB")
assert used < 90, "map data is copied out of the APK again"
print("[OK] Android app works offline")
