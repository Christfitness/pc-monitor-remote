"""
PC Monitor v5 - retro dashboard that recognises your GPU, plus remote control.

Run from source:  pip install psutil nvidia-ml-py pystray pillow "qrcode[pil]"
                  python pc_monitor.py
Build an .exe:    double-click build_exe.bat

Phone pairing + control PIN: tray icon > "Connect phone / PIN".
CPU temp/power: run LibreHardwareMonitor (admin) with
Options > Remote Web Server > Run.
Local AI panel: works with Ollama (http://localhost:11434).
"""
import io
import ipaddress
import math
import json
import os
import platform
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import psutil

try:
    import pynvml
    pynvml.nvmlInit()
    GPU = pynvml.nvmlDeviceGetHandleByIndex(0)
except Exception:
    GPU = None

APP = "PCMonitor"
LHM_URL = "http://localhost:8085/data.json"
OLLAMA = "http://localhost:11434"
NOWIN = 0x08000000 if os.name == "nt" else 0  # hide console windows for helper commands

# ---- Alert thresholds (edit to taste) ----
GPU_POWER_WARN, GPU_POWER_CRIT = 0.90, 0.98   # fraction of the card's power limit
GPU_TEMP_WARN, GPU_TEMP_CRIT = 80, 88
CPU_TEMP_WARN, CPU_TEMP_CRIT = 85, 92
RAM_WARN, RAM_CRIT = 90, 97

UNLOCK_SECONDS = 600       # how long the control PIN stays unlocked on a phone
MAX_PIN_FAILS = 5          # wrong PINs allowed per minute before lockout
CRITICAL = {"system", "system idle process", "registry", "smss.exe", "csrss.exe",
            "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe", "svchost.exe",
            "dwm.exe", "explorer.exe", "pcmonitor.exe", "memcompression", "fontdrvhost.exe"}


def log(msg):
    if sys.stdout:
        print(msg)


# ---------------- config (pairing key, control PIN, port) ----------------
def cfg_file():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    folder = os.path.join(base, APP)
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "config.json")


def save_cfg():
    with open(cfg_file(), "w") as f:
        json.dump({k: CFG[k] for k in ("key", "port", "pin")}, f)


def load_cfg():
    first = False
    try:
        with open(cfg_file()) as f:
            cfg = json.load(f)
    except Exception:
        cfg, first = {}, True
    cfg.setdefault("key", secrets.token_urlsafe(9))
    cfg.setdefault("port", 8000)
    cfg.setdefault("pin", f"{secrets.randbelow(10**6):06d}")
    cfg["first_run"] = first
    return cfg


CFG = load_cfg()
save_cfg()
PORT = CFG["port"]

# ---------------- CPU sampler (background, steady) ----------------
_cpu = {"total": 0.0, "cores": []}


def _cpu_sampler():
    while True:
        cores = psutil.cpu_percent(interval=1, percpu=True)
        if cores:
            _cpu["cores"] = cores
            _cpu["total"] = sum(cores) / len(cores)


# ---------------- Recognising the build (for the banner) ----------------
def identify_gpu(raw):
    """Turn a driver name like 'NVIDIA GeForce RTX 4080 SUPER' into banner pieces."""
    n = re.sub(r"\((?:R|TM)\)", "", raw or "", flags=re.I)
    n = re.sub(r"\s+", " ", n).strip()
    low = n.lower()
    info = {"raw": n, "brand": "generic", "vendor": "", "family": "", "model": n or "No GPU found",
            "arch": "", "tag": ""}
    if not n:
        return info
    if any(k in low for k in ("laptop", "max-q", "mobile")):
        info["tag"] = "Laptop"

    if re.search(r"nvidia|geforce|quadro|\brtx\b|\bgtx\b", low):
        info.update(brand="nvidia", vendor="NVIDIA", family="GeForce")
        m = re.search(r"\b(RTX|GTX|GT|MX|TITAN)\s+(PRO\s+)?([A-Z]?\d{3,5})\b", n, re.I)
        if m:
            kind, pro, num = m.group(1).upper(), bool(m.group(2)), m.group(3).upper()
            suf = []
            for tok in n[m.end():].split():
                t = tok.lower()
                if t == "ti":
                    suf.append("Ti")
                elif t == "super":
                    suf.append("SUPER")
                elif t == "d":
                    suf.append("D")
                else:
                    break
            info["model"] = " ".join([kind] + (["PRO"] if pro else []) + [num] + suf)
            if pro or num[0].isalpha() or re.search(r"quadro|workstation|generation", low):
                info["family"] = "RTX PRO" if kind == "RTX" else "Quadro"
            digits = int(re.sub(r"\D", "", num) or 0)
            arch = ""
            if pro:
                arch = "Blackwell"
            elif num[0].isalpha():
                arch = "Ampere"
            elif kind == "RTX":
                arch = {50: "Blackwell", 40: "Ada Lovelace", 30: "Ampere", 20: "Turing"}.get(digits // 100, "")
            elif kind == "GTX":
                arch = {16: "Turing", 10: "Pascal", 9: "Maxwell"}.get(digits // 100, "")
            for word, label in (("blackwell", "Blackwell"), ("ada", "Ada Lovelace"), ("ampere", "Ampere")):
                if re.search(r"\b" + word + r"\b", low):
                    arch = label
            info["arch"] = arch
        else:
            info["model"] = re.sub(r"(?i)^nvidia\s+|geforce\s+|\s+graphics$", "", n).strip() or n
        return info

    if "radeon" in low or re.search(r"\bamd\b", low) and "ryzen" not in low:
        info.update(brand="amd", vendor="AMD", family="Radeon")
        m = re.search(r"\bRX\s*(\d{3,4})\s*(XTX|XT|GRE|M|S)?\b", n, re.I)
        pro = re.search(r"\bPRO\s+([WV]?\d{3,4}\w*)", n, re.I)
        igpu = re.search(r"\bRadeon\s+(\d{3}M)\b", n, re.I)
        if m:
            num = int(m.group(1))
            info["model"] = "RX " + m.group(1) + (" " + m.group(2).upper() if m.group(2) else "")
            if num >= 9000:
                info["arch"] = "RDNA 4"
            elif num >= 7000:
                info["arch"] = "RDNA 3"
            elif num >= 6000:
                info["arch"] = "RDNA 2"
            elif num >= 5000:
                info["arch"] = "RDNA"
            else:
                info["arch"] = "Polaris"
        elif pro:
            info["model"] = "PRO " + pro.group(1).upper()
            info["family"] = "Radeon PRO"
            info["arch"] = {"7": "RDNA 3", "6": "RDNA 2"}.get(pro.group(1).lstrip("WVwv")[:1], "")
        elif igpu:
            info["model"] = "Radeon " + igpu.group(1).upper()
            info["tag"] = "Integrated"
        elif re.search(r"radeon\s+graphics$", low):
            info["model"] = "Radeon Graphics"
            info["tag"] = "Integrated"
        else:
            info["model"] = re.sub(r"(?i)^amd\s+|^radeon\s+|\s+graphics$", "", n).strip() or n
            info["model"] = "Radeon " + info["model"] if info["model"] != n else n
        return info

    if "intel" in low or re.search(r"\barc\b", low):
        info.update(brand="intel", vendor="Intel", family="Arc")
        m = re.search(r"\bArc\s+(?:Pro\s+)?([AB]\d{3}[A-Z]?)", n, re.I)
        if m:
            info["model"] = "Arc " + m.group(1).upper()
            info["arch"] = "Battlemage" if m.group(1).upper().startswith("B") else "Alchemist"
        elif re.search(r"\barc\b", low):
            info["model"] = "Arc Graphics"
            info["tag"] = "Integrated"
        else:
            info["family"] = "Graphics"
            m2 = re.search(r"\b(UHD|Iris(?: Xe)?|HD)\s+Graphics\s*(\d+)?", n, re.I)
            info["model"] = (m2.group(1) + (" " + m2.group(2) if m2.group(2) else "")) if m2 else \
                re.sub(r"(?i)^intel\s+", "", n)
            info["tag"] = "Integrated"
        return info

    info["model"] = n
    return info


def gpu_rank(name):
    """Prefer a real graphics card over the CPU's built-in graphics or virtual adapters."""
    low = (name or "").lower()
    if not low or re.search(r"virtual|parsec|basic|remote|mirror|meta |vmware|citrix|idd|displaylink", low):
        return 0
    return 1 if identify_gpu(name)["tag"] == "Integrated" else 3


def clean_cpu(name):
    n = re.sub(r"\((?:R|TM)\)", "", name or "", flags=re.I)
    n = re.sub(r"\s+CPU\b.*$", "", n)
    n = re.sub(r"\s*@.*$", "", n)
    n = re.sub(r"\b\d+(?:st|nd|rd|th) Gen\b", "", n)
    n = re.sub(r"\b\d+-Core Processor\b|\bProcessor\b|\bWith Radeon.*$", "", n, flags=re.I)
    n = re.sub(r"^\s*(AMD|Intel)\s+", "", n.strip(), flags=re.I)
    n = re.sub(r"\s+", " ", n).strip()
    if re.match(r"i[3579]-", n):
        n = "Core " + n
    return n


def clean_board(maker, product):
    maker = (maker or "").strip()
    for old, new in (("ASUSTeK COMPUTER INC.", "ASUS"), ("Micro-Star International Co., Ltd.", "MSI"),
                     ("Gigabyte Technology Co., Ltd.", "GIGABYTE"), ("ASRock", "ASRock")):
        if maker.lower() == old.lower():
            maker = new
    maker = re.sub(r"(?i),?\s*(inc\.?|co\.?,? ltd\.?|technology|computer)\b", "", maker).strip()
    return (maker + " " + (product or "").strip()).strip()


BUILD = {"ready": False, "host": platform.node(), "gpu": identify_gpu(""), "vram_gb": 0, "cpu": "",
         "cores": psutil.cpu_count(logical=False) or 0, "threads": psutil.cpu_count() or 0,
         "ram_gb": int(math.ceil(psutil.virtual_memory().total / 2**30 / 4) * 4),
         "ram_type": "", "board": "", "os": ""}
RAM_TYPES = {20: "DDR", 21: "DDR2", 24: "DDR3", 26: "DDR4", 34: "DDR5"}


def _reg_cpu():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            return winreg.QueryValueEx(k, "ProcessorNameString")[0]
    except Exception:
        pass
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except Exception:
        pass
    return platform.processor()


def _reg_vram_gb(name):
    """The graphics driver stores the true VRAM size in the registry (WMI caps at 4 GB)."""
    try:
        import winreg
        base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as k:
            for i in range(40):
                try:
                    sub = winreg.EnumKey(k, i)
                except OSError:
                    break
                if not sub.isdigit():
                    continue
                try:
                    with winreg.OpenKey(k, sub) as sk:
                        desc = str(winreg.QueryValueEx(sk, "DriverDesc")[0])
                        if desc.lower() not in name.lower() and name.lower() not in desc.lower():
                            continue
                        v = winreg.QueryValueEx(sk, "HardwareInformation.qwMemorySize")[0]
                        if isinstance(v, (bytes, bytearray)):
                            v = int.from_bytes(v, "little")
                        if v:
                            return int(round(v / 2**30))
                except OSError:
                    continue
    except Exception:
        pass
    return 0


PS_CMD = ("$ErrorActionPreference='SilentlyContinue';"
          "$g=@(Get-CimInstance Win32_VideoController|Select-Object Name);"
          "$m=@(Get-CimInstance Win32_PhysicalMemory|Select-Object SMBIOSMemoryType,ConfiguredClockSpeed,Speed);"
          "$b=Get-CimInstance Win32_BaseBoard|Select-Object Manufacturer,Product;"
          "$o=(Get-CimInstance Win32_OperatingSystem).Caption;"
          "[pscustomobject]@{gpus=$g;ram=$m;board=$b;os=$o}|ConvertTo-Json -Compress -Depth 4")


def _as_list(x):
    return x if isinstance(x, list) else ([x] if x else [])


def detect_build():
    """Runs once in the background. Everything is optional: missing pieces are simply left out."""
    info = {}
    if os.name == "nt":
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_CMD],
                               capture_output=True, text=True, timeout=40, creationflags=NOWIN)
            info = json.loads(r.stdout or "{}")
        except Exception:
            info = {}
    try:
        names = [g.get("Name", "") for g in _as_list(info.get("gpus"))]
        if GPU:
            n = pynvml.nvmlDeviceGetName(GPU)
            gname = n.decode() if isinstance(n, bytes) else n
        else:
            gname = max(names, key=gpu_rank) if names and max(map(gpu_rank, names)) else ""
        BUILD["gpu"] = identify_gpu(gname)
        if GPU:
            try:
                BUILD["vram_gb"] = int(round(pynvml.nvmlDeviceGetMemoryInfo(GPU).total / 2**30))
            except Exception:
                pass
        if not BUILD["vram_gb"] and gname:
            BUILD["vram_gb"] = _reg_vram_gb(gname)
        BUILD["cpu"] = clean_cpu(_reg_cpu())
        mods = _as_list(info.get("ram"))
        types = [RAM_TYPES.get(int(m.get("SMBIOSMemoryType") or 0), "") for m in mods]
        speeds = [int(m.get("ConfiguredClockSpeed") or m.get("Speed") or 0) for m in mods]
        if types and types[0]:
            BUILD["ram_type"] = types[0] + ("-" + str(max(speeds)) if max(speeds) else "")
        bd = info.get("board") or {}
        BUILD["board"] = clean_board(bd.get("Manufacturer"), bd.get("Product"))
        BUILD["os"] = re.sub(r"(?i)^microsoft\s+", "", info.get("os") or "")
    finally:
        BUILD["ready"] = True


# ---------------- LibreHardwareMonitor (CPU temp/power, plus AMD/Intel graphics) ----------------
_lhm = {"t": 0, "data": {}}
CPU_RE = re.compile(r"ryzen|threadripper|epyc|athlon|xeon|pentium|celeron|\bcore\b|\bi[3579]-|ultra \d", re.I)
GPU_RE = re.compile(r"radeon|geforce|\brtx\b|\bgtx\b|\barc\b|graphics|quadro", re.I)


def _num(txt):
    m = re.search(r"-?\d+(?:[.,]\d+)?", txt or "")
    return float(m.group(0).replace(",", ".")) if m else None


def parse_lhm(tree):
    out, gpus = {}, []

    def walk(node, kind, grp, rec):
        kids = node.get("Children", [])
        name, vtxt = node.get("Text", ""), node.get("Value", "") or ""
        if kids and kind is None:
            img = str(node.get("ImageURL", ""))
            if img.endswith("cpu.png"):
                kind = "cpu"
            elif GPU_RE.search(name):
                kind = "gpu"
                rec = {"name": name}
                gpus.append(rec)
            elif CPU_RE.search(name):
                kind = "cpu"
        elif kids and kind:
            grp = name
        for ch in kids:
            walk(ch, kind, grp, rec)
        if kids or not kind or not vtxt:
            return
        val = _num(vtxt)
        if val is None:
            return
        if kind == "cpu":
            if "°C" in vtxt:
                score = 3 if ("Tctl" in name or "Package" in name) else 2 if ("Tdie" in name and "CCD" not in name) else 1 if ("Core" in name or "CCD" in name) else 0
                if score and score > out.get("_ts", 0):
                    out["cpu_temp"], out["_ts"] = val, score
            elif vtxt.strip().endswith("W") and "Package" in name:
                out["cpu_power"] = val
        elif kind == "gpu" and rec is not None:
            g = (grp or "").lower()
            if g == "load" and name.endswith("GPU Core"):
                rec["load"] = val
            elif g == "temperatures" and name.endswith("GPU Core"):
                rec["temp"] = val
            elif g == "clocks" and name.endswith("GPU Core"):
                rec["clock"] = val
            elif g == "clocks" and name.endswith("GPU Memory"):
                rec["mem_clock"] = val
            elif g == "powers" and "power" not in rec or (g == "powers" and any(k in name for k in ("Package", "Total", "Board"))):
                rec["power"] = val
            elif g == "controls" and "Fan" in name:
                rec["fan"] = val
            elif g == "data" and "Memory" in name and ("Used" in name or "Total" in name):
                gb = val / 1024 if "MB" in vtxt else val
                rec["vram_used" if "Used" in name else "vram_total"] = gb

    walk(tree, None, "", None)
    out.pop("_ts", None)
    out["gpus"] = gpus
    return out


def read_lhm():
    if time.time() - _lhm["t"] < 1.5:
        return _lhm["data"]
    data = {}
    try:
        with urllib.request.urlopen(LHM_URL, timeout=1) as r:
            data = parse_lhm(json.load(r))
    except Exception:
        pass
    _lhm.update(t=time.time(), data=data)
    return data


# ---------------- GPU ----------------
PEAK = {"power": 0.0, "temp": 0}


def _peaks(g):
    if g["power"]:
        PEAK["power"] = max(PEAK["power"], g["power"])
    if g["temp"]:
        PEAK["temp"] = max(PEAK["temp"], g["temp"])
    g["peak_power"], g["peak_temp"] = PEAK["power"], PEAK["temp"]
    return g


def gpu_stats():
    if GPU:
        g = {"source": "nvml"}

        def try_(key, fn):
            try:
                g[key] = fn()
            except Exception:
                g[key] = None

        name = pynvml.nvmlDeviceGetName(GPU)
        g["name"] = name.decode() if isinstance(name, bytes) else name
        try_("temp", lambda: pynvml.nvmlDeviceGetTemperature(GPU, pynvml.NVML_TEMPERATURE_GPU))
        try_("load", lambda: pynvml.nvmlDeviceGetUtilizationRates(GPU).gpu)
        try_("power", lambda: pynvml.nvmlDeviceGetPowerUsage(GPU) / 1000)
        try_("power_limit", lambda: pynvml.nvmlDeviceGetEnforcedPowerLimit(GPU) / 1000)
        try_("fan", lambda: pynvml.nvmlDeviceGetFanSpeed(GPU))
        try_("clock", lambda: pynvml.nvmlDeviceGetClockInfo(GPU, pynvml.NVML_CLOCK_GRAPHICS))
        try_("clock_max", lambda: pynvml.nvmlDeviceGetMaxClockInfo(GPU, pynvml.NVML_CLOCK_GRAPHICS))
        try_("mem_clock", lambda: pynvml.nvmlDeviceGetClockInfo(GPU, pynvml.NVML_CLOCK_MEM))
        try:
            m = pynvml.nvmlDeviceGetMemoryInfo(GPU)
            g["vram_used"], g["vram_total"] = m.used / 2**30, m.total / 2**30
        except Exception:
            g["vram_used"] = g["vram_total"] = None
        return _peaks(g)
    # AMD / Intel: take the numbers from LibreHardwareMonitor if it is running
    cands = read_lhm().get("gpus") or []
    if not cands:
        return None
    r = max(cands, key=lambda c: gpu_rank(c.get("name")))
    g = {"source": "lhm", "name": r.get("name", ""), "temp": r.get("temp"), "load": r.get("load"),
         "power": r.get("power"), "power_limit": None, "fan": r.get("fan"), "clock": r.get("clock"),
         "clock_max": None, "mem_clock": r.get("mem_clock"),
         "vram_used": r.get("vram_used"), "vram_total": r.get("vram_total")}
    for k in ("temp", "load", "clock", "mem_clock", "fan"):
        if g[k] is not None:
            g[k] = int(round(g[k]))
    return _peaks(g)


# ---------------- alerts + stats ----------------
def build_alerts(s):
    a = []
    g = s["gpu"]
    if g:
        if g["power"] and g["power_limit"]:
            f = g["power"] / g["power_limit"]
            if f >= GPU_POWER_CRIT:
                a.append({"level": "crit", "msg": f"GPU power at limit: {g['power']:.0f}W / {g['power_limit']:.0f}W"})
            elif f >= GPU_POWER_WARN:
                a.append({"level": "warn", "msg": f"GPU power high: {g['power']:.0f}W / {g['power_limit']:.0f}W"})
        if g["temp"] is not None:
            if g["temp"] >= GPU_TEMP_CRIT:
                a.append({"level": "crit", "msg": f"GPU temp {g['temp']}\u00b0C"})
            elif g["temp"] >= GPU_TEMP_WARN:
                a.append({"level": "warn", "msg": f"GPU temp {g['temp']}\u00b0C"})
    t = s.get("cpu_temp")
    if t is not None:
        if t >= CPU_TEMP_CRIT:
            a.append({"level": "crit", "msg": f"CPU temp {t:.0f}\u00b0C"})
        elif t >= CPU_TEMP_WARN:
            a.append({"level": "warn", "msg": f"CPU temp {t:.0f}\u00b0C"})
    if s["ram"] >= RAM_CRIT:
        a.append({"level": "crit", "msg": f"RAM {s['ram']:.0f}% full"})
    elif s["ram"] >= RAM_WARN:
        a.append({"level": "warn", "msg": f"RAM {s['ram']:.0f}% full"})
    return a



# ---------------- Local AI (Ollama) ----------------
AI_LAST = {}
_ai_cache = {"t": 0, "data": {"up": False}}


def ollama(path, payload=None, timeout=3):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(OLLAMA + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def ai_stats(force=False):
    if not force and time.time() - _ai_cache["t"] < 3:
        return _ai_cache["data"]
    try:
        ps = ollama("/api/ps", timeout=1)
        tags = ollama("/api/tags", timeout=1)
        loaded = [{"name": m.get("name"), "vram": m.get("size_vram", 0) / 1e9} for m in ps.get("models", [])]
        data = {"up": True, "loaded": loaded,
                "installed": [m.get("name") for m in tags.get("models", [])], "last": AI_LAST}
    except Exception:
        data = {"up": False}
    _ai_cache.update(t=time.time(), data=data)
    return data


def ai_action(action, model):
    if action == "start":
        try:
            subprocess.Popen(["ollama", "serve"], creationflags=NOWIN,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except FileNotFoundError:
            return False, "Ollama not found. Install it from ollama.com"
        return True, "Starting Ollama..."
    if action == "stop":
        subprocess.run(["taskkill", "/F", "/IM", "ollama.exe", "/IM", "ollama app.exe"],
                       creationflags=NOWIN, capture_output=True)
        ai_stats(force=True)
        return True, "Stopped Ollama"
    installed = ai_stats(force=True).get("installed", [])
    if model not in installed:
        return False, "Unknown model"
    if action == "load":
        ollama("/api/generate", {"model": model, "keep_alive": -1}, timeout=180)
        ai_stats(force=True)
        return True, f"Loaded {model}"
    if action == "unload":
        ollama("/api/generate", {"model": model, "keep_alive": 0}, timeout=30)
        ai_stats(force=True)
        return True, f"Unloaded {model}"
    if action == "bench":
        r = ollama("/api/generate", {"model": model, "stream": False,
                                     "prompt": "Write a 150 word story about a robot.",
                                     "options": {"num_predict": 200}}, timeout=180)
        tps = r["eval_count"] / (r["eval_duration"] / 1e9)
        AI_LAST.update(model=model, tps=round(tps, 1), t=time.time())
        ai_stats(force=True)
        return True, f"{model}: {tps:.1f} tokens/sec"
    return False, "Unknown action"


# ---------------- Remote control ----------------
POWER = {
    "lock": ["rundll32.exe", "user32.dll,LockWorkStation"],
    "sleep": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
    "restart": ["shutdown", "/r", "/t", "10"],
    "shutdown": ["shutdown", "/s", "/t", "10"],
    "cancel": ["shutdown", "/a"],
}
UNLOCK = {}   # token -> expiry time
FAILS = []    # timestamps of wrong PINs


def check_pin(pin):
    """True = correct, False = wrong, None = locked out."""
    now = time.time()
    FAILS[:] = [t for t in FAILS if now - t < 60]
    if len(FAILS) >= MAX_PIN_FAILS:
        return None
    if secrets.compare_digest(str(pin).encode(), CFG["pin"].encode()):
        return True
    FAILS.append(now)
    return False


def kill_process(pid, name):
    if pid == os.getpid() or pid <= 4:
        return False, "Refused: protected process"
    try:
        p = psutil.Process(pid)
        pn = p.name()
        if pn.lower() != name.lower():
            return False, "That process changed. Refresh and try again"
        if pn.lower() in CRITICAL:
            return False, f"Refused: {pn} is a protected system process"
        p.terminate()
        try:
            p.wait(2)
        except psutil.TimeoutExpired:
            p.kill()
        return True, f"Ended {pn}"
    except psutil.AccessDenied:
        return False, "Access denied (that app needs admin rights)"
    except psutil.NoSuchProcess:
        return False, "Already closed"


_net = {"t": time.time(), "c": psutil.net_io_counters()}
_lock = threading.Lock()


def get_stats():
    with _lock:
        now = time.time()
        c = psutil.net_io_counters()
        dt = max(now - _net["t"], 0.001)
        down = (c.bytes_recv - _net["c"].bytes_recv) / dt
        up = (c.bytes_sent - _net["c"].bytes_sent) / dt
        _net["t"], _net["c"] = now, c

    mem = psutil.virtual_memory()
    disks = []
    for p in psutil.disk_partitions(all=False):
        if "cdrom" in p.opts or not p.fstype:
            continue
        try:
            u = psutil.disk_usage(p.mountpoint)
            disks.append({"mount": p.mountpoint, "pct": u.percent,
                          "used": u.used / 1e9, "total": u.total / 1e9})
        except Exception:
            pass
    top = sorted(psutil.process_iter(["pid", "name", "memory_percent"]),
                 key=lambda p: p.info["memory_percent"] or 0, reverse=True)[:8]
    lhm = read_lhm()
    s = {
        "host": platform.node(),
        "cpu": _cpu["total"], "cores": _cpu["cores"],
        "cpu_temp": lhm.get("cpu_temp"), "cpu_power": lhm.get("cpu_power"),
        "ram": mem.percent, "ram_used": mem.used / 2**30, "ram_total": mem.total / 2**30,
        "disks": disks, "down": down / 1e6, "up": up / 1e6,
        "uptime": now - psutil.boot_time(), "gpu": gpu_stats(), "ai": ai_stats(), "build": BUILD,
        "top": [{"pid": p.info["pid"], "name": p.info["name"],
                 "mem": round(p.info["memory_percent"] or 0, 1)} for p in top],
    }
    s["alerts"] = build_alerts(s)
    return s


PAGE = r"""<!doctype html>
<html lang="en" data-brand="generic"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#0a0914">
<meta name="mobile-web-app-capable" content="yes">
<link rel="manifest" href="/manifest.json"><link rel="icon" href="/icon.svg">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Orbitron:wght@700;900&display=swap">
<title>PC Monitor</title>
<style>
:root{--bg:#0a0914;--s1:rgba(255,255,255,.045);--s2:rgba(255,255,255,.08);--line:rgba(255,255,255,.09);--tx:#ece9f7;--mut:#9b97b3;
  --ok:#3ee6a0;--warn:#ffc24b;--crit:#ff5a6e;
  --acc:#b388ff;--acc2:#ff3ea5;--sun1:#ffd23f;--sun2:#ff3ea5;--sky1:#150a3b;--sky2:#5b1d7e;--glow:rgba(179,136,255,.55);color-scheme:dark}
[data-brand=nvidia]{--acc:#8bff5a;--acc2:#1ee6d0;--sun1:#ffe45e;--sun2:#ff3ea5;--sky1:#12073a;--sky2:#6a1b8f;--glow:rgba(139,255,90,.5)}
[data-brand=amd]{--acc:#ff5a4d;--acc2:#ff9d2e;--sun1:#fff07a;--sun2:#ff3b3b;--sky1:#260612;--sky2:#86173a;--glow:rgba(255,90,77,.55)}
[data-brand=intel]{--acc:#4db8ff;--acc2:#8a7bff;--sun1:#a6f5ff;--sun2:#4d6bff;--sky1:#06123a;--sky2:#1d3f9a;--glow:rgba(77,184,255,.55)}
*{box-sizing:border-box}
body{margin:0;background:radial-gradient(900px 420px at 50% -60px,color-mix(in srgb,var(--sky2) 45%,transparent),transparent),var(--bg);
  color:var(--tx);font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;font-size:15px;line-height:1.4;
  -webkit-font-smoothing:antialiased;padding:max(14px,env(safe-area-inset-top)) 14px max(24px,env(safe-area-inset-bottom))}
.wrap{max-width:1120px;margin:auto}
h2{font-size:15px;font-weight:600;margin:0 0 12px;letter-spacing:.01em}
small,.mut{color:var(--mut)} small{font-size:12px}
button,input{font:inherit;color:var(--tx);background:var(--s2);border:1px solid var(--line);border-radius:10px;padding:8px 14px;min-height:38px}
button{cursor:pointer;transition:background .15s,transform .1s,border-color .15s}
button:hover{background:rgba(255,255,255,.12)} button:active{transform:scale(.97)}
button:disabled{opacity:.5;cursor:wait}
button:focus-visible,input:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
.primary{background:var(--acc);color:#0a0914;border-color:transparent;font-weight:600}
.primary:hover{background:var(--acc)}
.danger{border-color:rgba(255,90,110,.45);color:#ffc2ca}
.x{min-height:30px;padding:2px 10px;margin-left:8px;color:var(--crit);border-color:transparent;background:transparent}
.x:hover{background:rgba(255,90,110,.15)}

/* ---------- retro banner ---------- */
.banner{position:relative;height:210px;border-radius:20px;overflow:hidden;isolation:isolate;
  background:linear-gradient(180deg,var(--sky1) 0%,var(--sky2) 100%);border:1px solid color-mix(in srgb,var(--acc) 35%,transparent);
  box-shadow:0 0 0 1px rgba(0,0,0,.4),0 0 34px -8px var(--glow)}
.stars{position:absolute;inset:0 0 40% 0;opacity:.8;
  background:radial-gradient(1.2px 1.2px at 12% 22%,#fff,transparent),radial-gradient(1px 1px at 28% 60%,#fff,transparent),
  radial-gradient(1.4px 1.4px at 46% 18%,#fff,transparent),radial-gradient(1px 1px at 63% 48%,#fff,transparent),
  radial-gradient(1.2px 1.2px at 78% 14%,#fff,transparent),radial-gradient(1px 1px at 90% 55%,#fff,transparent),
  radial-gradient(1px 1px at 36% 36%,#fff,transparent),radial-gradient(1px 1px at 8% 70%,#fff,transparent)}
.sun{position:absolute;right:6%;bottom:calc(40% - 30px);width:min(150px,40%);aspect-ratio:1;z-index:0;filter:drop-shadow(0 0 22px var(--glow))}
.floor{position:absolute;left:0;right:0;bottom:0;height:40%;overflow:hidden;perspective:240px;z-index:1;
  background:linear-gradient(180deg,color-mix(in srgb,var(--sky1) 70%,#000),#07060f);
  border-top:2px solid var(--acc);box-shadow:0 -1px 18px var(--glow),0 -1px 2px var(--acc)}
.grid{position:absolute;left:-60%;right:-60%;top:0;height:260%;transform-origin:50% 0;transform:rotateX(64deg);
  background-image:linear-gradient(var(--acc) 2px,transparent 2px),linear-gradient(90deg,var(--acc) 2px,transparent 2px);
  background-size:54px 54px;opacity:.6;-webkit-mask-image:linear-gradient(180deg,transparent 0,#000 35%);mask-image:linear-gradient(180deg,transparent 0,#000 35%)}
.scan{position:absolute;inset:0;z-index:3;pointer-events:none;mix-blend-mode:multiply;
  background:repeating-linear-gradient(0deg,rgba(0,0,0,.28) 0 1px,transparent 1px 3px)}
.bn-body{position:absolute;inset:0;z-index:2;padding:16px 20px}
.bn-main{position:absolute;left:20px;right:20px;bottom:calc(40% + 8px)}
.bn-top{display:flex;gap:8px;flex-wrap:wrap;align-items:center;font-size:12px;font-weight:700;letter-spacing:.14em;text-transform:uppercase}
.bn-top span{padding:3px 10px;border:1px solid var(--acc);color:var(--acc);border-radius:4px;text-shadow:0 0 8px var(--glow);background:rgba(0,0,0,.25)}
.bn-top .alt{border-color:var(--acc2);color:var(--acc2)}
#bnTitle{margin:0;font-family:Orbitron,"Arial Black",Impact,system-ui,sans-serif;font-weight:900;font-style:italic;
  text-transform:uppercase;letter-spacing:.015em;line-height:1;font-size:clamp(34px,9.5vw,72px);max-width:100%;
  background:linear-gradient(180deg,#fff 0 44%,var(--acc) 50%,var(--acc2) 100%);-webkit-background-clip:text;background-clip:text;color:transparent;
  filter:drop-shadow(0 0 16px var(--glow)) drop-shadow(0 3px 0 rgba(0,0,0,.55));transform:skewX(-6deg);transform-origin:0 100%;
  white-space:nowrap;padding:4px 10px 4px 0}
#bnTitle.long{font-size:clamp(26px,7vw,54px)} #bnTitle.xlong{font-size:clamp(20px,5.2vw,40px)}
.bn-sub{position:absolute;left:20px;bottom:12px;max-width:calc(100% - 40px);font-size:12px;letter-spacing:.16em;text-transform:uppercase;color:#fff;background:rgba(7,6,15,.72);padding:3px 10px;border-radius:4px;border:1px solid color-mix(in srgb,var(--acc) 40%,transparent)}

/* ---------- header chips ---------- */
.specs{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0 4px}
.chip{display:flex;flex-direction:column;background:var(--s1);border:1px solid var(--line);border-radius:12px;padding:7px 12px;min-width:0}
.chip small{font-size:11px} .chip b{font-weight:600;font-size:13px;overflow-wrap:anywhere}
.status{display:flex;align-items:center;gap:10px;margin:10px 2px 14px;color:var(--mut);font-size:13px}
.live{display:inline-flex;align-items:center;gap:6px;color:var(--ok)} .live::before{content:"";width:8px;height:8px;border-radius:50%;background:currentColor;animation:pulse 2s infinite}
.live.off{color:var(--crit)} .live.off::before{animation:none}
@keyframes pulse{50%{opacity:.35;transform:scale(.8)}}

/* ---------- alerts ---------- */
.alert{padding:12px 14px;border-radius:12px;margin-bottom:8px;font-weight:600;font-size:14px;border:1px solid}
.alert.warn{background:rgba(255,194,75,.12);border-color:rgba(255,194,75,.5);color:#ffe2a0}
.alert.crit{background:rgba(255,90,110,.16);border-color:rgba(255,90,110,.6);color:#ffd0d6;animation:blink 1.2s infinite}
@keyframes blink{50%{background:rgba(255,90,110,.3)}}

/* ---------- summary tiles ---------- */
.sum{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:12px}
.tile{background:var(--s1);border:1px solid var(--line);border-radius:16px;padding:12px 14px;overflow:hidden;min-width:0}
.t-h{display:flex;justify-content:space-between;align-items:center;gap:6px;font-size:13px;color:var(--mut)}
.pill{font-style:normal;font-size:11px;padding:2px 9px;border-radius:99px;background:color-mix(in srgb,var(--c,var(--ok)) 18%,transparent);color:var(--c,var(--ok));white-space:nowrap;transition:color .3s,background .3s}
.t-n{font-size:38px;font-weight:700;font-variant-numeric:tabular-nums;line-height:1.1;margin-top:6px}
.t-n u{text-decoration:none;font-size:18px;color:var(--mut);margin-left:2px}
.t-s{font-size:12px;color:var(--mut);min-height:17px;font-variant-numeric:tabular-nums}
.sp{display:block;width:100%;height:34px;margin-top:6px}
.sp path.l{fill:none;stroke:var(--c,var(--ok));stroke-width:1.8;stroke-linejoin:round;stroke-linecap:round;vector-effect:non-scaling-stroke}
.sp path.a{fill:var(--c,var(--ok));opacity:.14}

/* ---------- cards ---------- */
.cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));gap:12px}
.card{background:var(--s1);border:1px solid var(--line);border-radius:16px;padding:16px;min-width:0}
.card.wide{grid-column:1/-1}
.hd{display:flex;justify-content:space-between;align-items:baseline;gap:10px;margin-bottom:12px}
.hd h2{margin:0}
.kv{display:flex;justify-content:space-between;align-items:center;gap:10px;font-size:14px;padding:6px 0;border-top:1px solid var(--line)}
.kv:first-of-type{border-top:0} .kv>span:first-child{color:var(--mut)} .kv b{font-weight:600;font-variant-numeric:tabular-nums}
.bar{height:8px;background:rgba(255,255,255,.08);border-radius:99px;overflow:hidden;margin:6px 0}
.bar i{display:block;height:100%;width:0;border-radius:inherit;background:var(--c,var(--ok));transition:width .6s cubic-bezier(.2,.7,.2,1),background .4s}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:14px 0 10px}
.stat{background:rgba(0,0,0,.22);border:1px solid var(--line);border-radius:12px;padding:10px 12px;min-width:0}
.stat small{display:block} .stat b{display:block;font-size:22px;font-variant-numeric:tabular-nums;margin:2px 0}
.cores{display:grid;grid-template-columns:repeat(auto-fill,minmax(64px,1fr));gap:8px 10px;margin-top:12px}
.core small{display:flex;justify-content:space-between;font-size:11px;font-variant-numeric:tabular-nums}
.core .bar{height:6px;margin:3px 0 0}
.note{font-size:12px;color:var(--mut);margin-top:8px}
.net{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.net .stat b{font-size:20px}
.pin{display:flex;gap:8px} .pin input{flex:1;min-width:0}
.btns{display:grid;grid-template-columns:repeat(auto-fit,minmax(112px,1fr));gap:8px}
.ai-row{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;padding:8px 0;border-top:1px solid var(--line)}
.ai-row:first-of-type{border-top:0} .ai-row .b{display:flex;gap:6px}

#toast{position:fixed;left:50%;bottom:max(18px,env(safe-area-inset-bottom));transform:translate(-50%,20px);opacity:0;pointer-events:none;
  background:#1d1b2e;border:1px solid var(--acc);padding:10px 16px;border-radius:12px;max-width:90%;z-index:20;transition:opacity .25s,transform .25s}
#toast.show{opacity:1;transform:translate(-50%,0)}
dialog{background:#171528;color:var(--tx);border:1px solid var(--line);border-radius:16px;padding:20px;max-width:min(92vw,380px)}
dialog::backdrop{background:rgba(5,4,12,.7);backdrop-filter:blur(3px)}
dialog h3{margin:0 0 6px;font-size:17px} dialog p{margin:0 0 16px;color:var(--mut)}
dialog .r{display:flex;gap:8px;justify-content:flex-end}

@media(max-width:860px){.sum{grid-template-columns:repeat(2,1fr)}}
@media(max-width:520px){.banner{height:190px}.sun{width:92px;right:4%}.t-n{font-size:32px}.stats{gap:8px}.stat b{font-size:19px}.chip{flex:1 1 45%}}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
</style></head><body>
<div class="wrap">
<header class="banner" id="banner">
  <div class="stars"></div>
  <svg class="sun" viewBox="0 0 200 200" aria-hidden="true"><defs>
    <linearGradient id="sg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" style="stop-color:var(--sun1)"/><stop offset="1" style="stop-color:var(--sun2)"/></linearGradient>
    <mask id="sm"><rect width="200" height="200" fill="#fff"/><rect y="112" width="200" height="4" fill="#000"/><rect y="130" width="200" height="6" fill="#000"/>
      <rect y="149" width="200" height="8" fill="#000"/><rect y="168" width="200" height="11" fill="#000"/><rect y="188" width="200" height="14" fill="#000"/></mask></defs>
    <circle cx="100" cy="100" r="96" fill="url(#sg)" mask="url(#sm)"/></svg>
  <div class="floor"><div class="grid" id="grid"></div></div>
  <div class="scan"></div>
  <div class="bn-body">
    <div class="bn-top"><span id="bnKick">Graphics</span><span class="alt" id="bnArch" hidden></span><span class="alt" id="bnTag" hidden></span></div>
    <div class="bn-main"><h1 id="bnTitle">Detecting GPU</h1></div><div class="bn-sub" id="bnSub"></div>
  </div>
</header>

<div class="status"><span class="live" id="live">Live</span><span id="host">PC</span><span id="up"></span></div>
<div class="specs" id="specs"></div>
<div id="alerts" style="margin-top:10px"></div>

<section class="sum" aria-label="Summary">
  <div class="tile" id="tCpu"><div class="t-h"><span>Processor</span><i class="pill" id="pCpu">Idle</i></div>
    <div class="t-n"><b id="nCpu">&mdash;</b><u>%</u></div><div class="t-s" id="sCpu">&nbsp;</div>
    <svg class="sp" viewBox="0 0 120 34" preserveAspectRatio="none"><path class="a" id="aCpu"/><path class="l" id="lCpu"/></svg></div>
  <div class="tile" id="tGpu"><div class="t-h"><span>Graphics</span><i class="pill" id="pGpu">Idle</i></div>
    <div class="t-n"><b id="nGpu">&mdash;</b><u>%</u></div><div class="t-s" id="sGpu">&nbsp;</div>
    <svg class="sp" viewBox="0 0 120 34" preserveAspectRatio="none"><path class="a" id="aGpu"/><path class="l" id="lGpu"/></svg></div>
  <div class="tile" id="tRam"><div class="t-h"><span>Memory</span><i class="pill" id="pRam">Plenty free</i></div>
    <div class="t-n"><b id="nRam">&mdash;</b><u>%</u></div><div class="t-s" id="sRam">&nbsp;</div>
    <svg class="sp" viewBox="0 0 120 34" preserveAspectRatio="none"><path class="a" id="aRam"/><path class="l" id="lRam"/></svg></div>
  <div class="tile" id="tVram"><div class="t-h"><span>Video memory</span><i class="pill" id="pVram">Plenty free</i></div>
    <div class="t-n"><b id="nVram">&mdash;</b><u>%</u></div><div class="t-s" id="sVram">&nbsp;</div>
    <svg class="sp" viewBox="0 0 120 34" preserveAspectRatio="none"><path class="a" id="aVram"/><path class="l" id="lVram"/></svg></div>
</section>

<div class="cols">
  <section class="card wide" id="gpuCard">
    <div class="hd"><h2 id="gpuName">Graphics card</h2><small id="gpuSub"></small></div>
    <div class="kv"><span>Load</span><b id="gLoad">&mdash;</b></div><div class="bar" id="bLoad"><i></i></div>
    <div class="stats">
      <div class="stat"><small>Power</small><b id="gPow">&mdash;</b><small id="gPowS">&nbsp;</small></div>
      <div class="stat"><small>Core clock</small><b id="gClk">&mdash;</b><small id="gClkS">&nbsp;</small></div>
      <div class="stat"><small>Temperature</small><b id="gTmp">&mdash;</b><small id="gTmpS">&nbsp;</small></div>
    </div>
    <div class="kv"><span>Power vs limit</span><b id="gPowPct">&mdash;</b></div><div class="bar" id="bPow"><i></i></div>
    <div class="kv"><span>Video memory</span><b id="gVram">&mdash;</b></div><div class="bar" id="bVram"><i></i></div>
    <div class="kv"><span>Fan speed</span><b id="gFan">&mdash;</b></div>
    <div class="kv"><span>Memory clock</span><b id="gMclk">&mdash;</b></div>
    <div class="note" id="gpuNote" hidden></div>
  </section>

  <section class="card" id="cpuCard">
    <div class="hd"><h2 id="cpuName">Processor</h2><small id="cpuSub"></small></div>
    <div class="kv"><span>Load</span><b id="cLoad">&mdash;</b></div><div class="bar" id="bCpu"><i></i></div>
    <div class="kv"><span>Temperature</span><b id="cTmp">&mdash;</b></div>
    <div class="kv"><span>Package power</span><b id="cPow">&mdash;</b></div>
    <div class="note" id="cpuNote" hidden>Temperature and power need LibreHardwareMonitor. Run it as administrator and turn on Options &gt; Remote Web Server.</div>
    <div class="cores" id="cores"></div>
  </section>

  <section class="card">
    <div class="hd"><h2>Memory and drives</h2><small id="ramT"></small></div>
    <div class="kv"><span>Memory in use</span><b id="mPct">&mdash;</b></div><div class="bar" id="bRam"><i></i></div>
    <div id="disks"></div>
  </section>

  <section class="card">
    <div class="hd"><h2>Network</h2><small>right now</small></div>
    <div class="net"><div class="stat"><small>Download</small><b id="nDown">&mdash;</b><small>MB/s</small></div>
      <div class="stat"><small>Upload</small><b id="nUp">&mdash;</b><small>MB/s</small></div></div>
  </section>

  <section class="card">
    <div class="hd"><h2>Local AI (Ollama)</h2><small id="aiState"></small></div>
    <div id="ai"></div>
  </section>

  <section class="card">
    <div class="hd"><h2>Biggest memory users</h2><small id="killHint"></small></div>
    <div id="top"></div>
  </section>

  <section class="card">
    <div class="hd"><h2>Remote control</h2><small id="lockState">locked</small></div>
    <div id="locked"><div class="pin"><input id="pin" type="password" inputmode="numeric" placeholder="Control PIN" autocomplete="off" aria-label="Control PIN">
      <button class="primary" data-act="unlock">Unlock</button></div>
      <div class="note">The PIN is on the PC: tray icon, then Connect phone / PIN.</div></div>
    <div id="unlocked" hidden><div class="btns">
      <button data-act="power" data-arg="lock">Lock</button>
      <button data-act="power" data-arg="sleep">Sleep</button>
      <button data-act="power" data-arg="restart" class="danger">Restart</button>
      <button data-act="power" data-arg="shutdown" class="danger">Shut down</button>
      <button data-act="power" data-arg="cancel">Cancel shutdown</button></div>
      <div class="note">Restart and shut down wait 10 seconds. A sleeping PC can't be woken from here.</div></div>
  </section>
</div>
</div>
<div id="toast" role="status"></div>
<dialog id="dlg"><h3 id="dT"></h3><p id="dM"></p><div class="r"><button id="dNo">Cancel</button><button id="dOk" class="danger">Confirm</button></div></dialog>

<script>
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
const DASH = '—';
const lvl = (v, w, c) => v >= c ? 'ok-crit' : v >= w ? 'ok-warn' : 'ok';
const COL = {ok:'var(--ok)', warn:'var(--warn)', crit:'var(--crit)'};
const level = (v, w, c) => v >= c ? 'crit' : v >= w ? 'warn' : 'ok';
const loadWord = v => v < 8 ? 'Idle' : v < 35 ? 'Light' : v < 70 ? 'Busy' : 'Heavy';
const memWord = v => v < 60 ? 'Plenty free' : v < 85 ? 'Filling up' : 'Nearly full';
const tempWord = (t, w, c) => t >= c ? 'Too hot' : t >= w ? 'Hot' : t >= 60 ? 'Warm' : 'Cool';
const fmtUp = s => { const d=Math.floor(s/86400),h=Math.floor(s%86400/3600),m=Math.floor(s%3600/60);
  return 'On for '+(d?d+'d ':'')+h+'h '+m+'m'; };
let busy = false, unlocked = false, lastCrit = false, tt, lastBuild = '', gpuLoad = 0;

/* animated numbers */
const cur = {};
function num(id, to, d){
  const el = $(id); d = d || 0;
  if(to == null || isNaN(to)){ el.textContent = DASH; cur[id] = null; return; }
  const from = cur[id]; cur[id] = to;
  if(reduce || from == null || from === to){ el.textContent = to.toFixed(d); return; }
  const t0 = performance.now(), dur = 500;
  const step = t => { const k = Math.max(0, Math.min(1, (t-t0)/dur)), e = 1-Math.pow(1-k,3);
    el.textContent = (from+(to-from)*e).toFixed(d); if(k < 1 && cur[id] === to) requestAnimationFrame(step); };
  requestAnimationFrame(step);
}
const txt = (id, s) => { const e = $(id); if(e.textContent !== s) e.textContent = s; };
function bar(id, v, lv){ const b = $(id); b.style.setProperty('--c', COL[lv || 'ok']); b.firstElementChild.style.width = Math.max(0, Math.min(100, v||0)) + '%'; }
function tint(id, lv){ $(id).style.setProperty('--c', COL[lv]); }

/* sparklines */
const hist = {Cpu:[], Gpu:[], Ram:[], Vram:[]};
function spark(k, v){
  const h = hist[k]; if(v != null) h.push(v); if(h.length > 60) h.shift();
  if(h.length < 2) return;
  const n = h.length, pts = h.map((y,i) => [i/(59)*120 + (60-n)/59*120, 32 - Math.max(0,Math.min(100,y))/100*30]);
  const line = 'M' + pts.map(p => p[0].toFixed(1)+' '+p[1].toFixed(1)).join(' L');
  $('l'+k).setAttribute('d', line);
  $('a'+k).setAttribute('d', line + ' L'+pts[n-1][0].toFixed(1)+' 34 L'+pts[0][0].toFixed(1)+' 34 Z');
}

/* toast + dialog */
function toast(m){ const t = $('toast'); t.textContent = m; t.classList.add('show'); clearTimeout(tt); tt = setTimeout(() => t.classList.remove('show'), 4000); }
function ask(title, msg, ok, danger){
  return new Promise(res => { const d = $('dlg'); $('dT').textContent = title; $('dM').textContent = msg;
    const b = $('dOk'); b.textContent = ok || 'Confirm'; b.className = danger === false ? 'primary' : 'danger';
    busy = true; if(!d.open) d.showModal();
    const done = v => { busy = false; if(d.open) d.close(); res(v); };
    b.onclick = () => done(true); $('dNo').onclick = () => done(false); d.oncancel = () => done(false); });
}
async function post(path, body){
  try{ const r = await fetch(path,{method:'POST',headers:{'X-PCM':'1','Content-Type':'application/json'},body:JSON.stringify(body||{})});
    return await r.json(); }catch(e){ return {ok:false,msg:'Request failed'}; }
}

/* banner */
function renderBanner(b){
  const key = JSON.stringify(b); if(key === lastBuild) return; lastBuild = key;
  const g = b.gpu || {};
  document.documentElement.dataset.brand = g.brand || 'generic';
  const t = $('bnTitle'); t.textContent = g.model || 'Unknown GPU';
  t.className = t.textContent.length > 19 ? 'xlong' : t.textContent.length > 12 ? 'long' : '';
  txt('bnKick', [g.vendor, g.family].filter(Boolean).join(' ') || 'Graphics');
  const a = $('bnArch'); a.hidden = !g.arch; a.textContent = g.arch || '';
  const tg = $('bnTag'); tg.hidden = !g.tag; tg.textContent = g.tag || '';
  txt('bnSub', [b.vram_gb ? b.vram_gb + ' GB video memory' : '', b.host].filter(Boolean).join('   ·   '));
  const chips = [['Processor', b.cpu ? b.cpu + (b.cores ? ' ('+b.cores+' cores, '+b.threads+' threads)' : '') : ''],
    ['Memory', b.ram_gb ? b.ram_gb + ' GB' + (b.ram_type ? ' ' + b.ram_type : '') : ''],
    ['Motherboard', b.board], ['System', b.os]].filter(c => c[1]);
  $('specs').innerHTML = chips.map(c => '<div class="chip"><small>'+c[0]+'</small><b>'+esc(c[1])+'</b></div>').join('');
  txt('gpuName', g.raw ? g.raw.replace(/\((R|TM)\)/gi,'') : 'Graphics card');
  txt('cpuName', b.cpu || 'Processor');
}

/* moving grid: speed follows GPU load */
let gridY = 0, spd = 12, last = performance.now();
(function loop(t){
  const dt = Math.min(0.1, (t - last)/1000); last = t;
  const target = reduce ? 0 : 10 + gpuLoad*0.9; spd += (target - spd)*Math.min(1, dt*2);
  gridY = (gridY + spd*dt) % 54; $('grid').style.backgroundPosition = '0 '+gridY.toFixed(1)+'px';
  requestAnimationFrame(loop);
})(performance.now());

function setLock(left){
  const u = left > 0; unlocked = u;
  $('locked').hidden = u; $('unlocked').hidden = !u;
  txt('lockState', u ? 'unlocked, '+Math.ceil(left/60)+' min left' : 'locked');
  txt('killHint', u ? 'tap ✕ to end an app' : '');
}
function renderAI(a){
  txt('aiState', a.up ? 'running' : 'not running');
  if(!a.up){ $('ai').innerHTML = '<div class="note" style="margin:0 0 10px">Ollama runs AI models on your graphics card.</div><button class="primary" data-act="ai" data-arg="start">Start Ollama</button>'; return; }
  const loaded = {}; (a.loaded||[]).forEach(m => loaded[m.name] = m.vram);
  let h = (a.installed||[]).length ? '' : '<div class="note" style="margin:0">No models yet. Install one with: ollama pull &lt;model&gt;</div>';
  (a.installed||[]).forEach(n => { const on = n in loaded;
    h += '<div class="ai-row"><span>'+esc(n)+(on ? ' <small>using '+loaded[n].toFixed(1)+' GB</small>' : '')+'</span><span class="b">'
      + '<button data-act="ai" data-arg="'+(on?'unload':'load')+'" data-model="'+esc(n)+'">'+(on?'Unload':'Load')+'</button>'
      + '<button data-act="ai" data-arg="bench" data-model="'+esc(n)+'">Speed test</button></span></div>'; });
  if(a.last && a.last.tps) h += '<div class="note">Last test: '+esc(a.last.model)+', '+a.last.tps+' tokens per second ('+Math.round(Date.now()/1000-a.last.t)+'s ago)</div>';
  h += '<div style="margin-top:10px"><button class="danger" data-act="ai" data-arg="stop">Stop Ollama</button></div>';
  $('ai').innerHTML = h;
}

async function tick(){
  if(busy) return;
  try{
    const s = await (await fetch('/stats')).json();
    $('live').className = 'live'; txt('live', 'Live');
    txt('host', s.host); txt('up', fmtUp(s.uptime));
    if(s.build) renderBanner(s.build);
    const B = s.build || {};

    /* CPU */
    const cl = level(s.cpu, 70, 90);
    num('nCpu', s.cpu); txt('pCpu', loadWord(s.cpu)); tint('tCpu', cl); spark('Cpu', s.cpu);
    txt('sCpu', [s.cpu_temp != null ? s.cpu_temp.toFixed(0)+' °C' : '', s.cpu_power != null ? s.cpu_power.toFixed(0)+' W' : ''].filter(Boolean).join('  ·  ') || ' ');
    txt('cLoad', s.cpu.toFixed(0)+'%'); bar('bCpu', s.cpu, cl);
    txt('cTmp', s.cpu_temp != null ? s.cpu_temp.toFixed(0)+' °C' + ' · ' + tempWord(s.cpu_temp, 85, 92) : 'not available');
    txt('cPow', s.cpu_power != null ? s.cpu_power.toFixed(0)+' W' : 'not available');
    $('cpuNote').hidden = s.cpu_temp != null;
    txt('cpuSub', B.cores ? B.cores+' cores, '+B.threads+' threads' : '');
    $('cores').innerHTML = s.cores.map((c,i) => '<div class="core"><small><span>Core '+i+'</span><span>'+c.toFixed(0)+'%</span></small><div class="bar" style="--c:'+COL[level(c,70,90)]+'"><i style="width:'+c+'%"></i></div></div>').join('');

    /* GPU */
    const g = s.gpu;
    if(g){
      const gl = level(g.load||0, 70, 95);
      gpuLoad = g.load || 0;
      num('nGpu', g.load); txt('pGpu', g.load != null ? loadWord(g.load) : DASH); tint('tGpu', gl); spark('Gpu', g.load);
      txt('sGpu', [g.power != null ? g.power.toFixed(0)+' W' : '', g.clock != null ? g.clock+' MHz' : ''].filter(Boolean).join('  ·  ') || ' ');
      txt('gLoad', g.load != null ? g.load+'%' : DASH); bar('bLoad', g.load, gl);
      txt('gPow', g.power != null ? g.power.toFixed(0)+' W' : DASH);
      txt('gPowS', (g.power_limit ? 'limit '+g.power_limit.toFixed(0)+' W' : 'limit unknown')+'  ·  peak '+(g.peak_power||0).toFixed(0)+' W');
      const pp = g.power != null && g.power_limit ? g.power/g.power_limit*100 : null;
      txt('gPowPct', pp != null ? pp.toFixed(0)+'% of limit' : DASH); bar('bPow', pp, level(pp||0, 90, 98));
      txt('gClk', g.clock != null ? g.clock+' MHz' : DASH); txt('gClkS', g.clock_max ? 'max '+g.clock_max+' MHz' : ' ');
      txt('gTmp', g.temp != null ? g.temp+' °C' : DASH);
      txt('gTmpS', g.temp != null ? tempWord(g.temp, 80, 88)+'  ·  peak '+g.peak_temp+' °C' : ' ');
      const vp = g.vram_total ? g.vram_used/g.vram_total*100 : null, vgb = B.vram_gb || (g.vram_total ? Math.round(g.vram_total) : 0);
      txt('gVram', vp != null ? g.vram_used.toFixed(1)+' of '+vgb+' GB' : DASH); bar('bVram', vp, level(vp||0, 85, 95));
      num('nVram', vp); txt('pVram', vp != null ? memWord(vp) : DASH); tint('tVram', level(vp||0, 85, 95)); spark('Vram', vp);
      txt('sVram', vp != null ? g.vram_used.toFixed(1)+' of '+vgb+' GB' : ' ');
      txt('gFan', g.fan != null ? g.fan+'%' : DASH); txt('gMclk', g.mem_clock != null ? g.mem_clock+' MHz' : DASH);
      txt('gpuSub', g.source === 'lhm' ? 'via LibreHardwareMonitor' : '');
      $('gpuNote').hidden = true;
    } else {
      gpuLoad = 0; ['nGpu','nVram'].forEach(i => num(i, null)); txt('pGpu', DASH); txt('pVram', DASH);
      const n = $('gpuNote'); n.hidden = false;
      n.textContent = 'No live graphics data yet. NVIDIA cards need the nvidia-ml-py package. AMD and Intel cards need LibreHardwareMonitor running with its Remote Web Server on.';
    }

    /* memory + drives */
    const rt = B.ram_gb || Math.round(s.ram_total), rl = level(s.ram, 90, 97);
    num('nRam', s.ram); txt('pRam', memWord(s.ram)); tint('tRam', rl); spark('Ram', s.ram);
    txt('sRam', s.ram_used.toFixed(1)+' of '+rt+' GB');
    txt('mPct', s.ram.toFixed(0)+'%  ·  '+s.ram_used.toFixed(1)+' of '+rt+' GB'); bar('bRam', s.ram, rl);
    $('disks').innerHTML = s.disks.map(d => '<div class="kv"><span>'+esc(d.mount)+'</span><b>'+d.used.toFixed(0)+' of '+d.total.toFixed(0)+' GB</b></div><div class="bar" style="--c:'+COL[level(d.pct,85,95)]+'"><i style="width:'+d.pct+'%"></i></div>').join('');

    /* network */
    num('nDown', s.down, 2); num('nUp', s.up, 2);

    renderAI(s.ai);
    $('top').innerHTML = s.top.map(p => '<div class="kv"><span>'+esc(p.name)+' <small>#'+p.pid+'</small></span><span><b>'+p.mem+'%</b>'
      + '<button class="x" data-act="kill" data-pid="'+p.pid+'" data-name="'+esc(p.name)+'" aria-label="End '+esc(p.name)+'">✕</button></span></div>').join('');
    setLock(s.unlock_left);

    $('alerts').innerHTML = s.alerts.map(a => '<div class="alert '+a.level+'">⚠ '+esc(a.msg)+'</div>').join('');
    const crit = s.alerts.some(a => a.level === 'crit');
    document.title = s.alerts.length ? '⚠ PC Monitor' : 'PC Monitor';
    if(crit && !lastCrit && navigator.vibrate) navigator.vibrate([300,150,300,150,300]);
    lastCrit = crit;
  }catch(e){ $('live').className = 'live off'; txt('live', 'Offline'); }
}

document.addEventListener('click', async e => {
  const b = e.target.closest('[data-act]'); if(!b) return;
  const act = b.dataset.act, arg = b.dataset.arg;
  if(act === 'unlock'){ const r = await post('/unlock', {pin: $('pin').value}); $('pin').value = ''; toast(r.msg); return tick(); }
  if(act === 'power'){
    if(['restart','shutdown','sleep'].includes(arg) && !(await ask(arg[0].toUpperCase()+arg.slice(1)+' the PC?', 'This runs on your PC right away.', arg[0].toUpperCase()+arg.slice(1)))) return;
    const r = await post('/power', {action: arg}); toast(r.msg); return tick(); }
  if(act === 'kill'){
    if(!unlocked) return toast('Unlock remote control first (PIN) to end apps');
    if(!(await ask('End '+b.dataset.name+'?', 'Unsaved work in it will be lost.', 'End app'))) return;
    const r = await post('/kill', {pid: +b.dataset.pid, name: b.dataset.name}); toast(r.msg); return tick(); }
  if(act === 'ai'){
    if(arg === 'stop' && !(await ask('Stop Ollama?', 'All loaded models will be unloaded.', 'Stop Ollama'))) return;
    busy = true; b.disabled = true; toast(arg === 'bench' ? 'Testing speed, this can take a minute...' : 'Working...');
    const r = await post('/ai/'+arg, {model: b.dataset.model}); busy = false; toast(r.msg); return tick(); }
});
$('pin').addEventListener('keydown', e => { if(e.key === 'Enter') document.querySelector('[data-act=unlock]').click(); });
tick(); setInterval(tick, 2000);
</script></body></html>
"""

MANIFEST = {"name": "PC Monitor", "short_name": "PC Monitor", "start_url": "/", "display": "standalone",
            "background_color": "#0a0914", "theme_color": "#0a0914",
            "icons": [{"src": "/icon.svg", "sizes": "any", "type": "image/svg+xml"}]}
ICON_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="14" fill="#0f1115"/>'
            '<circle cx="32" cy="32" r="24" fill="#4ade80"/><rect x="18" y="36" width="6" height="12" fill="#0f1115"/>'
            '<rect x="29" y="26" width="6" height="22" fill="#0f1115"/><rect x="40" y="16" width="6" height="32" fill="#0f1115"/></svg>')


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def tailscale_ip():
    try:
        net = ipaddress.ip_network("100.64.0.0/10")
        for addrs in psutil.net_if_addrs().values():
            for a in addrs:
                if a.family == socket.AF_INET and ipaddress.ip_address(a.address) in net:
                    return a.address
    except Exception:
        pass
    return None


def phone_url(ip=None):
    return f"http://{ip or local_ip()}:{PORT}/?key={CFG['key']}"


def qr_svg(url):
    try:
        import qrcode
        import qrcode.image.svg
        buf = io.BytesIO()
        qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage).save(buf)
        svg = buf.getvalue().decode()
        return svg[svg.index("<svg"):]
    except Exception:
        return "<p style='color:#333'>QR library missing. Type the address below instead.</p>"


def connect_page():
    def block(title, url):
        return (f"<h3>{title}</h3><div style='background:#fff;display:inline-block;padding:12px;border-radius:12px'>"
                f"<div class='qr'>{qr_svg(url)}</div></div><p class='mut' style='word-break:break-all'>{url}</p>")
    ts = tailscale_ip()
    away = block("Away from home (Tailscale)", phone_url(ts)) if ts else (
        "<h3>Away from home</h3><p class='mut'>Install Tailscale on this PC and your phone, sign in to the same account, "
        "then reopen this page. A second QR code will appear here.</p>")
    return f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Connect phone</title><style>
body{{font-family:system-ui;background:#0a0914;color:#eee;text-align:center;padding:24px}}
.qr{{width:240px;height:240px}} .qr svg{{width:100%;height:100%}} .mut{{color:#9aa0aa}}
.card{{background:rgba(255,255,255,.05);border:1px solid rgba(255,255,255,.09);border-radius:14px;padding:16px;max-width:520px;margin:14px auto}}
input,button{{font:inherit;padding:8px 12px;border-radius:8px;border:1px solid #3a3f4b;background:#2a2e38;color:#eee}}
.pin{{font-size:34px;letter-spacing:6px;font-weight:700}}</style>
<h2>Connect your phone</h2>
<div class="card">{block("On your Wi-Fi", phone_url())}<p class="mut">Scan once per phone. Then Chrome menu > Add to Home screen.</p></div>
<div class="card">{away}</div>
<div class="card"><h3>Control PIN</h3><div class="pin">{CFG['pin']}</div>
<p class="mut">Type this on your phone to unlock lock/sleep/restart/shutdown and ending processes.</p>
<input id="np" inputmode="numeric" placeholder="New PIN (4-12 digits)"> <button onclick="setpin()">Change</button>
<p id="m" class="mut"></p></div>
<script>async function setpin(){{const r=await fetch('/setpin',{{method:'POST',headers:{{'X-PCM':'1','Content-Type':'application/json'}},
body:JSON.stringify({{pin:document.getElementById('np').value}})}});const j=await r.json();document.getElementById('m').textContent=j.msg;if(j.ok)setTimeout(()=>location.reload(),800);}}</script>""".encode()


class Handler(BaseHTTPRequestHandler):
    def _local(self):
        return self.client_address[0] in ("127.0.0.1", "::1")

    def _cookie(self, name):
        c = SimpleCookie(self.headers.get("Cookie", ""))
        return c[name].value if name in c else None

    def _authed(self):
        if self._local():
            return True
        k = self._cookie("pcm")
        return bool(k) and secrets.compare_digest(k.encode(), CFG["key"].encode())

    def _unlock_left(self):
        tok = self._cookie("pcu")
        return max(0, int(UNLOCK.get(tok, 0) - time.time())) if tok else 0

    def _send(self, body, ctype="text/html; charset=utf-8", code=200, headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200, headers=None):
        self._send(json.dumps(obj).encode(), "application/json", code, headers)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        if u.path == "/manifest.json":
            return self._send(json.dumps(MANIFEST).encode(), "application/manifest+json")
        if u.path == "/icon.svg":
            return self._send(ICON_SVG.encode(), "image/svg+xml")
        if "key" in q and secrets.compare_digest(q["key"][0].encode(), CFG["key"].encode()):
            return self._send(b"", code=302, headers={
                "Location": "/",
                "Set-Cookie": f"pcm={CFG['key']}; Max-Age=31536000; Path=/; HttpOnly; SameSite=Lax"})
        if not self._authed():
            return self._send(b"<h3>Not paired.</h3><p>On the PC, right-click the PC Monitor tray icon and choose "
                              b"'Connect phone / PIN', then scan the QR code.</p>", code=401)
        if u.path == "/stats":
            s = get_stats()
            s["unlock_left"] = self._unlock_left()
            return self._json(s)
        if u.path == "/connect" and self._local():
            return self._send(connect_page())
        self._send(PAGE.encode())

    def do_POST(self):
        if not self._authed():
            return self._json({"ok": False, "msg": "Not paired"}, 401)
        if self.headers.get("X-PCM") != "1":
            return self._json({"ok": False, "msg": "Bad request"}, 400)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(min(n, 4096)) or b"{}")
        except Exception:
            return self._json({"ok": False, "msg": "Bad request"}, 400)
        path = urllib.parse.urlparse(self.path).path
        try:
            if path == "/unlock":
                res = check_pin(body.get("pin", ""))
                if res is None:
                    return self._json({"ok": False, "msg": "Too many wrong PINs. Wait a minute"}, 429)
                if not res:
                    return self._json({"ok": False, "msg": "Wrong PIN"}, 403)
                now = time.time()
                for t in [t for t, e in UNLOCK.items() if e < now]:
                    del UNLOCK[t]
                tok = secrets.token_urlsafe(16)
                UNLOCK[tok] = now + UNLOCK_SECONDS
                return self._json({"ok": True, "msg": "Unlocked"}, headers={
                    "Set-Cookie": f"pcu={tok}; Max-Age={UNLOCK_SECONDS}; Path=/; HttpOnly; SameSite=Strict"})
            if path == "/setpin":
                pin = str(body.get("pin", ""))
                if not self._local():
                    return self._json({"ok": False, "msg": "Change the PIN from the PC"}, 403)
                if not (pin.isdigit() and 4 <= len(pin) <= 12):
                    return self._json({"ok": False, "msg": "PIN must be 4-12 digits"}, 400)
                CFG["pin"] = pin
                save_cfg()
                UNLOCK.clear()
                return self._json({"ok": True, "msg": "PIN changed"})
            if path in ("/power", "/kill"):
                if not self._unlock_left():
                    return self._json({"ok": False, "msg": "Locked. Enter the control PIN first"}, 403)
                if path == "/power":
                    act = body.get("action")
                    if act not in POWER:
                        return self._json({"ok": False, "msg": "Unknown action"}, 400)
                    subprocess.Popen(POWER[act], creationflags=NOWIN)
                    return self._json({"ok": True, "msg": {"cancel": "Shutdown cancelled"}.get(act, f"{act.capitalize()} sent")})
                ok, msg = kill_process(int(body.get("pid", 0)), str(body.get("name", "")))
                return self._json({"ok": ok, "msg": msg})
            if path.startswith("/ai/"):
                ok, msg = ai_action(path[4:], str(body.get("model", "")))
                return self._json({"ok": ok, "msg": msg})
        except Exception as e:
            return self._json({"ok": False, "msg": f"Error: {str(e)[:150]}"}, 500)
        self._json({"ok": False, "msg": "Not found"}, 404)

    def log_message(self, *a):
        pass




# ---------------- Windows autostart + tray ----------------
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def autostart_enabled():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP)
        return True
    except Exception:
        return False


def set_autostart(on):
    import winreg
    cmd = f'"{sys.executable}"' if getattr(sys, "frozen", False) else \
        f'"{sys.executable}" "{os.path.abspath(__file__)}"'
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, APP, 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(k, APP)
            except FileNotFoundError:
                pass


def run_tray():
    import pystray
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (64, 64), (15, 17, 21))
    d = ImageDraw.Draw(img)
    d.ellipse((6, 6, 58, 58), fill=(74, 222, 128))
    d.rectangle((18, 36, 24, 48), fill=(15, 17, 21))
    d.rectangle((29, 26, 35, 48), fill=(15, 17, 21))
    d.rectangle((40, 16, 46, 48), fill=(15, 17, 21))

    def open_dash(icon, item):
        webbrowser.open(f"http://localhost:{PORT}/")

    def open_connect(icon, item):
        webbrowser.open(f"http://localhost:{PORT}/connect")

    def toggle_auto(icon, item):
        set_autostart(not autostart_enabled())

    menu = pystray.Menu(
        pystray.MenuItem("Open dashboard", open_dash, default=True),
        pystray.MenuItem("Connect phone / PIN", open_connect),
        pystray.MenuItem("Start with Windows", toggle_auto, checked=lambda item: autostart_enabled()),
        pystray.MenuItem("Quit", lambda icon, item: icon.stop()),
    )
    pystray.Icon(APP, img, "PC Monitor", menu).run()


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # on Windows, True lets two programs share one port
    daemon_threads = True


def main():
    threading.Thread(target=_cpu_sampler, daemon=True).start()
    threading.Thread(target=detect_build, daemon=True).start()
    try:
        server = Server(("0.0.0.0", PORT), Handler)
    except OSError:
        log(f"Port {PORT} is already in use (is PC Monitor already running?)")
        return
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log(f"PC Monitor running. Phone link: {phone_url()}")
    if CFG.get("first_run"):
        webbrowser.open(f"http://localhost:{PORT}/connect")
    try:
        run_tray()
    except ImportError:
        log("Tray libraries missing (pip install pystray pillow). Running without tray. Ctrl+C to stop.")
        while True:
            time.sleep(3600)


if __name__ == "__main__":
    main()
