"""
requests.auth
~~~~~~~~~~~~~

This module contains the authentication handlers for Requests.
"""

from __future__ import annotations

import contextvars
import hashlib
import io
import os
import re
import typing
from base64 import b64encode
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from ._compat import iscoroutinefunction
from .cookies import extract_cookies_to_jar
from .utils import DEFAULT_PORTS, _get_body_seek, parse_dict_header

if typing.TYPE_CHECKING:
    from .models import PreparedRequest

CONTENT_TYPE_FORM_URLENCODED: str = "application/x-www-form-urlencoded"
CONTENT_TYPE_MULTI_PART: str = "multipart/form-data"

_DIGEST_HASHES = {
    "MD5": "md5",
    "MD5-SESS": "md5",
    "SHA": "sha1",
    "SHA-256": "sha256",
    "SHA-256-SESS": "sha256",
    "SHA-512": "sha512",
    "SHA-512-256": "sha512_256",
    "SHA-512-256-SESS": "sha512_256",
}


def _basic_auth_str(username: str | bytes, password: str | bytes) -> str:
    """Returns a Basic Auth string."""

    if isinstance(username, str):
        username = username.encode("utf-8")

    if isinstance(password, str):
        password = password.encode("utf-8")

    authstr = "Basic " + b64encode(b":".join((username, password))).strip().decode()

    return authstr


class AsyncAuthBase:
    """Base class that all asynchronous auth implementations derive from"""

    async def __call__(self, r: PreparedRequest) -> PreparedRequest:
        raise NotImplementedError("Auth hooks must be callable.")


class AuthBase:
    """Base class that all synchronous auth implementations derive from"""

    def __call__(self, r: PreparedRequest) -> PreparedRequest:
        raise NotImplementedError("Auth hooks must be callable.")


class BearerTokenAuth(AuthBase):
    """Simple token injection in Authorization header"""

    def __init__(self, token: str):
        self.token = token

    def __eq__(self, other) -> bool:
        return self.token == getattr(other, "token", None)

    def __ne__(self, other) -> bool:
        return not self == other

    def __call__(self, r):
        detect_token_type: list[str] = self.token.split(" ", maxsplit=1)

        if len(detect_token_type) == 1:
            r.headers["Authorization"] = f"Bearer {self.token}"
        else:
            r.headers["Authorization"] = self.token

        return r


class HTTPBasicAuth(AuthBase):
    """Attaches HTTP Basic Authentication to the given Request object."""

    def __init__(self, username: str | bytes, password: str | bytes):
        self.username = username
        self.password = password

    def __eq__(self, other) -> bool:
        return all(
            [
                self.username == getattr(other, "username", None),
                self.password == getattr(other, "password", None),
            ]
        )

    def __ne__(self, other) -> bool:
        return not self == other

    def __call__(self, r):
        r.headers["Authorization"] = _basic_auth_str(self.username, self.password)
        return r


class HTTPProxyAuth(HTTPBasicAuth):
    """Attaches HTTP Proxy Authentication to a given Request object."""

    def __call__(self, r):
        r.headers["Proxy-Authorization"] = _basic_auth_str(self.username, self.password)
        return r


def _same_origin(origin_url: str, target_url: str) -> bool:
    """Return whether credentials bound to origin_url may be sent to target_url."""
    old_parsed = urlsplit(origin_url)
    new_parsed = urlsplit(target_url)
    if old_parsed.hostname != new_parsed.hostname:
        return False
    if (
        old_parsed.scheme == "http"
        and old_parsed.port in (80, None)
        and new_parsed.scheme == "https"
        and new_parsed.port in (443, None)
    ):
        return True
    changed_port = old_parsed.port != new_parsed.port
    changed_scheme = old_parsed.scheme != new_parsed.scheme
    default_port = (DEFAULT_PORTS.get(old_parsed.scheme, None), None)
    if not changed_scheme and old_parsed.port in default_port and new_parsed.port in default_port:
        return True
    return not (changed_port or changed_scheme)


@dataclass
class DigestAuthState:
    """Container for digest auth state per task/thread"""

    init: bool = False
    last_nonce: str = ""
    nonce_count: int = 0
    chal: typing.Mapping[str, str | None] = field(default_factory=dict)
    pos: int | None = None
    num_401_calls: int | None = None
    entity_hash: str | None = None
    origin_url: str | None = None

    def set_challenge(self, header: str) -> None:
        fields = parse_dict_header(re.sub(r"digest ", "", header, count=1, flags=re.IGNORECASE))
        challenge = {name.strip().lower(): value for name, value in fields.items()}
        if "qop" in challenge:
            options = {token.strip().lower() for token in (challenge["qop"] or "").split(",")}
            # Keep preferring auth. An unsupported list is distinct from a missing qop.
            challenge["qop"] = next((qop for qop in ("auth", "auth-int") if qop in options), "")
        self.chal = challenge

    def new_hash(self, data: bytes = b""):
        algorithm = (self.chal.get("algorithm") or "MD5").upper()
        try:
            name = _DIGEST_HASHES[algorithm]
            # hashlib.new() can fall back to a built-in even when OpenSSL blocks MD5.
            if name == "sha512_256":
                return hashlib.new(name, data)
            return getattr(hashlib, name)(data)
        except (KeyError, AttributeError, ValueError) as exc:
            self.last_nonce = ""
            reason = "not supported" if isinstance(exc, KeyError) else "unavailable on this system"
            raise ValueError(f"'{algorithm}' hashing algorithm is {reason}") from exc

    def body_seek(self, body):
        # A gzip reader can report a position even when it wraps a pipe.
        stream = getattr(body, "_file", body)
        raw = getattr(stream, "fileobj", stream)
        if self.pos is None or not hasattr(body, "read") or (isinstance(raw, io.IOBase) and not raw.seekable()):
            return None
        return _get_body_seek(body)


class HTTPDigestAuth(AuthBase):
    """Attaches HTTP Digest Authentication to the given Request object."""

    def __init__(self, username: str, password: str):
        self.username = username
        self.password = password
        # Keep state in per-thread local storage
        self._thread_local: contextvars.ContextVar[DigestAuthState] = contextvars.ContextVar("digest_auth_state")

    def init_per_thread_state(self) -> None:
        # Ensure state is initialized just once per-thread
        state = self._thread_local.get(None)

        if state is None or not state.init:
            self._thread_local.set(DigestAuthState(init=True))

    def _authorization(self, request, state: DigestAuthState) -> str | None:
        if state.chal.get("qop") != "auth-int":
            return self.build_digest_header(request.method, request.url)

        body = request.body
        digest = state.new_hash()
        if isinstance(body, memoryview):
            digest.update(body if body.c_contiguous else body.tobytes())
        elif isinstance(body, (str, bytes, bytearray)):
            digest.update(body.encode("utf-8") if isinstance(body, str) else body)
        elif body is not None:
            # A one-shot upload cannot be authenticated without consuming it.
            seek = state.body_seek(body)
            if seek is None:
                return None
            seek(state.pos)
            try:
                while True:
                    chunk = body.read(65536)
                    if not chunk:
                        break
                    digest.update(chunk.encode("utf-8") if isinstance(chunk, str) else chunk)
            finally:
                seek(state.pos)
        return self._build_auth_int(request, state, digest.hexdigest())

    async def _async_authorization(self, request, state: DigestAuthState) -> str | None:
        body = request.body
        if state.chal.get("qop") != "auth-int" or not iscoroutinefunction(getattr(body, "read", None)):
            return self._authorization(request, state)
        seek = state.body_seek(body)
        if seek is None:
            return None
        digest = state.new_hash()
        await seek(state.pos)
        try:
            while True:
                chunk = await body.read(65536)
                if not chunk:
                    break
                digest.update(chunk.encode("utf-8") if isinstance(chunk, str) else chunk)
        finally:
            await seek(state.pos)
        return self._build_auth_int(request, state, digest.hexdigest())

    def _build_auth_int(self, request, state: DigestAuthState, entity_hash: str) -> str | None:
        # Keep the two-argument build_digest_header override compatible.
        state.entity_hash = entity_hash
        try:
            return self.build_digest_header(request.method, request.url)
        finally:
            state.entity_hash = None

    def build_digest_header(self, method: str, url: str) -> str | None:
        state = self._thread_local.get(None)

        assert state is not None

        realm = state.chal["realm"]
        nonce = state.chal["nonce"]
        assert nonce is not None
        qop = state.chal.get("qop")
        algorithm = state.chal.get("algorithm")
        opaque = state.chal.get("opaque")

        if qop == "":
            return None

        def hash_utf8(value: str) -> str:
            return state.new_hash(value.encode("utf-8")).hexdigest()

        p_parsed = urlsplit(url)
        path = p_parsed.path or "/"
        if p_parsed.query:
            path += f"?{p_parsed.query}"

        A1 = f"{self.username}:{realm}:{self.password}"
        A2 = f"{method}:{path}"
        if qop == "auth-int":
            # RFC 7616 section 3.4.3 includes the hash even for an empty entity.
            A2 += ":" + (state.entity_hash or hash_utf8(""))

        HA1 = hash_utf8(A1)
        HA2 = hash_utf8(A2)

        if nonce == state.last_nonce:
            state.nonce_count += 1
        else:
            state.nonce_count = 1
        ncvalue = f"{state.nonce_count:08x}"
        cnonce = os.urandom(8).hex()
        if algorithm and algorithm.upper().endswith("-SESS"):
            HA1 = hash_utf8(f"{HA1}:{nonce}:{cnonce}")

        if qop:
            respdig = hash_utf8(f"{HA1}:{nonce}:{ncvalue}:{cnonce}:{qop}:{HA2}")
        else:
            respdig = hash_utf8(f"{HA1}:{nonce}:{HA2}")

        state.last_nonce = nonce

        base = f'username="{self.username}", realm="{realm}", nonce="{nonce}", uri="{path}", response="{respdig}"'
        if opaque:
            base += f', opaque="{opaque}"'
        if algorithm:
            base += f", algorithm={algorithm}"
        if qop:
            base += f', qop={qop}, nc={ncvalue}, cnonce="{cnonce}"'

        return f"Digest {base}"

    def handle_redirect(self, r, **kwargs) -> None:
        """Reset num_401_calls counter on redirects."""
        state = self._thread_local.get(None)

        assert state is not None

        if r.is_redirect:
            state.num_401_calls = 1

    async def async_handle_401(self, r, **kwargs):
        """
        Takes the given response and tries digest-auth, if needed (async version).

        :rtype: requests.Response
        """
        state = self._thread_local.get(None)

        assert state is not None

        # If response is not 4xx, do not auth
        # See https://github.com/psf/requests/issues/3772
        if not 400 <= r.status_code < 500:
            state.num_401_calls = 1
            return r

        if (
            state.origin_url is not None
            and r.request is not None
            and r.request.url is not None
            and not _same_origin(state.origin_url, r.request.url)
        ):
            state.num_401_calls = 1
            return r

        s_auth = r.headers.get("www-authenticate", "")

        if "digest" in s_auth.lower() and state.num_401_calls < 2:  # type: ignore[operator]
            state.set_challenge(s_auth)
            authorization = await self._async_authorization(r.request, state)
            if authorization is None:
                state.last_nonce = ""
                return r

            state.num_401_calls += 1  # type: ignore[operator]
            if state.pos is not None and state.chal.get("qop") != "auth-int":
                if iscoroutinefunction(r.request.body.seek):
                    await r.request.body.seek(state.pos)
                else:
                    r.request.body.seek(state.pos)

            # Consume content and release the original connection
            # to allow our new request to reuse the same one.
            await r.content
            await r.close()
            prep = r.request.copy()
            extract_cookies_to_jar(prep._cookies, r.request, r.raw)
            prep.prepare_cookies(prep._cookies)

            prep.headers["Authorization"] = authorization
            _r = await r.connection.send(prep, **kwargs)
            _r.history.append(r)
            _r.request = prep

            return _r

        state.num_401_calls = 1
        return r

    def handle_401(self, r, **kwargs):
        """
        Takes the given response and tries digest-auth, if needed.

        :rtype: requests.Response
        """
        state = self._thread_local.get(None)

        assert state is not None

        # If response is not 4xx, do not auth
        # See https://github.com/psf/requests/issues/3772
        if not 400 <= r.status_code < 500:
            state.num_401_calls = 1
            return r

        if (
            state.origin_url is not None
            and r.request is not None
            and r.request.url is not None
            and not _same_origin(state.origin_url, r.request.url)
        ):
            state.num_401_calls = 1
            return r

        s_auth = r.headers.get("www-authenticate", "")

        if "digest" in s_auth.lower() and state.num_401_calls < 2:  # type: ignore[operator]
            state.set_challenge(s_auth)
            authorization = self._authorization(r.request, state)
            if authorization is None:
                state.last_nonce = ""
                return r

            state.num_401_calls += 1  # type: ignore[operator]
            if state.pos is not None and state.chal.get("qop") != "auth-int":
                r.request.body.seek(state.pos)

            # Consume content and release the original connection
            # to allow our new request to reuse the same one.
            r.content
            r.close()
            prep = r.request.copy()
            extract_cookies_to_jar(prep._cookies, r.request, r.raw)
            prep.prepare_cookies(prep._cookies)

            prep.headers["Authorization"] = authorization
            _r = r.connection.send(prep, **kwargs)
            _r.history.append(r)
            _r.request = prep

            return _r

        state.num_401_calls = 1
        return r

    def __call__(self, r):
        # Initialize per-thread state, if needed
        self.init_per_thread_state()
        state = self._thread_local.get(None)
        assert state is not None
        try:
            state.pos = r.body.tell()
        except AttributeError:
            # In the case of HTTPDigestAuth being reused and the body of
            # the previous request was a file-like object, pos has the
            # file position of the previous body. Ensure it's set to
            # None.
            state.pos = None
        if state.origin_url is not None and r.url is not None and not _same_origin(state.origin_url, r.url):
            state.last_nonce = ""
            state.nonce_count = 0
            state.chal = {}
        state.origin_url = r.url
        if state.last_nonce:
            authorization = self._authorization(r, state)
            if authorization is not None:
                r.headers["Authorization"] = authorization
        # Register sync hooks only - use AsyncHTTPDigestAuth for async sessions
        r.register_hook("response", self.handle_401)
        r.register_hook("response", self.handle_redirect)
        state.num_401_calls = 1

        return r

    def __eq__(self, other) -> bool:
        return all(
            [
                self.username == getattr(other, "username", None),
                self.password == getattr(other, "password", None),
            ]
        )

    def __ne__(self, other) -> bool:
        return not self == other


class AsyncHTTPDigestAuth(HTTPDigestAuth, AsyncAuthBase):
    """Async version of HTTPDigestAuth for use with AsyncSession.

    Attaches HTTP Digest Authentication to the given Request object and handles
    401 responses asynchronously.

    Example usage::

        >>> import niquests
        >>> auth = niquests.auth.AsyncHTTPDigestAuth('user', 'pass')
        >>> async with niquests.AsyncSession() as session:
        ...     r = await session.get('https://httpbingo.org/digest-auth/auth/user/pass', auth=auth)
        ...     print(r.status_code)
        200
    """

    async def __call__(self, r):
        # Initialize per-thread state, if needed
        self.init_per_thread_state()
        state = self._thread_local.get(None)
        assert state is not None
        try:
            if iscoroutinefunction(r.body.tell):
                state.pos = await r.body.tell()
            else:
                state.pos = r.body.tell()

        except AttributeError:
            # In the case of AsyncHTTPDigestAuth being reused and the body of
            # the previous request was a file-like object, pos has the
            # file position of the previous body. Ensure it's set to
            # None.
            state.pos = None
        if state.origin_url is not None and r.url is not None and not _same_origin(state.origin_url, r.url):
            state.last_nonce = ""
            state.nonce_count = 0
            state.chal = {}
        state.origin_url = r.url
        if state.last_nonce:
            authorization = await self._async_authorization(r, state)
            if authorization is not None:
                r.headers["Authorization"] = authorization
        # Register async hooks only
        r.register_hook("response", self.async_handle_401)
        r.register_hook("response", self.handle_redirect)
        state.num_401_calls = 1

        return r
