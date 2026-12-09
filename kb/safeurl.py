#!/usr/bin/env python3
"""URL 白名单：只允许抓取公网 http(s)，挡住本地文件与内网地址。

背景：采集与「投喂」都会按用户/配置给的地址去抓内容。如果不校验，
一个 file:///etc/passwd 就能把本机文件读进模型，再被摘要带出来；
一个 http://127.0.0.1:port 就能打到本机其他服务（SSRF）。
"""
from __future__ import annotations

import ipaddress
import os
import socket
from urllib.parse import urlparse

ALLOW_PRIVATE = os.getenv("ALLOW_PRIVATE_SOURCES", "false").lower() in ("1", "true", "yes", "on")
ALLOWED_SCHEMES = ("http", "https")
BLOCKED_PORTS = {22, 23, 25, 110, 143, 389, 445, 1433, 3306, 5432, 6379, 9200, 11211, 27017}


class UnsafeURL(Exception):
    """独立的异常类型：如果继承 ValueError，会被下面的 except ValueError 自己吞掉。"""


def _is_public(ip: ipaddress._BaseAddress) -> bool:
    return not (
        ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
        or ip.is_reserved or ip.is_unspecified
    )


def check(url: str) -> str:
    """校验并返回规范化后的 URL；不安全就抛 UnsafeURL。"""
    raw = (url or "").strip()
    if not raw:
        raise UnsafeURL("地址为空")
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise UnsafeURL(f"只支持 http/https，当前是 {parsed.scheme or '空'}")
    host = parsed.hostname
    if not host:
        raise UnsafeURL("缺少主机名")
    if parsed.port and parsed.port in BLOCKED_PORTS:
        raise UnsafeURL("端口不允许")

    if ALLOW_PRIVATE:
        return raw

    # 主机名直接是 IP 的情况先判一次
    try:
        ip = ipaddress.ip_address(host)
        if not _is_public(ip):
            raise UnsafeURL("不允许访问内网或本机地址")
        return raw
    except ValueError:
        pass

    # 域名：解析后逐个检查（防 DNS 指向内网）
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80),
                                   proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise UnsafeURL(f"域名解析失败：{exc}")
    if not infos:
        raise UnsafeURL("域名解析为空")
    for info in infos:
        addr = info[4][0]
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            continue
        if not _is_public(ip):
            raise UnsafeURL(f"域名指向内网地址（{addr}），已拒绝")
    return raw
