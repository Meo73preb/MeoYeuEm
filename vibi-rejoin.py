import os
import sys
import time
import json
import zlib
import struct
import random
import sqlite3
import subprocess
import requests

TERMUX_DOWNLOAD_DIR = "/sdcard/Download"
COOKIE_FILE_PATH = os.path.join(TERMUX_DOWNLOAD_DIR, "cookie.txt")
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

WORK_DIR = os.path.join(SCRIPT_DIR, "vibi_data")
os.makedirs(WORK_DIR, exist_ok=True)

SERVER_LINKS_FILE = os.path.join(WORK_DIR, "server-links.json")
CONFIG_FILE = os.path.join(WORK_DIR, "config.json")

TMP_PNG = "/data/local/tmp/vibi_cap.png"
TMP_RAW = "/data/local/tmp/vibi_cap.raw"

EXECUTORS = {
    'Fluxus': '/storage/emulated/0/FluxusZ/',
    'Neutron': '/storage/emulated/0/Neutron/',
    'JJsploit': '/storage/emulated/0/JJsploit/',
    'Delta': '/storage/emulated/0/Delta/',
    'Codex': '/storage/emulated/0/Codex/',
    'Arceus X': '/storage/emulated/0/Arceus X/',
    'Cryptic': '/storage/emulated/0/Cryptic/',
    'KRNL': '/storage/emulated/0/PunkX/',
    'Trigon': '/storage/emulated/0/Trigon/',
    'FrostWare': '/storage/emulated/0/FrostWare/',
    'Evon': '/storage/emulated/0/Evon/'
}

WORKSPACE_PATHS = [os.path.join(path, "workspace") for path in EXECUTORS.values()] + \
                  [os.path.join(path, "Workspace") for path in EXECUTORS.values()]


class ConfigManager:
    DEFAULT_CONFIG = {
        "package_prefix": "com.roblox",
        "captcha_hold_seconds": 20,
        "captcha_x": 540,
        "captcha_y": 580,
        "jitter_radius": 5,
        "micro_vibrate": True
    }

    @staticmethod
    def load_config():
        cfg = dict(ConfigManager.DEFAULT_CONFIG)
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        cfg.update(data)
            except Exception as e:
                print(f"[!] Config load error: {e}")
        return cfg

    @staticmethod
    def save_config(config):
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(config, f, indent=4)
        except Exception as e:
            print(f"[!] Config save error: {e}")


class SystemUtils:
    @staticmethod
    def run_root_cmd(cmd, timeout=30):
        try:
            res = subprocess.run(
                ["su", "-c", cmd],
                capture_output=True,
                text=True,
                timeout=timeout
            )
            return (res.stdout or "").strip()
        except subprocess.TimeoutExpired:
            print(f"[!] Root timeout: {cmd[:50]}")
            return ""
        except Exception as e:
            print(f"[!] Root error: {e}")
            return ""

    @staticmethod
    def fix_permissions(package_name):
        uid = SystemUtils.run_root_cmd(f"stat -c '%u:%g' /data/data/{package_name}")
        if uid and ":" in uid:
            SystemUtils.run_root_cmd(f"chown -R {uid} /data/data/{package_name}/files")
            SystemUtils.run_root_cmd(f"chown -R {uid} /data/data/{package_name}/app_webview")


class ScreenAnalyzer:
    """Chụp màn hình qua su và phân tích RGB bằng Python chuẩn (không cần thư viện ngoài)"""

    @staticmethod
    def _read_root_bytes(path):
        out = subprocess.run(
            ["su", "-c", f"cat '{path}' 2>/dev/null; rm -f '{path}'"],
            capture_output=True,
            timeout=10
        )
        return out.stdout if out.returncode == 0 else b""

    @staticmethod
    def _parse_png_rgb(data):
        """Giải mã PNG 8-bit RGB/RGBA cơ bản bằng zlib"""
        if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n":
            return None
        pos = 8
        width = height = bit_depth = color_type = 0
        idat = bytearray()
        while pos + 8 <= len(data):
            length = struct.unpack(">I", data[pos:pos + 4])[0]
            ctype = data[pos + 4:pos + 8]
            chunk = data[pos + 8:pos + 8 + length]
            pos += 12 + length
            if ctype == b"IHDR" and len(chunk) >= 13:
                width, height, bit_depth, color_type = struct.unpack(">IIBB", chunk[:10])[:4]
            elif ctype == b"IDAT":
                idat.extend(chunk)
            elif ctype == b"IEND":
                break

        if width <= 0 or height <= 0 or bit_depth != 8 or color_type not in (2, 6):
            return None

        bpp = 3 if color_type == 2 else 4
        try:
            raw = zlib.decompress(bytes(idat))
        except Exception:
            return None

        stride = width * bpp
        if len(raw) < height * (1 + stride):
            return None

        # Lọc cơ bản filter type 0 (None) và 1 (Sub)
        rows = []
        idx = 0
        for _ in range(height):
            ftype = raw[idx]
            idx += 1
            line = bytearray(raw[idx:idx + stride])
            idx += stride
            if ftype == 1:
                for i in range(bpp, len(line)):
                    line[i] = (line[i] + line[i - bpp]) & 0xFF
            rows.append(bytes(line))

        def get_rgb(x, y):
            x = max(0, min(width - 1, int(x)))
            y = max(0, min(height - 1, int(y)))
            off = y * stride + x * bpp
            r = rows[y][off]
            g = rows[y][off + 1]
            b = rows[y][off + 2]
            return (r, g, b)

        return (width, height, get_rgb)

    @staticmethod
    def _parse_raw_screencap(data):
        """Đọc output thô của lệnh 'screencap' (16 bytes header + RGBA)"""
        if len(data) < 16 + 4:
            return None
        width, height, _fmt = struct.unpack("<III", data[:12])
        pixels = data[16:]
        row_bytes = width * 4
        if width <= 0 or height <= 0 or len(pixels) < height * row_bytes:
            return None

        def get_rgb(x, y):
            x = max(0, min(width - 1, int(x)))
            y = max(0, min(height - 1, int(y)))
            off = y * row_bytes + x * 4
            return (pixels[off], pixels[off + 1], pixels[off + 2])

        return (width, height, get_rgb)

    @staticmethod
    def capture_screen():
        """Chụp màn hình và trả về (width, height, get_rgb_func) hoặc None"""
        SystemUtils.run_root_cmd(f"screencap -p '{TMP_PNG}' && chmod 666 '{TMP_PNG}'", timeout=10)
        png_bytes = ScreenAnalyzer._read_root_bytes(TMP_PNG)
        parsed = ScreenAnalyzer._parse_png_rgb(png_bytes)
        if parsed:
            return parsed

        SystemUtils.run_root_cmd(f"screencap '{TMP_RAW}' && chmod 666 '{TMP_RAW}'", timeout=10)
        raw_bytes = ScreenAnalyzer._read_root_bytes(TMP_RAW)
        parsed_raw = ScreenAnalyzer._parse_raw_screencap(raw_bytes)
        if parsed_raw:
            return parsed_raw

        return None

    @staticmethod
    def is_green_pixel(rgb):
        r, g, b = rgb
        return (g > r + 25) and (g > b + 15) and (g > 75)

    @staticmethod
    def detect_green_center():
        """Chụp ảnh, phân tích tìm cụm màu xanh lớn nhất và trả về (cx, cy, jitter) hoặc None"""
        cap = ScreenAnalyzer.capture_screen()
        if not cap:
            return None

        w, h, get_rgb = cap
        green_pts = []
        step = 6

        for y in range(int(h * 0.12), int(h * 0.88), step):
            for x in range(int(w * 0.08), int(w * 0.94), step):
                if ScreenAnalyzer.is_green_pixel(get_rgb(x, y)):
                    green_pts.append((x, y))

        if len(green_pts) < 5:
            return None

        # Lọc các điểm gần trung vị nhất để tránh nhiễu rải rác
        xs = sorted(p[0] for p in green_pts)
        ys = sorted(p[1] for p in green_pts)
        med_x = xs[len(xs) // 2]
        med_y = ys[len(ys) // 2]

        cluster = [
            (x, y) for (x, y) in green_pts
            if abs(x - med_x) <= int(w * 0.25) and abs(y - med_y) <= int(h * 0.20)
        ]
        if not cluster:
            cluster = green_pts

        cx = sum(p[0] for p in cluster) // len(cluster)
        cy = sum(p[1] for p in cluster) // len(cluster)

        span_x = max(8, (max(p[0] for p in cluster) - min(p[0] for p in cluster)) // 4)
        span_y = max(8, (max(p[1] for p in cluster) - min(p[1] for p in cluster)) // 4)
        safe_jitter = max(2, min(6, span_x, span_y))
        return (cx, cy, safe_jitter)

    @staticmethod
    def check_green_disappeared(cx, cy):
        """Chụp lại để kiểm tra màu xanh tại (cx, cy) đã hết chưa. True = đã hết, False = còn, None = không chụp được"""
        cap = ScreenAnalyzer.capture_screen()
        if not cap:
            return None
        _w, _h, get_rgb = cap
        # Kiểm tra 3 điểm nhỏ quanh tâm để tránh lệch pixel
        offsets = [(0, 0), (-4, 0), (4, 0)]
        still_green = any(ScreenAnalyzer.is_green_pixel(get_rgb(cx + dx, cy + dy)) for dx, dy in offsets)
        return not still_green


class CaptchaSolver:
    @staticmethod
    def micro_vibrate(enabled=True):
        if not enabled:
            return
        SystemUtils.run_root_cmd("cmd vibrator vibrate 20 2>/dev/null || true", timeout=4)

    @staticmethod
    def solve_press_and_hold(hold_seconds=None, x=None, y=None):
        cfg = ConfigManager.load_config()
        if hold_seconds is None:
            hold_seconds = int(cfg.get("captcha_hold_seconds", 20))
        if hold_seconds <= 0:
            hold_seconds = 20

        base_jitter = int(cfg.get("jitter_radius", 5))
        vibrate_enabled = bool(cfg.get("micro_vibrate", True))

        detected = ScreenAnalyzer.detect_green_center()
        if detected:
            base_x, base_y, est_jitter = detected
            jitter = min(base_jitter, est_jitter)
            print(f"[+] Captured & detected green target at ({base_x}, {base_y}) | jitter=±{jitter}px")
        else:
            base_x = int(x if x is not None else cfg.get("captcha_x", 540))
            base_y = int(y if y is not None else cfg.get("captcha_y", 580))
            jitter = max(2, min(base_jitter, 5))
            print(f"[*] No green cluster found; using target ({base_x}, {base_y}) | jitter=±{jitter}px")

        print(f"[*] Holding up to {hold_seconds}s (default 20s) with micro-vibration & safe random offset...")

        start_time = time.time()
        chunk_sec = 2.0
        cur_x, cur_y = base_x, base_y

        while (time.time() - start_time) < hold_seconds:
            remaining = hold_seconds - (time.time() - start_time)
            step_dur = min(chunk_sec, remaining)
            if step_dur <= 0.1:
                break

            next_x = base_x + random.randint(-jitter, jitter)
            next_y = base_y + random.randint(-jitter, jitter)
            dur_ms = int(step_dur * 1000)

            CaptchaSolver.micro_vibrate(vibrate_enabled)
            SystemUtils.run_root_cmd(
                f"input swipe {cur_x} {cur_y} {next_x} {next_y} {dur_ms}",
                timeout=int(step_dur) + 5
            )
            cur_x, cur_y = next_x, next_y

            if (time.time() - start_time) >= 2.0:
                disappeared = ScreenAnalyzer.check_green_disappeared(base_x, base_y)
                if disappeared is True:
                    print("[+] Green color cleared -> stopping hold early.")
                    break

        elapsed = round(time.time() - start_time, 1)
        print(f"[+] Captcha hold completed in {elapsed}s.")


class RobloxManager:
    @staticmethod
    def get_installed_packages(prefix=None):
        if not prefix:
            config = ConfigManager.load_config()
            prefix = config.get("package_prefix", "com.roblox")

        packages = []
        out = SystemUtils.run_root_cmd(f"pm list packages '{prefix}'")
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("package:"):
                pkg = line.replace("package:", "", 1).strip()
                if pkg:
                    packages.append(pkg)
        return packages if packages else ["com.roblox.client"]

    @staticmethod
    def kill_package(package_name):
        SystemUtils.run_root_cmd(f"am force-stop '{package_name}'")

    @staticmethod
    def launch_game(package_name, place_or_link):
        RobloxManager.kill_package(package_name)
        time.sleep(1)

        if place_or_link.startswith("roblox://"):
            intent_url = place_or_link
        elif place_or_link.isdigit():
            intent_url = f"roblox://placeID={place_or_link}"
        else:
            intent_url = place_or_link

        print(f"[*] Launching {package_name} -> {intent_url}")
        cmd = f"am start -a android.intent.action.VIEW -n '{package_name}/com.roblox.client.ActivityProtocolLaunch' -d '{intent_url}'"
        res = SystemUtils.run_root_cmd(cmd)
        if "Error" in res or not res:
            cmd_alt = f"am start -a android.intent.action.VIEW -d '{intent_url}' -p '{package_name}'"
            SystemUtils.run_root_cmd(cmd_alt)


class SessionInjector:
    @staticmethod
    def parse_cookie_line(raw_line):
        parts = raw_line.strip().split(":")
        if len(parts) >= 4:
            candidate = parts[2] + parts[3]
            if len(candidate) > 50:
                return candidate
        return raw_line.strip()

    @staticmethod
    def validate_cookie(cookie):
        url = "https://users.roblox.com/v1/users/authenticated"
        headers = {
            "User-Agent": "Mozilla/5.0 (Android; Mobile)",
            "Cookie": f".ROBLOSECURITY={cookie}"
        }
        try:
            res = requests.get(url, headers=headers, timeout=10)
            if res.status_code == 200:
                data = res.json()
                return str(data.get("id")), data.get("name")
        except Exception as e:
            print(f"[!] Cookie validation error: {e}")
        return None, None

    @staticmethod
    def inject_single_package(package_name, cookie):
        user_id, username = SessionInjector.validate_cookie(cookie)
        if not user_id:
            print(f"[!] Cookie for {package_name} is invalid or expired.")
            return False

        print(f"[+] Authenticated: {username} (ID: {user_id}) for {package_name}")
        RobloxManager.kill_package(package_name)

        target_appstorage_dir = f"/data/data/{package_name}/files/appData/LocalStorage"
        target_cookies_dir = f"/data/data/{package_name}/app_webview/Default"
        target_appstorage = f"{target_appstorage_dir}/appStorage.json"
        target_cookies_db = f"{target_cookies_dir}/Cookies"

        app_data = {"UserId": str(user_id), "Username": str(username), "IsUnder13": "false"}
        temp_json = os.path.join(WORK_DIR, "temp_appStorage.json")
        with open(temp_json, "w", encoding="utf-8") as f:
            json.dump(app_data, f)

        temp_db = os.path.join(WORK_DIR, "temp_Cookies.db")
        template_db = os.path.join(SCRIPT_DIR, "Cookies.db")
        has_valid_db = False

        if os.path.exists(template_db):
            try:
                subprocess.run(["cp", template_db, temp_db], check=True)
                conn = sqlite3.connect(temp_db)
                cursor = conn.cursor()
                cursor.execute(
                    "UPDATE cookies SET value=? WHERE host_key='.roblox.com' AND name='.ROBLOSECURITY'",
                    (cookie,)
                )
                conn.commit()
                conn.close()
                has_valid_db = True
            except Exception as e:
                print(f"[!] SQLite warning: {e}")

        SystemUtils.run_root_cmd(f"mkdir -p '{target_appstorage_dir}' '{target_cookies_dir}'")
        SystemUtils.run_root_cmd(f"cp '{temp_json}' '{target_appstorage}' && chmod 666 '{target_appstorage}'")

        if has_valid_db and os.path.exists(temp_db):
            SystemUtils.run_root_cmd(f"cp '{temp_db}' '{target_cookies_db}' && chmod 666 '{target_cookies_db}'")

        SystemUtils.fix_permissions(package_name)

        for tmp in (temp_json, temp_db):
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except Exception:
                    pass

        print(f"[*] Booting {package_name} via Launcher...")
        SystemUtils.run_root_cmd(f"monkey -p '{package_name}' -c android.intent.category.LAUNCHER 1")
        time.sleep(12)
        RobloxManager.kill_package(package_name)
        print(f"[+] Session registered for {package_name}.")
        return True

    @staticmethod
    def handle_login():
        if not os.path.exists(COOKIE_FILE_PATH):
            print(f"[!] Cookie file missing: {COOKIE_FILE_PATH}")
            return

        with open(COOKIE_FILE_PATH, "r", encoding="utf-8") as f:
            lines = [line.strip() for line in f if line.strip()]

        if not lines:
            print(f"[!] {COOKIE_FILE_PATH} is empty.")
            return

        packages = RobloxManager.get_installed_packages()
        print(f"\n[*] Detected {len(packages)} package(s):")
        for idx, pkg in enumerate(packages, 1):
            print(f"  [{idx}] {pkg}")

        if len(packages) > 1:
            print("  [0] Inject unique cookie to EACH package")
            print("  [1-N] Select specific package")
            choice = input("Enter choice: ").strip()
            if choice == "0":
                for i, pkg in enumerate(packages):
                    if i < len(lines):
                        cookie = SessionInjector.parse_cookie_line(lines[i])
                        SessionInjector.inject_single_package(pkg, cookie)
                    else:
                        print(f"[!] Not enough cookies for {pkg}.")
            elif choice.isdigit() and 1 <= int(choice) <= len(packages):
                target_pkg = packages[int(choice) - 1]
                cookie = SessionInjector.parse_cookie_line(lines[0])
                SessionInjector.inject_single_package(target_pkg, cookie)
            else:
                print("[!] Invalid selection.")
        else:
            cookie = SessionInjector.parse_cookie_line(lines[0])
            SessionInjector.inject_single_package(packages[0], cookie)


class ExecutorHeartbeat:
    @staticmethod
    def setup_lua_script():
        lua_code = (
            'task.spawn(function() '
            'local a=tostring(game.Players.LocalPlayer.UserId)..".main" '
            'while true do pcall(function() if not isfile(a) then writefile(a, "active") end end) '
            'task.wait(1) end end)'
        )
        found = False
        for path in WORKSPACE_PATHS:
            norm_path = os.path.normpath(path)
            if os.path.exists(norm_path):
                autoexec_dir = os.path.join(os.path.dirname(norm_path), "Autoexec")
                try:
                    os.makedirs(autoexec_dir, exist_ok=True)
                    with open(os.path.join(autoexec_dir, "vibi_check.lua"), "w", encoding="utf-8") as f:
                        f.write(lua_code)
                    found = True
                except Exception as e:
                    print(f"[!] Autoexec write error: {e}")
        if found:
            print("[+] Executor heartbeat hook placed.")
        else:
            print("[*] No active executor workspaces found.")

    @staticmethod
    def has_active_executors():
        return any(os.path.exists(os.path.normpath(path)) for path in WORKSPACE_PATHS)


def run_menu_once(config):
    current_prefix = config.get("package_prefix", "com.roblox")
    hold_sec = config.get("captcha_hold_seconds", 20)
    cx = config.get("captcha_x", 540)
    cy = config.get("captcha_y", 580)
    jitter = config.get("jitter_radius", 5)
    vib = config.get("micro_vibrate", True)

    print("\n==============================================")
    print("   VIBI REJOIN TOOL (V2.3 TERMUX SU FIX)      ")
    print(f"   Prefix: {current_prefix} | Hold: {hold_sec}s | Center: ({cx},{cy}) | ±{jitter}px")
    print("==============================================")
    print("1. Start Auto Rejoin Loop")
    print("2. Login with Cookie (Package Selection)")
    print("3. Configure Package Prefix & Scan Packages")
    print("4. Auto-Capture & Solve Captcha (Hold Green / Default 20s)")
    print("5. Configure Captcha Hold Time, Coordinates & Jitter")
    print("0. Exit")

    choice = input("\nSelect Option: ").strip()

    if choice == "1":
        place_id = input("Enter Place ID / Server Link: ").strip()
        if not place_id:
            return True

        packages = RobloxManager.get_installed_packages()
        print(f"[*] Target package(s): {', '.join(packages)}")

        if ExecutorHeartbeat.has_active_executors():
            ExecutorHeartbeat.setup_lua_script()

        try:
            while True:
                for pkg in packages:
                    RobloxManager.launch_game(pkg, place_id)
                    time.sleep(15)
                print("[*] Instances running... Monitoring interval active.")
                time.sleep(60)
        except KeyboardInterrupt:
            print("\n[*] Auto Rejoin stopped.")
            return True

    elif choice == "2":
        SessionInjector.handle_login()
        return True

    elif choice == "3":
        new_prefix = input("Enter package prefix (e.g. vip.tab or com.roblox): ").strip()
        if new_prefix:
            config["package_prefix"] = new_prefix
            ConfigManager.save_config(config)
            scanned = RobloxManager.get_installed_packages(new_prefix)
            print(f"[+] Saved '{new_prefix}'. Found {len(scanned)} package(s):")
            for pkg in scanned:
                print(f"  - {pkg}")
        return True

    elif choice == "4":
        CaptchaSolver.solve_press_and_hold()
        return True

    elif choice == "5":
        sec_in = input(f"Hold seconds [default {hold_sec}]: ").strip()
        x_in = input(f"Fallback X [default {cx}]: ").strip()
        y_in = input(f"Fallback Y [default {cy}]: ").strip()
        j_in = input(f"Jitter radius px [default {jitter}]: ").strip()
        v_in = input(f"Micro vibrate y/n [current {'y' if vib else 'n'}]: ").strip().lower()

        if sec_in.isdigit() and int(sec_in) > 0:
            config["captcha_hold_seconds"] = int(sec_in)
        if x_in.isdigit():
            config["captcha_x"] = int(x_in)
        if y_in.isdigit():
            config["captcha_y"] = int(y_in)
        if j_in.isdigit() and 1 <= int(j_in) <= 10:
            config["jitter_radius"] = int(j_in)
        if v_in in ("y", "yes", "1", "true"):
            config["micro_vibrate"] = True
        elif v_in in ("n", "no", "0", "false"):
            config["micro_vibrate"] = False

        ConfigManager.save_config(config)
        print("[+] Captcha settings saved.")
        return True

    elif choice == "0":
        print("[*] Exiting...")
        return False

    else:
        print("[!] Invalid choice.")
        return True


def main():
    config = ConfigManager.load_config()
    while True:
        try:
            if not run_menu_once(config):
                break
        except KeyboardInterrupt:
            print("\n[*] Interrupted. Returning to menu...")
        except EOFError:
            print("\n[*] EOF detected. Exiting...")
            break
        except Exception as e:
            print(f"\n[!] Error caught safely: {e}")
            time.sleep(1)


if __name__ == "__main__":
    main()
