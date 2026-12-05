#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
woldvein Trainer v0.5.1 — 存档 .boh 正文编解码离线复刻模块

逆向结论（BalladsOfHongye.exe，静态反汇编核实）：

- Lua 侧 ``util.abaabaabaaba``（编码）与 ``util.balabalabala``（解码）是原生
  包装器。两者共用同一个取参桩（0x1402aacf0），成功路径各自做字节变换后再调用
  共享块反转辅助函数（0x140363160）。
- 编码（aba）：逐字节 ``ror 3``，随后按 16 字节块整体反转。
- 解码（bal）：逐字节 ``rol 3``，随后按 16 字节块整体反转。
- 块反转是自逆置换，与逐字节旋转可交换；尾部不足 16 字节的部分辅助函数不处理。
- ``.boh`` 本体是 SQLite 3 数据库，表 ``userdata(path, size, buffer, time)``：
  正文 blob 为编码后存档；``/<UUID>.meta`` 为明文 JSON；``/TRANSLATE_V`` 为版本串。

正文 JSON 内的中文字符串是 GBK / UTF-8 混存的原始字节，解析时按 latin-1 保留
字节，需要展示中文时再按字段自行尝试 gbk / utf-8 解码。
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
from datetime import datetime
from typing import Any, Dict, Iterator, List, Optional

BLOCK = 16
META_SUFFIX = ".meta"
VERSION_PATH = "/TRANSLATE_V"


def rol3(value: int) -> int:
    """8 位循环左移 3 位（解码方向逐字节变换）。"""
    return ((value << 3) | (value >> 5)) & 0xFF


def ror3(value: int) -> int:
    """8 位循环右移 3 位（编码方向逐字节变换），rol3 的逆运算。"""
    return ((value >> 3) | (value << 5)) & 0xFF


def reverse_blocks(data: bytes, block: int = BLOCK) -> bytes:
    """复刻 0x140363160：每个完整 block 字节块内整体反转，尾部不足块长保持不动。"""
    out = bytearray(data)
    usable = len(data) - (len(data) % block)
    for base in range(0, usable, block):
        out[base:base + block] = out[base:base + block][::-1]
    return bytes(out)


def decode_blob(blob: bytes) -> bytes:
    """解码存档正文 blob -> 明文 JSON 字节。"""
    return bytes(rol3(x) for x in reverse_blocks(blob))


def encode_blob(plain: bytes) -> bytes:
    """明文 JSON 字节 -> 编码存档正文 blob（decode_blob 的逆运算）。"""
    return reverse_blocks(bytes(ror3(x) for x in plain))


def _decode_meta(raw: bytes) -> Dict[str, Any]:
    """meta 为明文 JSON，GBK / UTF-8 混存，逐编码兜底解析。"""
    for enc in ("utf-8", "gbk", "latin-1"):
        try:
            return json.loads(raw.decode(enc))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
    return {}


def read_boh(path: str) -> Dict[str, Any]:
    """只读读取一个 .boh 存档容器。

    返回::

        {
            "path": 容器路径,
            "meta": meta 字典（无 meta 行时为 None）,
            "body": 解码后的正文 JSON 字节（无正文行时为 None）,
            "version": TRANSLATE_V 版本串（无则 None）,
            "rows": [ {"path":..., "size":..., "buffer":...}, ... ],
        }
    """
    uri = "file:" + path.replace("\\", "/") + "?mode=ro"
    rows: List[Dict[str, Any]] = []
    meta: Optional[Dict[str, Any]] = None
    body: Optional[bytes] = None
    version: Optional[str] = None

    con = sqlite3.connect(uri, uri=True)
    try:
        for row_path, size, buffer_ in con.execute(
            "SELECT path, size, buffer FROM userdata ORDER BY path"
        ):
            buf = bytes(buffer_) if buffer_ is not None else b""
            rows.append({"path": row_path, "size": size, "buffer": buf})
            if row_path.endswith(META_SUFFIX):
                meta = _decode_meta(buf)
            elif row_path == VERSION_PATH:
                version = buf.decode("utf-8", "replace").strip()
            else:
                body = decode_blob(buf)
    finally:
        con.close()

    return {
        "path": path,
        "meta": meta,
        "body": body,
        "version": version,
        "rows": rows,
    }


def parse_body(body: bytes) -> Dict[str, Any]:
    """解析解码后的正文 JSON；latin-1 保留原始多字节字节。"""
    return json.loads(body.decode("latin-1"))


def _body_path(con: sqlite3.Connection) -> Optional[str]:
    """定位正文行：排除 .meta 与版本串记录。"""
    for row_path, in con.execute("SELECT path FROM userdata ORDER BY path"):
        if row_path.endswith(META_SUFFIX) or row_path == VERSION_PATH:
            continue
        return row_path
    return None


def rewrite_body(path: str, plain_body: bytes, backup: bool = True,
                  backup_dir: Optional[str] = None) -> Dict[str, Any]:
    """离线回写存档正文（写回链路；真机进档验证尚未做）。

    流程：
      1. 先按 latin-1 解析 JSON 校验结构，非法则直接拒绝、不动原档；
      2. 备份原档（默认放在存档目录下 ``backups/``）；
      3. 定位正文行，写入 ``encode_blob(plain_body)``，同步更新 ``size``。

    :param plain_body: 解码后的明文 JSON 字节（与 ``read_boh`` 返回的 ``body`` 同格式）。
    :return: ``{"backup": 备份路径或 "", "body_path": 正文行, "encoded_len": 字节数}``。
    :raises ValueError: 正文不是合法 JSON，或容器内找不到正文行。
    """
    # 结构校验：非法 JSON 直接拒绝，不触碰原档
    parse_body(plain_body)

    backup_path = ""
    if backup:
        dest_dir = backup_dir or os.path.join(os.path.dirname(os.path.abspath(path)), "backups")
        os.makedirs(dest_dir, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base = os.path.splitext(os.path.basename(path))[0]
        backup_path = os.path.join(dest_dir, f"{base}_{stamp}.boh.bak")
        shutil.copy2(path, backup_path)

    encoded = encode_blob(plain_body)
    con = sqlite3.connect(path)
    try:
        body_path = _body_path(con)
        if body_path is None:
            raise ValueError("存档容器内未找到正文记录")
        con.execute(
            "UPDATE userdata SET size = ?, buffer = ? WHERE path = ?",
            (len(encoded), encoded, body_path),
        )
        con.commit()
    finally:
        con.close()

    return {"backup": backup_path, "body_path": body_path, "encoded_len": len(encoded)}


def iter_save_files(storage_dir: str) -> Iterator[str]:
    """枚举 storage 目录下全部 .boh 存档容器（递归，只读）。"""
    for root, _, files in os.walk(storage_dir):
        for name in files:
            if name.lower().endswith(".boh"):
                yield os.path.join(root, name)
