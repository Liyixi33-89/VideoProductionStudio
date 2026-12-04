"""file:// URI ↔ 本地路径的跨平台工具。

Windows 上 Path.as_uri() 产出 `file:///C:/...`，直接截掉 `file://` 会得到
`/C:/...` 这种无效路径；而 urllib.url2pathname 会把路径里所有冒号替换成 `|`，
遇到合法文件名中的冒号也会误判。这里只处理磁盘盘符这一种情况。
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import unquote, urlparse


def file_uri_to_path(uri: str) -> Path:
    """file:// URI → 本地 Path；普通路径原样返回。"""
    if not uri.startswith("file://"):
        return Path(uri)
    raw = unquote(urlparse(uri).path)
    # file:///C:/dir/file → /C:/dir/file → C:/dir/file
    if len(raw) >= 3 and raw[0] == "/" and raw[2] == ":":
        raw = raw[1:]
    return Path(raw)


def local_path(value: str | None) -> Path | None:
    """仅当指向存在的本地文件时返回 Path；远程/mock 协议返回 None。"""
    if not value:
        return None
    if "://" in value and not value.startswith("file://"):
        return None
    path = file_uri_to_path(value)
    return path if path.is_file() else None
