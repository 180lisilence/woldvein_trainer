"""
woldvein Trainer v0.5.0 — 自身完整性哈希校验

职责：
    对关键文件（主程序、DLL、核心脚本/资源）计算 SHA-256，生成清单并
    在启动/诊断时比对，发现文件被篡改、替换或损坏时给出明确条目。

设计：
    - 纯标准库 hashlib，不依赖第三方；
    - 清单为 JSON：{相对或绝对路径: sha256}；
    - 校验逐项隔离：单个文件读不到只标记该项失败，不中断整体；
    - 不做加壳/反调试/反 dump（已明确不在本工程范围）。

使用方式：
    from src.integrity import hash_files, save_manifest, verify_manifest
    hashes = hash_files(["app.exe", "woldvein_trainer.dll"])
    save_manifest(hashes, "integrity.json")
    report = verify_manifest(load_manifest("integrity.json"))
"""
import hashlib
import json
import os

from .atomic_file import atomic_write_json
from .logger import log, log_error, log_warning

_CHUNK = 65536


def sha256_file(path):
    """计算单个文件的 SHA-256 十六进制摘要。读不到抛 OSError。"""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(_CHUNK)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def hash_files(paths):
    """批量计算文件哈希。返回 {path: hash}；失败条目值为 None 并记录日志。"""
    result = {}
    for path in paths:
        try:
            result[path] = sha256_file(path)
        except OSError as e:
            result[path] = None
            log_error(f"[完整性] 读取失败 {path}: {e}")
    return result


def save_manifest(manifest, path):
    """把哈希清单原子写入 JSON。"""
    atomic_write_json(path, manifest)
    return path


def load_manifest(path):
    """读取哈希清单；文件不存在或损坏返回空字典。"""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError) as e:
        log_warning(f"[完整性] 清单损坏 {path}: {e}")
        return {}


def verify_file(path, expected_hash):
    """校验单个文件。返回 (ok: bool, detail: dict)。"""
    try:
        actual = sha256_file(path)
    except OSError as e:
        return False, {"ok": False, "hash": None, "error": str(e)}
    ok = actual == expected_hash
    return ok, {"ok": ok, "hash": actual, "expected": expected_hash}


def verify_manifest(manifest, root=None):
    """按清单逐项校验。

    manifest: {路径: 期望哈希}；root 不为空时相对路径拼到 root 下。
    返回 {路径: {"ok": bool, "hash":..., "expected":..., "error":...}}。
    """
    report = {}
    for rel, expected in manifest.items():
        path = rel
        if root and not os.path.isabs(rel):
            path = os.path.join(root, rel)
        ok, detail = verify_file(path, expected)
        report[rel] = detail
        if not ok:
            log_warning(f"[完整性] 校验未通过: {rel} ({detail.get('error') or '哈希不一致'})")
    return report


def summarize(report):
    """汇总校验报告：返回 (通过数, 失败数, 失败条目列表)。"""
    passed = sum(1 for v in report.values() if v.get("ok"))
    failed = [k for k, v in report.items() if not v.get("ok")]
    return passed, len(failed), failed


__all__ = [
    "sha256_file", "hash_files", "save_manifest", "load_manifest",
    "verify_file", "verify_manifest", "summarize",
]
