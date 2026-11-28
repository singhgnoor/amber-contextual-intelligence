"""Loopback-only checks and environment hardening (PRD §7.7)."""

from __future__ import annotations

import ipaddress
import logging
import os
import socket
import sys
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse

log = logging.getLogger(__name__)

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


class PrivacyError(ValueError):
    """A configured endpoint is not on the loopback interface."""


def host_of(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def is_loopback_host(host: str) -> bool:
    return host.lower().strip("[]") in LOOPBACK_HOSTS


def require_loopback(url: str, what: str) -> None:
    h = host_of(url)
    if not is_loopback_host(h):
        raise PrivacyError(
            f"{what} base_url '{url}' is not a loopback address. Only 127.0.0.1, localhost or ::1 "
            "are allowed so that no document content leaves this machine."
        )


def is_loopback_ip(addr: str) -> bool:
    if addr.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(addr.split("%")[0]).is_loopback
    except ValueError:
        return False


class NetworkBlocked(RuntimeError):
    """Raised by network_guard() when code tries to reach a non-loopback destination."""


def _is_loopback_dest(host) -> bool:
    if host is None:
        return True  # e.g. getaddrinfo(None, port) for a local bind
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    return is_loopback_ip(str(host))


@contextmanager
def network_guard(attempts: list | None = None):
    """Block every non-loopback connection (and DNS lookup of non-loopback names).

    Patches socket.socket.connect/connect_ex, socket.create_connection and socket.getaddrinfo.
    Blocked attempts are appended to `attempts` (if given) and raise NetworkBlocked."""
    orig = (socket.socket.connect, socket.socket.connect_ex, socket.create_connection, socket.getaddrinfo)

    def _deny(kind: str, dest) -> None:
        if attempts is not None:
            attempts.append((kind, repr(dest)))
        raise NetworkBlocked(f"network guard: blocked {kind} to non-loopback destination {dest!r}")

    def _check(kind, address):
        if isinstance(address, (str, bytes)):  # AF_UNIX path
            return
        if not _is_loopback_dest(address[0]):
            _deny(kind, address)

    def connect(self, address):
        _check("connect", address)
        return orig[0](self, address)

    def connect_ex(self, address):
        _check("connect_ex", address)
        return orig[1](self, address)

    def create_connection(address, *a, **k):
        _check("create_connection", address)
        return orig[2](address, *a, **k)

    def getaddrinfo(host, *a, **k):
        if not _is_loopback_dest(host):
            _deny("getaddrinfo", host)
        return orig[3](host, *a, **k)

    socket.socket.connect, socket.socket.connect_ex = connect, connect_ex
    socket.create_connection, socket.getaddrinfo = create_connection, getaddrinfo
    try:
        yield attempts
    finally:
        socket.socket.connect, socket.socket.connect_ex, socket.create_connection, socket.getaddrinfo = orig


def hf_hub_cache_dir() -> Path:
    """The Hugging Face hub cache, resolved the way huggingface_hub does (without importing it)."""
    if os.environ.get("HF_HUB_CACHE"):
        return Path(os.environ["HF_HUB_CACHE"])
    if os.environ.get("HF_HOME"):
        return Path(os.environ["HF_HOME"]) / "hub"
    xdg = os.environ.get("XDG_CACHE_HOME")
    return (Path(xdg) if xdg else Path.home() / ".cache") / "huggingface" / "hub"


def hf_model_cached(repo_id: str) -> bool:
    """True if a snapshot of repo_id with a config.json is in the local HF cache.

    Deliberately does NOT import huggingface_hub/transformers: both read HF_HUB_OFFLINE at
    import time, so the offline flags must be set before either is imported."""
    snaps = hf_hub_cache_dir() / ("models--" + repo_id.replace("/", "--")) / "snapshots"
    return snaps.is_dir() and any((s / "config.json").exists() for s in snaps.iterdir())


def _lettuce_cached() -> bool:
    try:
        import yaml

        from .config import DEFAULT_CONFIG_PATH

        data = yaml.safe_load(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8")) or {}
        repo = (data.get("grounding") or {}).get("lettuce_model", "KRLabsOrg/lettucedect-base-modernbert-en-v1")
        return hf_model_cached(repo)
    except Exception:  # noqa: BLE001
        return False


def harden_env(offline_hf: bool | None = None) -> dict[str, str]:
    """Set privacy env vars if unset. HF offline flags only once LettuceDetect is cached."""
    want = {
        "LANGCHAIN_TRACING_V2": "false",
        "LANGSMITH_TRACING": "false",
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "RAGAS_DO_NOT_TRACK": "true",
        "ANONYMIZED_TELEMETRY": "false",
    }
    if offline_hf is None:
        offline_hf = _lettuce_cached()
    if offline_hf:
        want.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
    applied = {}
    for k, v in want.items():
        if k not in os.environ:
            os.environ[k] = v
            applied[k] = v
    late = [m for m in ("huggingface_hub", "transformers") if m in sys.modules]
    if late and ({"HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"} & set(applied)):
        log.warning("harden_env() ran after %s was imported; HF offline mode may not apply", ", ".join(late))
    return applied
