"""资源监控看门狗（AI 接入测试兜底）。

周期采样内存 / CPU / GPU 显存 / 关键进程；任一指标**连续多次**越过阈值，
判定为"持续过高"，写入日志与触发标记，清理本轮测试进程后退出。

设计原则：
    - 只清理本轮测试相关的 python 进程（命令行关键字匹配），
      不杀 ollama 主服务、游戏、浏览器等用户进程；
    - 采集失败不崩，跳过对应判定项；
    - 触发后写 ``logs/watchdog_tripped.flag``，供主流程读取是否已被保护停机。

用法：
    python tools/watchdog.py                 # 常驻监控
    python tools/watchdog.py --once          # 只采一次并打印基线
    python tools/watchdog.py --interval 5 --consecutive 3
"""
import argparse
import ctypes
import ctypes.wintypes
import datetime
import json
import os
import subprocess
import sys
import time

# 工程根目录（tools/ 的上一级）
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_DIR = os.path.join(ROOT, "logs")
LOG_PATH = os.path.join(LOG_DIR, "watchdog.log")
FLAG_PATH = os.path.join(LOG_DIR, "watchdog_tripped.flag")
METRICS_PATH = os.path.join(LOG_DIR, "watchdog_metrics.jsonl")

# 触发时允许清理的测试进程命令行关键字（小写匹配）
KILL_CLI_KEYWORDS = [
    "test_ai_agent",
    "ai/agent_loop",
    "ai\\agent_loop",
    "watchdog.py",
]

try:
    import psutil
    _HAS_PSUTIL = True
except ImportError:
    _HAS_PSUTIL = False


# ---------------------------------------------------------------- 采集

def _mem_via_ctypes():
    """psutil 缺失时的内存兜底（GlobalMemoryStatusEx）。"""
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.wintypes.DWORD),
            ("dwMemoryLoad", ctypes.wintypes.DWORD),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]
    stat = MEMORYSTATUSEX()
    stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
    return {
        "percent": float(stat.dwMemoryLoad),
        "avail_gb": round(stat.ullAvailPhys / 1e9, 2),
        "total_gb": round(stat.ullTotalPhys / 1e9, 2),
    }


def mem_info():
    if _HAS_PSUTIL:
        m = psutil.virtual_memory()
        return {
            "percent": round(m.percent, 1),
            "avail_gb": round(m.available / 1e9, 2),
            "total_gb": round(m.total / 1e9, 2),
        }
    return _mem_via_ctypes()


def cpu_info():
    if not _HAS_PSUTIL:
        return {"percent": None}
    return {"percent": round(psutil.cpu_percent(interval=0.5), 1)}


def gpu_info():
    """解析 nvidia-smi；不可用返回 None。"""
    try:
        out = subprocess.run(
            ["nvidia-smi",
             "--query-gpu=memory.total,memory.used,memory.free,utilization.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10, check=False)
        line = out.stdout.strip().splitlines()[0]
        total, used, free, util = [x.strip() for x in line.split(",")[:4]]
        total, used, free, util = int(total), int(used), int(free), int(util)
        return {
            "total_mib": total,
            "used_mib": used,
            "free_mib": free,
            "used_percent": round(used / total * 100, 1) if total else None,
            "util_percent": util,
        }
    except Exception:
        return None


def top_processes(n=8):
    """RSS 占用前 N 的进程（psutil 可用时）。"""
    if not _HAS_PSUTIL:
        return []
    rows = []
    for p in psutil.process_iter(["name", "memory_info", "cmdline"]):
        try:
            rss = p.info["memory_info"].rss if p.info["memory_info"] else 0
            cmd = " ".join(p.info["cmdline"] or [])
            rows.append((rss, p.info["name"] or "?", cmd[:120]))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    rows.sort(reverse=True)
    return [{"rss_mb": round(r / 1e6, 1), "name": name, "cmd": cmd}
            for r, name, cmd in rows[:n]]


# ---------------------------------------------------------------- 判定

def evaluate(sample, args):
    """返回 (是否触发, 触发原因列表)。"""
    reasons = []
    mem = sample["mem"]
    if mem["percent"] >= args.mem_percent:
        reasons.append(f"内存占用 {mem['percent']}% ≥ {args.mem_percent}%")
    if mem["avail_gb"] < args.mem_avail_gb:
        reasons.append(f"可用内存 {mem['avail_gb']}GB < {args.mem_avail_gb}GB")

    cpu = sample["cpu"]
    if cpu.get("percent") is not None and cpu["percent"] >= args.cpu_percent:
        reasons.append(f"CPU 占用 {cpu['percent']}% ≥ {args.cpu_percent}%")

    gpu = sample["gpu"]
    if gpu:
        if gpu["used_percent"] is not None and gpu["used_percent"] >= args.gpu_percent:
            reasons.append(f"显存占用 {gpu['used_percent']}% ≥ {args.gpu_percent}%")
        if gpu["free_mib"] < args.gpu_free_mib:
            reasons.append(f"显存空闲 {gpu['free_mib']}MiB < {args.gpu_free_mib}MiB")
    return (len(reasons) > 0, reasons)


# ---------------------------------------------------------------- 保护动作

def cleanup_test_processes():
    """清理本轮测试 python 进程；返回被清理的进程名列表。

    跳过看门狗自身 PID，避免触发时先杀掉自己导致标记文件写不出去。
    """
    killed = []
    if not _HAS_PSUTIL:
        return killed
    self_pid = os.getpid()
    for p in psutil.process_iter(["name", "cmdline", "pid"]):
        try:
            if p.info["pid"] == self_pid:
                continue
            name = (p.info["name"] or "").lower()
            cmd = " ".join(p.info["cmdline"] or []).lower()
            if "python" not in name:
                continue
            if any(k in cmd for k in KILL_CLI_KEYWORDS):
                p.terminate()
                killed.append(f"{p.info['pid']}:{p.info['name']}")
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return killed


def write_log(line):
    os.makedirs(LOG_DIR, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(f"[{stamp}] {line}\n")
    print(line, flush=True)


def trip(reasons, sample):
    write_log("!!! 触发保护停机：" + "；".join(reasons))
    write_log("    指标快照: " + json.dumps(sample, ensure_ascii=False))
    killed = cleanup_test_processes()
    write_log("    已清理测试进程: " + (", ".join(killed) if killed else "无匹配进程"))
    with open(FLAG_PATH, "w", encoding="utf-8") as f:
        f.write(datetime.datetime.now().isoformat() + "\n")
        f.write("\n".join(reasons) + "\n")
    write_log("    看门狗退出，等待用户睡醒后复查。")


def collect_sample():
    return {
        "ts": datetime.datetime.now().isoformat(timespec="seconds"),
        "mem": mem_info(),
        "cpu": cpu_info(),
        "gpu": gpu_info(),
        "top": top_processes(),
    }


def append_metrics(sample):
    """每周期追加一行精简指标（趋势复盘用；不含 top 进程明细）。"""
    os.makedirs(LOG_DIR, exist_ok=True)
    row = {"ts": sample["ts"], "mem": sample["mem"],
           "cpu": sample["cpu"], "gpu": sample["gpu"]}
    with open(METRICS_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def main():
    ap = argparse.ArgumentParser(description="资源监控看门狗")
    ap.add_argument("--once", action="store_true", help="只采一次")
    ap.add_argument("--interval", type=float, default=5.0, help="采样间隔秒")
    ap.add_argument("--consecutive", type=int, default=3, help="连续触发次数")
    ap.add_argument("--mem-percent", type=float, default=90.0)
    ap.add_argument("--mem-avail-gb", type=float, default=1.0)
    ap.add_argument("--cpu-percent", type=float, default=95.0)
    ap.add_argument("--gpu-percent", type=float, default=95.0)
    ap.add_argument("--gpu-free-mib", type=int, default=300)
    args = ap.parse_args()

    if os.path.exists(FLAG_PATH):
        os.remove(FLAG_PATH)

    sample = collect_sample()
    write_log("看门狗启动；基线: " + json.dumps(sample, ensure_ascii=False))

    if args.once:
        print(json.dumps(sample, ensure_ascii=False, indent=2))
        return

    streak = 0
    while True:
        time.sleep(args.interval)
        sample = collect_sample()
        append_metrics(sample)
        hot, reasons = evaluate(sample, args)
        if hot:
            streak += 1
            write_log(f"第 {streak}/{args.consecutive} 次越界: " + "；".join(reasons))
            if streak >= args.consecutive:
                trip(reasons, sample)
                return
        else:
            if streak:
                write_log("指标回落，连续计数清零。")
            streak = 0


if __name__ == "__main__":
    main()
