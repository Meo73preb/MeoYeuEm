import os
import sys
import time
import json
import random
import sqlite3
import subprocess
import requests

# Path Configurations
TERMUX_DOWNLOAD_DIR = "/sdcard/Download"
COOKIE_FILE_PATH = os.path.join(TERMUX_DOWNLOAD_DIR, "cookie.txt")
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

WORK_DIR = os.path.join(SCRIPT_DIR, "vibi_data")
os.makedirs(WORK_DIR, exist_ok=True)

SERVER_LINKS_FILE = os.path.join(WORK_DIR, "server-links.json")
CONFIG_FILE = os.path.join(WORK_DIR, "config.json")

# Dùng /data/local/tmp để lệnh su chụp ảnh và đọc lại luôn ổn định
TMP_CAP_PATH = "/data/local/tmp/vibi_screen_cap.png"

# Executor workspace locations for heartbeat monitoring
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
        "jitter_radius": 6,
        "micro_vibrate": True
    }

    @staticmethod
    def load_config():
        cfg = dict(ConfigManager.DEFAULT_CONFIG)
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                    if isinstance(loaded, dict):
                        cfg.update(loaded)
            except Exception as e:
                print(f"[!] Config load warning: {e}")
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
        """Execute terminal command with elevated root privileges safely"""
        escaped_cmd = cmd.replace("'", "'\"'\"'")
        try:
            res = subprocess.run(
                f"su -c '{escaped_cmd}'",
                shell=True,
                capture_output=True,
                text=True,
                timeout=timeout
            )
            return (res.stdout or "").strip()
        except subprocess.TimeoutExpired:
            print(f"[!] Root command timed out: {cmd[:60]}...")
            return ""
        except Exception as e:
            print(f"[!] Root command error: {e}")
            return ""

    @staticmethod
    def fix_permissions(package_name):
        """Fix app directory ownership so Roblox can access SQLite DBs"""
        uid = SystemUtils.run_root_cmd(f"stat -c '%u:%g' '/data/data/{package_name}'")
        if uid and ":" in uid:
            SystemUtils.run_root_cmd(f"chown -R {uid} '/data/data/{package_name}/files'")
            SystemUtils.run_root_cmd(f"chown -R {uid} '/data/data/{package_name}/app_webview'")


class CaptchaSolver:
    @staticmethod
    def _capture_image():
        """Chụp ảnh màn hình và trả về PIL Image nếu có"""
        try:
            from PIL import Image
        except ImportError:
            return None

        SystemUtils.run_root_cmd(f"rm -f '{TMP_CAP_PATH}' && screencap -p '{TMP_CAP_PATH}' && chmod 666 '{TMP_CAP_PATH}'", timeout=10)
        if not os.path.exists(TMP_CAP_PATH):
            return None

        try:
            img = Image.open(TMP_CAP_PATH).convert("RGB")
            return img
        except Exception as e:
            print(f"[!] Image read warning: {e}")
            return None
        finally:
            SystemUtils.run_root_cmd(f"rm -f '{TMP_CAP_PATH}'", timeout=5)

    @staticmethod
    def find_green_target():
        """
        Tự chụp ảnh và chọn vị trí trung tâm vùng màu xanh trên màn hình.
        Trả về (x, y, radius_estimate) hoặc None.
        """
        img = CaptchaSolver._capture_image()
        if img is None:
            return None

        w, h = img.size
        pixels = img.load()
        green_points = []

        step = 5
        for y in range(int(h * 0.12), int(h * 0.88), step):
            for x in range(int(w * 0.08), int(w * 0.95), step):
                r, g, b = pixels[x, y]
                if g > r + 32 and g > b + 18 and g > 85:
                    green_points.append((x, y))

        if len(green_points) < 6:
            return None

        xs = [p[0] for p in green_points]
        ys = [p[1] for p in green_points]
        cx = sum(xs) // len(xs)
        cy = sum(ys) // len(ys)

        # Ước lượng bán kính an toàn để dao động ngẫu nhiên luôn nằm trong ô
        span_x = max(10, (max(xs) - min(xs)) // 4)
        span_y = max(10, (max(ys) - min(ys)) // 4)
        safe_jitter = max(2, min(8, span_x, span_y))
        return (cx, cy, safe_jitter)

    @staticmethod
    def check_green_at(x, y):
        """Kiểm tra xem vùng quanh (x, y) còn màu xanh không"""
        img = CaptchaSolver._capture_image()
        if img is None:
            return None

        w, h = img.size
        cx = max(0, min(w - 1, int(x)))
        cy = max(0, min(h - 1, int(y)))
        r, g, b = img.getpixel((cx, cy))
        return (g > r + 28 and g > b + 15 and g > 80)

    @staticmethod
    def micro_vibrate(enabled=True):
        """Rung nhẹ trong lúc giữ nếu bật và thiết bị hỗ trợ"""
        if not enabled:
            return
        SystemUtils.run_root_cmd(
            "cmd vibrator vibrate 25 2>/dev/null || true",
            timeout=4
        )

    @staticmethod
    def solve_press_and_hold(hold_seconds=None, x=None, y=None):
        """
        Tự chụp ảnh chọn vị trí xanh, chạm & giữ kèm rung nhẹ + vị trí ngẫu nhiên nhỏ
        nhưng vẫn chạm đúng; nhả khi hết màu xanh hoặc hết thời gian cố định (mặc định 20s).
        """
        cfg = ConfigManager.load_config()
        if hold_seconds is None:
            hold_seconds = int(cfg.get("captcha_hold_seconds", 20))
        if hold_seconds <= 0:
            hold_seconds = 20

        base_jitter = int(cfg.get("jitter_radius", 6))
        vibrate_enabled = bool(cfg.get("micro_vibrate", True))

        detected = CaptchaSolver.find_green_target()
        if detected:
            base_x, base_y, est_jitter = detected
            jitter = min(base_jitter, est_jitter)
            print(f"[+] Auto-selected green center: ({base_x}, {base_y}) | jitter=±{jitter}px")
        else:
            base_x = int(x if x is not None else cfg.get("captcha_x", 540))
            base_y = int(y if y is not None else cfg.get("captcha_y", 580))
            jitter = max(2, min(base_jitter, 6))
            print(f"[*] Fallback center: ({base_x}, {base_y}) | jitter=±{jitter}px")

        print(f"[*] Holding up to {hold_seconds}s (default 20s) with micro-vibration & safe random offset...")

        start_time = time.time()
        chunk_sec = 2.0
        cur_x, cur_y = base_x, base_y

        while (time.time() - start_time) < hold_seconds:
            remaining = hold_seconds - (time.time() - start_time)
            step_dur = min(chunk_sec, remaining)
            if step_dur <= 0.1:
                break

            # Vị trí ngẫu nhiên nhỏ quanh tâm nhưng vẫn đảm bảo chạm đúng ô
            next_x = base_x + random.randint(-jitter, jitter)
            next_y = base_y + random.randint(-jitter, jitter)
            dur_ms = int(step_dur * 1000)

            CaptchaSolver.micro_vibrate(vibrate_enabled)

            # Giữ liên tục từ vị trí hiện tại sang vị trí ngẫu nhiên lân cận
            SystemUtils.run_root_cmd(
                f"input swipe {cur_x} {cur_y} {next_x} {next_y} {dur_ms}",
                timeout=int(step_dur) + 6
            )
            cur_x, cur_y = next_x, next_y

            # Sau 2 giây đầu, nếu dò được ảnh và màu xanh đã hết thì kết thúc sớm
            if (time.time() - start_time) >= 2.0:
                still_green = CaptchaSolver.check_green_at(base_x, base_y)
                if still_green is False:
                    print("[+] Green area cleared -> stopping hold early.")
                    break

        elapsed = round(time.time() - start_time, 1)
        print(f"[+] Captcha hold completed in {elapsed}s.")


class RobloxManager:
    @staticmethod
    def get_installed_packages(prefix=None):
        """Get all matching Roblox package clones installed on device"""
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
        """Force stop specific package instance"""
        SystemUtils.run_root_cmd(f"am force-stop '{package_name}'")

    @staticmethod
    def launch_game(package_name, place_or_link):
        """Launch Roblox game instance via Intent"""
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
        """Parse cookie safely from plain cookie or colon-delimited string"""
        parts = raw_line.strip().split(":")
        if len(parts) >= 4:
            candidate = parts[2] + parts[3]
            if len(candidate) > 50:
                return candidate
        return raw_line.strip()

    @staticmethod
    def validate_cookie(cookie):
        """Check .ROBLOSECURITY validity via Roblox Users API"""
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
            print(f"[!] Cookie validation network error: {e}")
        return None, None

    @staticmethod
    def inject_single_package(package_name, cookie):
        """Inject cookie & appStorage safely without crashing on missing DBs"""
        user_id, username = SessionInjector.validate_cookie(cookie)
        if not user_id:
            print(f"[!] Cookie for {package_name} is invalid or expired.")
            return False

        print(f"[+] Authenticated: {username} (ID: {user_id}) for package: {package_name}")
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
                print(f"[!] SQLite update warning: {e}")

        SystemUtils.run_root_cmd(f"mkdir -p '{target_appstorage_dir}' '{target_cookies_dir}'")
        SystemUtils.run_root_cmd(f"cp '{temp_json}' '{target_appstorage}'")
        SystemUtils.run_root_cmd(f"chmod 666 '{target_appstorage}'")

        if has_valid_db and os.path.exists(temp_db):
            SystemUtils.run_root_cmd(f"cp '{temp_db}' '{target_cookies_db}'")
            SystemUtils.run_root_cmd(f"chmod 666 '{target_cookies_db}'")

        SystemUtils.fix_permissions(package_name)

        for tmp in (temp_json, temp_db):
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except Exception:
                    pass

        print(f"[*] Booting {package_name} via Launcher activity to commit session state...")
        SystemUtils.run_root_cmd(f"monkey -p '{package_name}' -c android.intent.category.LAUNCHER 1")
        time.sleep(12)
        RobloxManager.kill_package(package_name)
        print(f"[+] Session registered successfully for {package_name}.")
        return True

    @staticmethod
    def handle_login():
        """Interactive cookie login handler with multi-package selection support"""
        if not os.path.exists(COOKIE_FILE_PATH):
            print(f"[!] Cookie file missing: {COOKIE_FILE_PATH}")
            return

        with open(COOKIE_FILE_PATH, "r", encoding="utf-8") as f:
            lines = [line.strip() for line in f if line.strip()]

        if not lines:
            print(f"[!] {COOKIE_FILE_PATH} is empty. Please add cookies.")
            return

        packages = RobloxManager.get_installed_packages()
        print(f"\n[*] Detected {len(packages)} target package(s):")
        for idx, pkg in enumerate(packages, 1):
            print(f"  [{idx}] {pkg}")

        if len(packages) > 1:
            print("\nSelect target package option:")
            print("  [0] Inject unique cookie to EACH package sequentially")
            print("  [1-N] Select specific package number")

            choice = input("Enter choice: ").strip()
            if choice == "0":
                for i, pkg in enumerate(packages):
                    if i < len(lines):
                        cookie = SessionInjector.parse_cookie_line(lines[i])
                        SessionInjector.inject_single_package(pkg, cookie)
                    else:
                        print(f"[!] Not enough cookies in cookie.txt for package {pkg}. Skipping.")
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
        """Writes executor check script that drops active user flag in workspace"""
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
                    print(f"[!] Failed writing autoexec in {autoexec_dir}: {e}")
        if found:
            print("[+] Executor heartbeat hook placed in Autoexec paths.")
        else:
            print("[*] No active executor workspaces found. Heartbeat step skipped.")

    @staticmethod
    def has_active_executors():
        """Check if any supported executor workspace exists"""
        return any(os.path.exists(os.path.normpath(path)) for path in WORKSPACE_PATHS)


def run_menu_once(config):
    """Chạy 1 lượt menu và trả về False nếu người dùng chọn thoát"""
    current_prefix = config.get("package_prefix", "com.roblox")
    hold_sec = config.get("captcha_hold_seconds", 20)
    cx = config.get("captcha_x", 540)
    cy = config.get("captcha_y", 580)
    jitter = config.get("jitter_radius", 6)
    vib = config.get("micro_vibrate", True)

    print("\n====================================================")
    print("   VIBI REJOIN TOOL (V2.2 TERMUX SU STABLE)         ")
    print(f"   Prefix: {current_prefix} | Hold: {hold_sec}s | Center: ({cx},{cy}) | ±{jitter}px | Vib:{vib}")
    print("====================================================")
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
            print("[*] Executor environment detected. Initializing heartbeat hook...")
            ExecutorHeartbeat.setup_lua_script()
        else:
            print("[*] No executor detected. Proceeding directly with game launch...")

        try:
            while True:
                for pkg in packages:
                    RobloxManager.launch_game(pkg, place_id)
                    time.sleep(15)

                print("[*] Instances running... Monitoring interval active.")
                time.sleep(60)
        except KeyboardInterrupt:
            print("\n[*] Auto Rejoin stopped. Returning to menu...")
            return True

    elif choice == "2":
        SessionInjector.handle_login()
        return True

    elif choice == "3":
        new_prefix = input("Enter package prefix to scan (e.g. vip.tab or com.roblox): ").strip()
        if new_prefix:
            config["package_prefix"] = new_prefix
            ConfigManager.save_config(config)
            print(f"[+] Saved prefix: '{new_prefix}'")

            scanned = RobloxManager.get_installed_packages(new_prefix)
            print(f"[*] Scanned {len(scanned)} package(s) matching prefix:")
            for pkg in scanned:
                print(f"  - {pkg}")
        return True

    elif choice == "4":
        CaptchaSolver.solve_press_and_hold()
        return True

    elif choice == "5":
        sec_in = input(f"Hold seconds [default {hold_sec}]: ").strip()
        x_in = input(f"Fallback X coordinate [default {cx}]: ").strip()
        y_in = input(f"Fallback Y coordinate [default {cy}]: ").strip()
        j_in = input(f"Safe random jitter radius px [default {jitter}]: ").strip()
        v_in = input(f"Micro vibrate during hold (y/n) [current {'y' if vib else 'n'}]: ").strip().lower()

        if sec_in.isdigit() and int(sec_in) > 0:
            config["captcha_hold_seconds"] = int(sec_in)
        if x_in.isdigit():
            config["captcha_x"] = int(x_in)
        if y_in.isdigit():
            config["captcha_y"] = int(y_in)
        if j_in.isdigit() and 1 <= int(j_in) <= 15:
            config["jitter_radius"] = int(j_in)
        if v_in in ("y", "yes", "1", "true"):
            config["micro_vibrate"] = True
        elif v_in in ("n", "no", "0", "false"):
            config["micro_vibrate"] = False

        ConfigManager.save_config(config)
        print("[+] Captcha settings saved.")
        return True

    elif choice == "0":
        print("[*] Exiting cleanly...")
        return False

    else:
        print("[!] Invalid choice.")
        return True


def main():
    config = ConfigManager.load_config()
    while True:
        try:
            keep_going = run_menu_once(config)
            if not keep_going:
                break
        except KeyboardInterrupt:
            print("\n[*] Interrupted. Returning to main menu...")
        except EOFError:
            print("\n[*] Input stream closed. Exiting cleanly...")
            break
        except Exception as e:
            print(f"\n[!] Recovered from unexpected error: {e}")
            time.sleep(1)


if __name__ == "__main__":
    main()
