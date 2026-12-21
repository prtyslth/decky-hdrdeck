"""HTTP helpers built on aiohttp (bundled with Decky), with a urllib fallback."""

from __future__ import annotations

import asyncio
import hashlib
import os
import ssl
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Optional, Tuple

USER_AGENT = "decky-hdrdeck/0.3"

ProgressCb = Optional[Callable[[int, int], Awaitable[None]]]


class HttpError(Exception):
    def __init__(self, url: str, status: int, message: str = "") -> None:
        super().__init__(f"HTTP {status} for {url}{': ' + message if message else ''}")
        self.url = url
        self.status = status


@dataclass
class Download:
    path: str
    size: int
    sha256: str
    final_url: str
    # How the server identifies this version of the file (ETag, Last-Modified, size), to tell
    # later with a HEAD request whether it changed. Empty when the server sends none.
    remote: Dict[str, str] = field(default_factory=dict)


def _remote_info(headers: Any) -> Dict[str, str]:
    info = {}
    for key, name in (("etag", "ETag"), ("last_modified", "Last-Modified"), ("length", "Content-Length")):
        value = headers.get(name)
        if value:
            info[key] = str(value).strip()
    if headers.get("Content-Encoding", "identity").lower() not in ("", "identity"):
        info.pop("length", None)
    return info


def same_remote(old: Dict[str, str], new: Optional[Dict[str, str]]) -> bool:
    """True if two remote infos name the same file version; False when unsure."""
    if not old or not new:
        return False
    if old.get("etag") and new.get("etag"):
        return old["etag"] == new["etag"]
    if old.get("last_modified") and new.get("last_modified"):
        if old.get("length") and new.get("length") and old["length"] != new["length"]:
            return False
        return old["last_modified"] == new["last_modified"]
    return False


def _ssl_context() -> ssl.SSLContext:
    """System trust store (honours SSL_CERT_FILE) plus certifi's bundle.

    Decky's frozen Python may not find the system store on its own, so the
    usual SteamOS/Arch bundle paths and certifi (shipped with Decky) are added.
    """
    ctx = ssl.create_default_context()
    bundles = ["/etc/ssl/certs/ca-certificates.crt", "/etc/ca-certificates/extracted/tls-ca-bundle.pem"]
    try:
        import certifi

        bundles.append(certifi.where())
    except Exception:
        pass
    for bundle in bundles:
        if os.path.isfile(bundle):
            try:
                ctx.load_verify_locations(bundle)
            except Exception:
                pass
    return ctx


try:
    import aiohttp  # type: ignore

    _HAVE_AIOHTTP = True
except Exception:  # pragma: no cover - only without aiohttp
    aiohttp = None
    _HAVE_AIOHTTP = False


class Http:
    def __init__(self, timeout: float = 60.0) -> None:
        self.timeout = timeout
        self._ssl = _ssl_context()

    def _headers(self, extra: Optional[Dict[str, str]]) -> Dict[str, str]:
        headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
        if extra:
            headers.update(extra)
        return headers

    async def get_text(
        self,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        accept_error_body: bool = False,
        timeout: Optional[float] = None,
    ) -> Tuple[int, str]:
        status, body, _ = await self.get_bytes(url, headers, accept_error_body, timeout)
        return status, body.decode("utf-8", "replace")

    async def get_bytes(
        self,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        accept_error_body: bool = False,
        timeout: Optional[float] = None,
    ) -> Tuple[int, bytes, str]:
        seconds = timeout or self.timeout
        if _HAVE_AIOHTTP:
            timeout = aiohttp.ClientTimeout(total=seconds)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url, headers=self._headers(headers), ssl=self._ssl) as resp:
                    body = await resp.read()
                    if resp.status >= 400 and not accept_error_body:
                        raise HttpError(url, resp.status)
                    return resp.status, body, str(resp.url)
        return await asyncio.get_running_loop().run_in_executor(
            None, self._urllib_get, url, headers, accept_error_body, seconds
        )

    def _urllib_get(
        self, url: str, headers: Optional[Dict[str, str]], accept_error_body: bool, seconds: float
    ) -> Tuple[int, bytes, str]:
        import urllib.error
        import urllib.request

        req = urllib.request.Request(url, headers=self._headers(headers))
        try:
            with urllib.request.urlopen(req, timeout=seconds, context=self._ssl) as resp:
                return resp.status, resp.read(), resp.geturl()
        except urllib.error.HTTPError as err:
            if accept_error_body:
                return err.code, err.read(), url
            raise HttpError(url, err.code) from err

    async def download(
        self,
        url: str,
        dest: str,
        headers: Optional[Dict[str, str]] = None,
        progress: ProgressCb = None,
        max_bytes: int = 512 * 1024 * 1024,
    ) -> Download:
        """Streams `url` to `dest` (atomically) and returns size + sha256."""
        os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
        tmp = dest + ".part"
        digest = hashlib.sha256()
        size = 0
        final_url = url
        remote: Dict[str, str] = {}
        try:
            if _HAVE_AIOHTTP:
                timeout = aiohttp.ClientTimeout(total=None, sock_connect=30, sock_read=60)
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.get(url, headers=self._headers(headers), ssl=self._ssl) as resp:
                        if resp.status >= 400:
                            raise HttpError(url, resp.status)
                        final_url = str(resp.url)
                        remote = _remote_info(resp.headers)
                        # With Content-Encoding (gzip…) Content-Length counts the compressed bytes,
                        # while the chunks here are unpacked: the size is unknown then.
                        encoded = resp.headers.get("Content-Encoding", "identity").lower() not in ("", "identity")
                        total = 0 if encoded else int(resp.headers.get("Content-Length") or 0)
                        with open(tmp, "wb") as fh:
                            async for chunk in resp.content.iter_chunked(256 * 1024):
                                fh.write(chunk)
                                digest.update(chunk)
                                size += len(chunk)
                                if size > max_bytes:
                                    raise HttpError(url, 413, "file too large")
                                if progress:
                                    # 0 = unknown, also when the server sent more than it announced.
                                    await progress(size, total if size <= total else 0)
            else:
                status, body, final_url = await self.get_bytes(url, headers)
                with open(tmp, "wb") as fh:
                    fh.write(body)
                digest.update(body)
                size = len(body)
                if progress:
                    await progress(size, size)
            os.replace(tmp, dest)
        finally:
            if os.path.exists(tmp):
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
        return Download(path=dest, size=size, sha256=digest.hexdigest(), final_url=final_url, remote=remote)

    async def remote_info(self, url: str, headers: Optional[Dict[str, str]] = None) -> Optional[Dict[str, str]]:
        """ETag / Last-Modified / size of `url` from a HEAD request (after redirects), or None."""
        try:
            if _HAVE_AIOHTTP:
                timeout = aiohttp.ClientTimeout(total=self.timeout)
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.head(url, headers=self._headers(headers), ssl=self._ssl, allow_redirects=True) as resp:
                        return _remote_info(resp.headers) if resp.status < 400 else None

            def head() -> Optional[Dict[str, str]]:
                import urllib.request

                req = urllib.request.Request(url, headers=self._headers(headers), method="HEAD")
                with urllib.request.urlopen(req, timeout=self.timeout, context=self._ssl) as resp:
                    return _remote_info(resp.headers) if resp.status < 400 else None

            return await asyncio.get_running_loop().run_in_executor(None, head)
        except Exception:  # noqa: BLE001 - any failure means "don't know", and the update downloads
            return None
