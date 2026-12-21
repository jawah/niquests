from __future__ import annotations

try:
    from http.server import HTTPServer, SimpleHTTPRequestHandler
except ImportError:
    from BaseHTTPServer import HTTPServer
    from SimpleHTTPServer import SimpleHTTPRequestHandler

import os
import socket
import ssl
import sys
import threading
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from types import SimpleNamespace
from urllib.error import URLError
from urllib.parse import urljoin, urlsplit

import pytest

# Fixture infrastructure is checked explicitly by `nox -s revocation`.
collect_ignore = ["test_revocation_fixtures.py"]
collect_ignore_glob = ["wasi_guest/**/*.py"]


@pytest.fixture(scope="session", autouse=True)
def isolate_windows_ssl_store_inspection():
    if sys.platform != "win32":
        yield
        return

    from concurrent.futures import ThreadPoolExecutor
    from functools import wraps
    from unittest.mock import patch

    # Older OpenSSL builds can leave X509 errors queued after inspecting CAs.
    # Keep them off the TLS thread until urllib3-future handles this upstream.
    def isolated(method):
        @wraps(method)
        def inspect(*args, **kwargs):
            with ThreadPoolExecutor(max_workers=1) as executor:
                return executor.submit(method, *args, **kwargs).result()

        return inspect

    with patch.object(ssl.SSLContext, "cert_store_stats", isolated(ssl.SSLContext.cert_store_stats)), patch.object(
        ssl.SSLContext, "get_ca_certs", isolated(ssl.SSLContext.get_ca_certs)
    ):
        yield


def prepare_url(value):
    # Issue #1483: Make sure the URL always has a trailing slash
    httpbin_url = value.url.rstrip("/") + "/"

    def inner(*suffix):
        return urljoin(httpbin_url, "/".join(suffix))

    return inner


@pytest.fixture
def httpbin(httpbin):
    return prepare_url(httpbin)


@pytest.fixture
def httpbin_secure(httpbin_secure):
    return prepare_url(httpbin_secure)


class LocalhostCookieTestServer(SimpleHTTPRequestHandler):
    def do_GET(self):
        spot = self.headers.get("Cookie", None)

        self.send_response(204)
        self.send_header("Content-Length", "0")

        if spot is None:
            self.send_header("Set-Cookie", "hello=world; Domain=localhost; Max-Age=120")
        else:
            self.send_header("X-Cookie-Pass", "1" if "hello=world" in spot else "0")

        self.end_headers()


@pytest.fixture
def san_server(tmp_path_factory):
    # delay importing until the fixture in order to make it possible
    # to deselect the test via command-line when trustme is not available
    import trustme

    tmpdir = tmp_path_factory.mktemp("certs")
    ca = trustme.CA()

    server_cert = ca.issue_cert("localhost", common_name="localhost")
    ca_bundle = str(tmpdir / "ca.pem")
    ca.cert_pem.write_to_path(ca_bundle)

    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    server_cert.configure_cert(context)
    server = HTTPServer(("localhost", 0), LocalhostCookieTestServer)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    server_thread = threading.Thread(target=server.serve_forever)
    server_thread.start()

    yield "localhost", server.server_address[1], ca_bundle

    server.shutdown()
    server_thread.join()


try:
    from pytest_pyodide.fixture import (
        parse_driver_timeout,
        selenium_common,
        selenium_context_manager,
        selenium_jspi_inner,  # noqa: F401
        set_webdriver_script_timeout,
    )

    @pytest.fixture(scope="module")
    def selenium_jspi_module_scope(request, runtime, web_server_main, playwright_browsers):
        """Module-scoped JSPI Pyodide instance, reused across tests."""
        if runtime in ("firefox", "safari"):
            pytest.skip(f"jspi not supported in {runtime}")
        if request.config.option.runner.lower() == "playwright":
            pytest.skip("jspi not supported with playwright")
        with selenium_common(request, runtime, web_server_main, browsers=playwright_browsers, jspi=True) as selenium:
            yield selenium

    @pytest.fixture
    def selenium_jspi(request, selenium_jspi_module_scope):
        """Function-scoped wrapper that reuses the module-scoped JSPI instance."""
        with selenium_context_manager(selenium_jspi_module_scope) as selenium, set_webdriver_script_timeout(
            selenium, script_timeout=parse_driver_timeout(request.node)
        ):
            yield selenium

except ImportError:
    pass


_WAN_AVAILABLE = None


def _local_stack_unavailable(reason: str) -> None:
    if os.environ.get("NIQUESTS_REQUIRE_REVOCATION") == "1" or (
        os.environ.get("CI") and os.environ.get("TRAEFIK_HTTPBIN_ENABLE", "true").lower() == "true"
    ):
        pytest.fail(reason)
    pytest.skip(reason)


@pytest.fixture(scope="session")
def requires_traefik_http() -> None:
    if os.environ.get("TRAEFIK_HTTPBIN_ENABLE", "true").lower() != "true":
        _local_stack_unavailable("Local Traefik HTTP stack is disabled by TRAEFIK_HTTPBIN_ENABLE")

    host = os.environ.get("TRAEFIK_HTTPBIN_IPV4", "127.0.0.1")
    connection = HTTPConnection(host, 8888, timeout=1)
    try:
        connection.request("GET", "/get", headers={"Host": "httpbin.local"})
        response = connection.getresponse()
        if response.status != 200:
            _local_stack_unavailable(f"Local Traefik HTTP endpoint returned status {response.status} on {host}:8888")
        response.read()
    except (OSError, HTTPException) as exc:
        _local_stack_unavailable(f"Local Traefik HTTP endpoint is unavailable on {host}:8888: {exc}")
    finally:
        connection.close()


@pytest.fixture(scope="session")
def requires_traefik_tls(requires_traefik_http) -> None:
    root = Path(__file__).resolve().parents[1]
    root_ca = root / "rootCA.pem"
    certificate = root / "traefik" / "httpbin.local.pem"
    private_key = root / "traefik" / "httpbin.local.pem.key"
    missing = [str(path.relative_to(root)) for path in (root_ca, certificate, private_key) if not path.is_file()]
    if missing:
        _local_stack_unavailable(f"Local Traefik TLS artifacts are missing: {', '.join(missing)}; run `nox -s local_server`")

    host = os.environ.get("TRAEFIK_HTTPBIN_IPV4", "127.0.0.1")
    try:
        context = ssl.create_default_context(cafile=str(root_ca))
        with socket.create_connection((host, 4443), timeout=2) as raw_socket:
            with context.wrap_socket(raw_socket, server_hostname="httpbin.local"):
                pass
    except (OSError, ssl.SSLError) as exc:
        _local_stack_unavailable(f"Local Traefik TLS endpoint is unavailable or untrusted on {host}:4443: {exc}")


@pytest.fixture(scope="session")
def requires_revocation_stack(request) -> None:
    # Check the optional backend before probing services, including in main CI.
    try:
        import qh3  # noqa: F401
    except ImportError:
        pytest.skip("qh3 unavailable")

    request.getfixturevalue("requires_traefik_http")
    try:
        from tests.revocation.check import check_services
    except ModuleNotFoundError as exc:
        if exc.name != "cryptography":
            raise
        _local_stack_unavailable(f"Local revocation tests require cryptography and qh3: {exc}")

    revocation = Path(__file__).resolve().parents[1] / "traefik" / "revocation"
    host = os.environ.get("TRAEFIK_HTTPBIN_IPV4", "127.0.0.1")
    try:
        check_services(revocation, host)
    except (ConnectionRefusedError, URLError) as exc:
        if isinstance(exc, URLError) and not isinstance(exc.reason, ConnectionRefusedError):
            raise
        _local_stack_unavailable(f"Local revocation service is not listening: {exc}; run `nox -s local_server`")


@pytest.fixture
def revocation_requests(requires_revocation_stack, monkeypatch):
    """Record real OCSP/CRL fetches without replacing the verification backend."""
    from niquests.adapters import AsyncHTTPAdapter, HTTPAdapter
    from tests.revocation import CRL_PORT, OCSP_PORT

    requests = []
    send = HTTPAdapter.send
    async_send = AsyncHTTPAdapter.send

    def record(request):
        url = urlsplit(request.url)
        if url.hostname == "127.0.0.1" and url.port in (OCSP_PORT, CRL_PORT):
            requests.append(request.url)

    def tracked_send(self, request, *args, **kwargs):
        record(request)
        return send(self, request, *args, **kwargs)

    async def tracked_async_send(self, request, *args, **kwargs):
        record(request)
        return await async_send(self, request, *args, **kwargs)

    monkeypatch.setattr(HTTPAdapter, "send", tracked_send)
    monkeypatch.setattr(AsyncHTTPAdapter, "send", tracked_async_send)
    return requests


# Before Python 3.10, the TLS layer doesn't expose the verified issuer.
@pytest.fixture(params=["issuer", "responder"] if sys.version_info < (3, 10) else ["responder"])
def pending_revocation_proxy(requires_revocation_stack, request):
    """Hold the selected download until the client has cancelled the request."""
    from pytest_httpbin.serve import Server

    from tests.revocation import DIRECTORY

    started = threading.Event()
    release = threading.Event()

    def proxy(environ, start_response):
        if request.param == "responder" and urlsplit(environ["PATH_INFO"]).path == "/intermediate.der":
            start_response("200 OK", [])
            return [(DIRECTORY / "intermediate.der").read_bytes()]

        environ["wsgi.input"].read(int(environ.get("CONTENT_LENGTH") or 0))
        started.set()
        release.wait(5)
        start_response("502 Bad Gateway", [])
        return [b""]

    with Server(application=proxy) as server:
        try:
            yield started, {"http": f"http://127.0.0.1:{server.port}"}
        finally:
            release.set()


@pytest.fixture(
    scope="module",
    params=[
        "bad_gateway",
        "incomplete",
        "truncated",
        "empty",
        "bad_signature",
        "unaligned",
        "expired",
        "timeout",
    ]
    + (["issuer_incomplete", "issuer_der", "issuer_pem"] if sys.version_info < (3, 10) else []),
)
def revocation_proxy(requires_revocation_stack, request):
    """Serve a controlled issuer or revocation response over loopback HTTP."""
    from cryptography import x509
    from cryptography.x509 import ocsp
    from pytest_httpbin.serve import Server

    from tests.revocation import DIRECTORY, OCSP_PORT

    error = request.param

    if error in ("unknown", "expired"):
        from tests.revocation.ocsp_responder import load_certificate, response_signer

        sign = response_signer(DIRECTORY)
        leaf = load_certificate(DIRECTORY / "good-ocsp.pem")

    def proxy(environ, start_response):
        path = urlsplit(environ["PATH_INFO"]).path
        if path == "/intermediate.der":
            if error == "issuer_incomplete":
                data = (DIRECTORY / "intermediate.der").read_bytes()
                start_response("200 OK", [("Content-Length", str(len(data)))])
                return [data[:16]]
            start_response("200 OK", [])
            if error == "issuer_der":
                return [(DIRECTORY / "intermediate.der").read_bytes()[:16]]
            if error == "issuer_pem":
                return [b"-----BEGIN CERTIFICATE-----\ninvalid\n-----END CERTIFICATE-----"]
            if error == "issuer_version":
                # An unknown X.509 version cannot be encoded in the OCSP request.
                data = (DIRECTORY / "intermediate.der").read_bytes()
                return [data.replace(b"\xa0\x03\x02\x01\x02", b"\xa0\x03\x02\x01\x03", 1)]
            return [(DIRECTORY / "intermediate.pem").read_bytes()]

        body = environ["wsgi.input"].read(int(environ.get("CONTENT_LENGTH") or 0))
        if error == "expired":
            from datetime import datetime, timedelta, timezone

            from cryptography.hazmat.primitives import hashes
            from cryptography.hazmat.primitives.serialization import Encoding, load_pem_private_key

            now = datetime.now(timezone.utc)
            issued, expired = now - timedelta(hours=2), now - timedelta(hours=1)
            if path == "/intermediate.crl":
                issuer = load_certificate(DIRECTORY / "intermediate.pem")
                key = load_pem_private_key((DIRECTORY / "intermediate.key").read_bytes(), password=None)
                reply = (
                    x509.CertificateRevocationListBuilder()
                    .issuer_name(issuer.subject)
                    .last_update(issued)
                    .next_update(expired)
                    .sign(key, hashes.SHA256())
                )
            else:
                query = ocsp.load_der_ocsp_request(body)
                reply = sign(
                    leaf, this_update=issued, next_update=expired, algorithm=query.hash_algorithm, extensions=query.extensions
                )
            start_response("200 OK", [])
            return [reply.public_bytes(Encoding.DER)]
        if error in ("unknown", "try_later"):
            from cryptography.hazmat.primitives.serialization import Encoding

            if error == "unknown":
                query = ocsp.load_der_ocsp_request(body)
                reply = sign(leaf, ocsp.OCSPCertStatus.UNKNOWN, algorithm=query.hash_algorithm, extensions=query.extensions)
            else:
                reply = ocsp.OCSPResponseBuilder.build_unsuccessful(ocsp.OCSPResponseStatus.TRY_LATER)
            start_response("200 OK", [("Content-Type", "application/ocsp-response")])
            return [reply.public_bytes(Encoding.DER)]
        if error == "empty":
            start_response("204 No Content", [])
            return [b""]
        if error == "timeout":
            # The strict responder read timeout is one second.
            threading.Event().wait(1.5)
        if error in ("bad_gateway", "timeout"):
            start_response("502 Bad Gateway", [])
            return [b"Bad Gateway"]

        if path == "/intermediate.crl":
            data = (DIRECTORY / "intermediate.crl").read_bytes()
            signature = x509.load_der_x509_crl(data).signature
        else:
            conn = HTTPConnection("127.0.0.1", OCSP_PORT, timeout=2)
            try:
                conn.request("POST", "/", body, {"Content-Type": "application/ocsp-request"})
                data = conn.getresponse().read()
            finally:
                conn.close()
            signature = ocsp.load_der_ocsp_response(data).signature

        if error == "incomplete":
            start_response("200 OK", [("Content-Length", str(len(data)))])
            return [data[:16]]

        start_response("200 OK", [])
        if error == "truncated":
            return [data[:16]]
        if error == "error_with_answer":
            # Malformed OCSP reply with a TRY_LATER status and a signed answer.
            return [data.replace(b"\x0a\x01\x00", b"\x0a\x01\x03", 1)]
        if error == "unaligned":
            # Declare one unused bit in the DER signature BIT STRING.
            return [data.replace(b"\x00" + signature, b"\x01" + bytes(len(signature)), 1)]
        return [data.replace(signature, bytes([signature[0] ^ 1]) + signature[1:], 1)]

    with Server(application=proxy) as server:
        yield error, {"http": f"http://127.0.0.1:{server.port}"}


@pytest.fixture(scope="session")
def traefik_ca_bundle(requires_traefik_tls):
    return str(Path(__file__).resolve().parents[1] / "rootCA.pem")


@pytest.fixture(scope="session")
def traefik_resolver():
    host = os.environ.get("TRAEFIK_HTTPBIN_IPV4", "127.0.0.1")
    names = (
        "httpbin.local",
        "alt.httpbin.local",
        "good-ocsp.httpbin.local",
        "revoked-ocsp.httpbin.local",
        "good-crl.httpbin.local",
        "revoked-crl.httpbin.local",
        "127.0.0.1",
    )
    return "in-memory://default?" + "&".join(f"hosts={name}:{host}" for name in names)


@pytest.fixture(scope="session")
def local_httpbin(requires_traefik_http):
    return SimpleNamespace(
        http_url="http://httpbin.local:8888",
        https_url="https://httpbin.local:4443",
        http_alt_url="http://alt.httpbin.local:9999",
        https_alt_url="https://alt.httpbin.local:8754",
        websocket_url="wss://httpbin.local:4443/websocket/echo",
        sse_url="sse://httpbin.local:4443/sse",
    )


@pytest.fixture(scope="session")
def requires_wan() -> None:
    global _WAN_AVAILABLE

    if _WAN_AVAILABLE is not None:
        if _WAN_AVAILABLE is False:
            pytest.skip("Test requires a WAN access to httpbingo.org")
        return

    try:
        sock = socket.create_connection(("httpbingo.org", 443), timeout=1)
    except (ConnectionRefusedError, socket.gaierror, TimeoutError):
        _WAN_AVAILABLE = False
        pytest.skip("Test requires a WAN access to httpbingo.org")
    else:
        _WAN_AVAILABLE = True
        sock.close()
