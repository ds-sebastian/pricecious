"""URL checks that keep the scraper away from private networks (SSRF)."""

import asyncio
import ipaddress
import socket
import threading
import time
from urllib.parse import urlparse, urlunparse

DNS_CACHE_TTL = 60.0
_DNS_CACHE_MAX = 2048
_dns_cache: dict[tuple[str, int | None], tuple[float, set[str]]] = {}
_dns_lock = threading.Lock()


class UnsafeURLError(ValueError):
    pass


class UnresolvableHostError(UnsafeURLError):
    """DNS has no answer for the host, so the request would fail anyway."""


def clear_dns_cache() -> None:
    with _dns_lock:
        _dns_cache.clear()


def _lookup_addresses(hostname: str, port: int | None) -> set[str]:
    key = (hostname.lower(), port)
    now = time.monotonic()
    with _dns_lock:
        cached = _dns_cache.get(key)
        if cached and cached[0] > now:
            return cached[1]

    try:
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnresolvableHostError(f"Hostname could not be resolved: {hostname}") from exc

    addresses = {str(info[4][0]) for info in infos}
    if addresses and all(ipaddress.ip_address(a).is_global for a in addresses):
        with _dns_lock:
            if len(_dns_cache) >= _DNS_CACHE_MAX:
                expired = [k for k, (exp, _) in _dns_cache.items() if exp <= now]
                for k in expired:
                    _dns_cache.pop(k, None)
                if len(_dns_cache) >= _DNS_CACHE_MAX:
                    _dns_cache.clear()
            _dns_cache[key] = (now + DNS_CACHE_TTL, addresses)
    return addresses


def _parse_and_check_basics(url: str) -> tuple[str, int | None]:
    if not url or not isinstance(url, str):
        raise UnsafeURLError("URL must be a non-empty string")
    try:
        parsed = urlparse(url.strip())
        port = parsed.port  # raises on malformed ports
    except ValueError as exc:
        raise UnsafeURLError(f"Invalid URL: {exc}") from exc

    if parsed.scheme.lower() not in {"http", "https"}:
        raise UnsafeURLError("Only http:// and https:// URLs are allowed")
    if not parsed.hostname:
        raise UnsafeURLError("URL must include a hostname")
    if parsed.username or parsed.password:
        raise UnsafeURLError("URLs containing credentials are not allowed")
    return parsed.hostname, port


def _verify_addresses(hostname: str, addresses: set[str]) -> None:
    if not addresses or not all(ipaddress.ip_address(a).is_global for a in addresses):
        raise UnsafeURLError(f"Private/internal addresses are not allowed: {hostname}")


def validate_url(url: str, allow_private: bool = False) -> None:
    """Allow only credential-free HTTP(S) URLs whose host resolves exclusively to public IPs."""
    hostname, port = _parse_and_check_basics(url)
    if allow_private:
        return
    _verify_addresses(hostname, _lookup_addresses(hostname, port))


async def validate_url_async(url: str) -> None:
    hostname, port = _parse_and_check_basics(url)
    key = (hostname.lower(), port)
    now = time.monotonic()
    with _dns_lock:
        cached = _dns_cache.get(key)
        if cached and cached[0] > now:
            _verify_addresses(hostname, cached[1])
            return
    addresses = await asyncio.to_thread(_lookup_addresses, hostname, port)
    _verify_addresses(hostname, addresses)


def redact(url: str) -> str:
    """Drop credentials, query and fragment so a URL is safe to log."""
    try:
        parsed = urlparse(url)
        host = parsed.hostname or ""
        if ":" in host:
            host = f"[{host}]"
        if parsed.port:
            host = f"{host}:{parsed.port}"
        return urlunparse(parsed._replace(netloc=host, query="", fragment=""))
    except ValueError:
        return "<invalid URL>"
