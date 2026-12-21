from __future__ import annotations

import asyncio
import pickle
import sys
from contextlib import ExitStack, nullcontext

import pytest
from niquests.packages.urllib3.exceptions import SecurityWarning

import niquests
from niquests import AsyncSession, ConnectionError, Request, Session
from niquests.extensions.revocation import RevocationConfiguration, RevocationStrategy

from .revocation import CRL_URL, DIRECTORY, OCSP_URL

ROOT_CA = str(DIRECTORY / "root.pem")


def revocation_server(directory, name, requests_to_handle=1):
    import ssl
    from http.client import parse_headers

    from .testserver.server import Server

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(directory / f"{name}.fullchain.pem", directory / f"{name}.key")

    def handler(sock):
        sock.settimeout(5)
        with ExitStack() as stack:
            try:
                conn = stack.enter_context(context.wrap_socket(sock, server_side=True))
                request = stack.enter_context(conn.makefile("rb"))
                line = request.readline()
            except (ConnectionAbortedError, ConnectionResetError):
                # Rejecting a revoked certificate can abort the handshake on Windows.
                if name.startswith("revoked-"):
                    return b""
                raise
            if not line:
                return b""
            parse_headers(request)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
            return line

    return Server(handler, host="127.0.0.1", requests_to_handle=requests_to_handle)


@pytest.mark.usefixtures("requires_revocation_stack")
class TestCertificateRevocationList:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("client", ["sync", "async"])
    @pytest.mark.parametrize(
        "name, endpoint, reason",
        [
            ("good-ocsp", OCSP_URL, None),
            ("good-crl", CRL_URL, None),
            ("revoked-ocsp", OCSP_URL, "affiliation_changed"),
            ("revoked-crl", CRL_URL, "cessation_of_operation"),
        ],
    )
    async def test_api_shared_revocation_cache(self, client, name, endpoint, reason, revocation_requests, monkeypatch):
        monkeypatch.setenv("NIQUESTS_STRICT_OCSP", "1")
        # Async caches are task-local. Isolate the process-wide sync caches as well.
        if client == "sync":
            monkeypatch.setattr(niquests.api, "_SHARED_OCSP_CACHE", None)
            monkeypatch.setattr(niquests.api, "_SHARED_CRL_CACHE", None)
        tls = niquests.TLSConfiguration(assert_hostname=f"{name}.httpbin.local")
        server = revocation_server(DIRECTORY, name, requests_to_handle=2)
        with server as (host, port):
            url = f"https://{host}:{port}/"
            for _ in range(2):
                with pytest.raises(ConnectionError, match=reason) if reason else nullcontext():
                    if client == "sync":
                        response = niquests.get(url, verify=ROOT_CA, timeout=5, tls_configuration=tls)
                    else:
                        response = await niquests.aget(url, verify=ROOT_CA, timeout=5, tls_configuration=tls)
                    assert response.status_code == 200
                    assert response.ocsp_verified is True
                assert revocation_requests.count(endpoint) == 1
        assert server.handler_results == [b"" if reason else b"GET / HTTP/1.1\r\n"] * 2

    def test_prefer_crl_with_both_endpoints(self, tmp_path, traefik_resolver, revocation_requests):
        from datetime import datetime, timezone

        from cryptography.hazmat.primitives.serialization import load_pem_private_key

        from niquests.utils import is_ocsp_capable

        from .revocation.generate import issue_leaf
        from .revocation.ocsp_responder import load_certificate

        issuer = load_certificate(DIRECTORY / "intermediate.pem")
        key = load_pem_private_key((DIRECTORY / "intermediate.key").read_bytes(), password=None)
        now = datetime.now(timezone.utc)
        issue_leaf(tmp_path, "dual", issuer, key, serial_number=4000, now=now, include_ocsp=True, include_crl=True)

        with revocation_server(tmp_path, "dual") as (host, port):
            with Session(
                resolver=traefik_resolver + f"&hosts=dual.httpbin.local:{host}",
                verify=ROOT_CA,
                timeout=5,
                revocation_configuration=RevocationConfiguration(strategy=RevocationStrategy.PREFER_CRL, strict_mode=True),
            ) as session:
                response = session.get(f"https://dual.httpbin.local:{port}/")

        assert is_ocsp_capable(response.conn_info)
        assert response.ocsp_verified is True
        assert revocation_requests.count(CRL_URL) == 1
        assert OCSP_URL not in revocation_requests

    @pytest.mark.asyncio
    async def test_concurrent_checks_share_cache(self, traefik_resolver, revocation_requests):
        url = "https://good-crl.httpbin.local:4443/get"
        async with AsyncSession(resolver=traefik_resolver, verify=ROOT_CA, timeout=5) as session:
            responses = await asyncio.gather(session.get(url), session.get(url))
            assert all(response.ocsp_verified is True for response in responses)
            assert revocation_requests.count(CRL_URL) == 1

    def test_sync_pickled_session_after_revoked_redirect(self, traefik_resolver, revocation_requests, monkeypatch):
        good = "https://good-crl.httpbin.local:4443"
        revoked = "https://revoked-crl.httpbin.local:4443/get"
        with Session(resolver=traefik_resolver, verify=ROOT_CA, timeout=5, multiplexed=True) as session:
            response = session.get(f"{good}/redirect-to", params={"url": revoked})
            assert response.lazy
            with pytest.raises(ConnectionError, match="cessation_of_operation"):
                session.gather(response)
            data = pickle.dumps(session)

        # Restoring a session constructs a fresh resolver.
        monkeypatch.setenv("NIQUESTS_DNS_URL", traefik_resolver)
        with pickle.loads(data) as restored:
            response = restored.get(f"{good}/get")
            restored.gather(response)
            assert response.status_code == 200
            assert response.ocsp_verified is True
            with pytest.raises(ConnectionError, match="cessation_of_operation"):
                restored.get(revoked)
            assert revocation_requests.count(CRL_URL) == 1

    def test_sync_proxy_error(self, traefik_resolver, revocation_proxy):
        error, proxies = revocation_proxy
        url = "https://good-crl.httpbin.local:4443/get"
        with Session(
            resolver=traefik_resolver,
            verify=ROOT_CA,
            timeout=5,
            revocation_configuration=RevocationConfiguration(strategy=RevocationStrategy.PREFER_CRL, strict_mode=True),
        ) as session:
            if error == "bad_signature":
                with pytest.raises(ConnectionError, match="CRL response received has been tampered"):
                    session.get(url, proxies=proxies)
            else:
                with pytest.warns(SecurityWarning, match="timed out" if error == "timeout" else "via CRL"):
                    response = session.get(url, proxies=proxies)
                assert response.ocsp_verified is None
            if error.startswith("issuer_"):
                assert session._crl_cache.failure_count == 1
            assert len(session._crl_cache) == 0
            assert session.get(url).ocsp_verified is True

    @pytest.mark.asyncio
    async def test_async_pickled_session_after_revoked_redirect(self, traefik_resolver, revocation_requests, monkeypatch):
        good = "https://good-crl.httpbin.local:4443"
        revoked = "https://revoked-crl.httpbin.local:4443/get"
        async with AsyncSession(resolver=traefik_resolver, verify=ROOT_CA, timeout=5, multiplexed=True) as session:
            response = await session.get(f"{good}/redirect-to", params={"url": revoked})
            assert response.lazy
            with pytest.raises(ConnectionError, match="cessation_of_operation"):
                await session.gather(response)
            data = pickle.dumps(session)

        # Restoring a session constructs a fresh resolver.
        monkeypatch.setenv("NIQUESTS_DNS_URL", traefik_resolver)
        async with pickle.loads(data) as restored:
            response = await restored.get(f"{good}/get")
            await restored.gather(response)
            assert response.status_code == 200
            assert response.ocsp_verified is True
            with pytest.raises(ConnectionError, match="cessation_of_operation"):
                await restored.get(revoked)
            assert revocation_requests.count(CRL_URL) == 1

    @pytest.mark.asyncio
    async def test_cancel_revocation_check(self, traefik_resolver, pending_revocation_proxy):
        started, proxies = pending_revocation_proxy
        url = "https://good-crl.httpbin.local:4443/get"
        async with AsyncSession(
            resolver=traefik_resolver,
            verify=ROOT_CA,
            timeout=5,
            revocation_configuration=RevocationConfiguration(strict_mode=True),
        ) as session:
            task = asyncio.create_task(session.get(url, proxies=proxies))
            assert await asyncio.get_running_loop().run_in_executor(None, started.wait, 5)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert session._crl_cache.failure_count == 0
            assert len(session._crl_cache) == 0
            assert (await asyncio.wait_for(session.get(url), timeout=5)).ocsp_verified is True

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "revocation_proxy", ["incomplete", "issuer_incomplete"] if sys.version_info < (3, 10) else ["incomplete"], indirect=True
    )
    async def test_revocation_error_during_cancelled_task_cleanup(self, traefik_resolver, revocation_proxy):
        _, proxies = revocation_proxy
        started = asyncio.Event()
        async with AsyncSession(resolver=traefik_resolver, verify=ROOT_CA, timeout=5) as session:

            async def worker():
                # An interrupted transfer during cleanup chains the original cancellation.
                try:
                    started.set()
                    await asyncio.Event().wait()
                finally:
                    await session.get("https://good-crl.httpbin.local:4443/get", proxies=proxies)
                    pytest.fail("The interrupted download suppressed cancellation")

            task = asyncio.create_task(worker())
            await asyncio.wait_for(started.wait(), timeout=5)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert session._crl_cache.failure_count == 0

    @pytest.mark.asyncio
    async def test_async_proxy_error(self, traefik_resolver, revocation_proxy):
        error, proxies = revocation_proxy
        url = "https://good-crl.httpbin.local:4443/get"
        async with AsyncSession(
            resolver=traefik_resolver,
            verify=ROOT_CA,
            timeout=5,
            revocation_configuration=RevocationConfiguration(strategy=RevocationStrategy.PREFER_CRL, strict_mode=True),
        ) as session:
            if error == "bad_signature":
                with pytest.raises(ConnectionError, match="CRL response received has been tampered"):
                    await session.get(url, proxies=proxies)
            else:
                with pytest.warns(SecurityWarning, match="timed out" if error == "timeout" else "via CRL"):
                    response = await session.get(url, proxies=proxies)
                assert response.ocsp_verified is None
            if error == "timeout" or error.startswith("issuer_"):
                assert session._crl_cache.failure_count == 1
            assert len(session._crl_cache) == 0
            assert (await session.get(url)).ocsp_verified is True

    def test_sync_valid_ensure_cached(self, traefik_resolver, revocation_requests) -> None:
        with Session(
            resolver=traefik_resolver,
            verify=ROOT_CA,
            timeout=5,
            revocation_configuration=RevocationConfiguration(strict_mode=True),
        ) as session:
            url = "https://good-crl.httpbin.local:4443/get"
            for _ in range(2):
                response = session.get(url)
                assert response.status_code == 200
                assert response.ocsp_verified is True
            assert revocation_requests.count(CRL_URL) == 1
            assert session._ocsp_cache is None
            assert len(session._crl_cache) == 1

    @pytest.mark.asyncio
    async def test_async_valid_ensure_cached(self, traefik_resolver, revocation_requests) -> None:
        async with AsyncSession(
            resolver=traefik_resolver,
            verify=ROOT_CA,
            timeout=5,
            revocation_configuration=RevocationConfiguration(strict_mode=True),
        ) as session:
            url = "https://good-crl.httpbin.local:4443/get"
            for _ in range(2):
                response = await session.get(url)
                assert response.status_code == 200
                assert response.ocsp_verified is True
            assert revocation_requests.count(CRL_URL) == 1
            assert session._ocsp_cache is None
            assert len(session._crl_cache) == 1

    def test_sync_revoked_certificate(self, traefik_resolver, revocation_requests) -> None:
        with Session(
            resolver=traefik_resolver,
            verify=ROOT_CA,
            timeout=5,
            revocation_configuration=RevocationConfiguration(strict_mode=True),
        ) as session:
            for _ in range(2):
                with pytest.raises(ConnectionError, match=r"certificate has been revoked by issuer \(cessation_of_operation\)"):
                    session.get("https://revoked-crl.httpbin.local:4443/get")
            assert revocation_requests.count(CRL_URL) == 1
            assert session._ocsp_cache is None
            assert len(session._crl_cache) == 1

    @pytest.mark.asyncio
    async def test_async_revoked_certificate(self, traefik_resolver, revocation_requests) -> None:
        async with AsyncSession(
            resolver=traefik_resolver,
            verify=ROOT_CA,
            timeout=5,
            revocation_configuration=RevocationConfiguration(strict_mode=True),
        ) as session:

            async def check():
                with pytest.raises(ConnectionError, match=r"certificate has been revoked by issuer \(cessation_of_operation\)"):
                    await session.get("https://revoked-crl.httpbin.local:4443/get")

            await asyncio.gather(check(), check())
            await check()
            assert revocation_requests.count(CRL_URL) == 1
            assert session._ocsp_cache is None
            assert len(session._crl_cache) == 1

    def test_sync_verify_without_session_cache(self, traefik_resolver, revocation_requests):
        from niquests.extensions.revocation._crl import verify

        with Session(resolver=traefik_resolver, verify=ROOT_CA, timeout=5, revocation_configuration=None) as session:
            request = session.prepare_request(Request("GET", "https://good-crl.httpbin.local:4443/get"))
            verify(request)
            assert request.ocsp_verified is None

            other = session.get("https://good-ocsp.httpbin.local:4443/get")
            verify(other.request)
            assert other.ocsp_verified is None

            response = session.send(request)
            assert response.ocsp_verified is None
            verify(response.request, strict=True, timeout=2)
            assert response.ocsp_verified is True
            assert revocation_requests.count(CRL_URL) == 1

    @pytest.mark.asyncio
    async def test_async_verify_without_session_cache(self, traefik_resolver, revocation_requests):
        from niquests.extensions.revocation._crl._async import verify

        async with AsyncSession(resolver=traefik_resolver, verify=ROOT_CA, timeout=5, revocation_configuration=None) as session:
            request = session.prepare_request(Request("GET", "https://good-crl.httpbin.local:4443/get"))
            await verify(request)
            assert request.ocsp_verified is None

            other = await session.get("https://good-ocsp.httpbin.local:4443/get")
            await verify(other.request)
            assert other.ocsp_verified is None

            response = await session.send(request)
            assert response.ocsp_verified is None
            await verify(response.request, strict=True, timeout=2)
            assert response.ocsp_verified is True
            assert revocation_requests.count(CRL_URL) == 1

    def test_cache_expiry_and_capacity(self):
        from datetime import datetime, timedelta, timezone

        from cryptography import x509
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.serialization import Encoding, load_pem_private_key
        from qh3._hazmat import Certificate, CertificateRevocationList

        from niquests.extensions.revocation._crl import InMemoryRevocationList
        from niquests.extensions.revocation._crl._async import InMemoryRevocationList as AsyncInMemoryRevocationList

        from .revocation.ocsp_responder import load_certificate

        issuer = load_certificate(DIRECTORY / "intermediate.pem")
        key = load_pem_private_key((DIRECTORY / "intermediate.key").read_bytes(), password=None)
        leaf = Certificate(load_certificate(DIRECTORY / "good-crl.pem").public_bytes(Encoding.DER))
        ca = Certificate(issuer.public_bytes(Encoding.DER))
        now = datetime.now(timezone.utc)
        builder = x509.CertificateRevocationListBuilder().issuer_name(issuer.subject).last_update(now - timedelta(hours=2))

        def signed_list(hours):
            crl = builder.next_update(now + timedelta(hours=hours)).sign(key, hashes.SHA256())
            return CertificateRevocationList(crl.public_bytes(Encoding.DER))

        for cache_type in (InMemoryRevocationList, AsyncInMemoryRevocationList):
            cache = cache_type(max_size=2)
            cache.save(leaf, ca, signed_list(-1), CRL_URL)
            assert cache.check(CRL_URL) is None
            assert len(cache) == 0

            for hours in (1, 2, 3):
                cache.save(leaf, ca, signed_list(hours), f"{CRL_URL}?v={hours}")
            assert len(cache) == 2
            assert cache.check(f"{CRL_URL}?v=3") is not None
            assert cache.check(f"{CRL_URL}?v=1") is None
            assert cache.check(f"{CRL_URL}?v=2") is not None

            cache.save(leaf, ca, signed_list(-1), CRL_URL)
            cache.save(leaf, ca, signed_list(4), f"{CRL_URL}?v=4")
            assert cache.check(f"{CRL_URL}?v=3") is not None
            assert cache.check(f"{CRL_URL}?v=4") is not None
            assert len(cache) == 2

            # A restored entry with an empty distribution point must still be evictable.
            cache = cache_type(max_size=1)
            cache.save(leaf, ca, signed_list(1), "")
            cache = pickle.loads(pickle.dumps(cache))
            cache.save(leaf, ca, signed_list(2), CRL_URL)
            assert cache.check("") is None
            assert cache.check(CRL_URL) is not None

            state = cache.__getstate__()
            del state["_crl_endpoints"]
            with pytest.raises(OSError, match="unrecoverable state"):
                cache.__setstate__(state)

    def test_sync_failure_limit(self, traefik_resolver, revocation_requests):
        from niquests.extensions.revocation._crl import InMemoryRevocationList

        cache = InMemoryRevocationList()
        for _ in range(4):
            cache.incr_failure()
        url = "https://good-crl.httpbin.local:4443/get"
        config = RevocationConfiguration()
        with Session(resolver=traefik_resolver, verify=ROOT_CA, timeout=5, revocation_configuration=config) as session:
            session._crl_cache = pickle.loads(pickle.dumps(cache))
            assert session.get(url).ocsp_verified is None
            assert CRL_URL not in revocation_requests

            config.strict_mode = True
            assert session.get(url).ocsp_verified is True
            assert revocation_requests.count(CRL_URL) == 1
            assert session._crl_cache.failure_count == 0

            config.strict_mode = False
            for _ in range(4):
                session._crl_cache.incr_failure()
            with pytest.raises(ConnectionError, match="cessation_of_operation"):
                session.get("https://revoked-crl.httpbin.local:4443/get")
            assert revocation_requests.count(CRL_URL) == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize("revocation_proxy", ["incomplete"], indirect=True)
    async def test_async_failure_limit(self, traefik_resolver, revocation_proxy, revocation_requests):
        _, proxies = revocation_proxy
        url = "https://good-crl.httpbin.local:4443/get"
        config = RevocationConfiguration()
        async with AsyncSession(
            resolver=traefik_resolver, verify=ROOT_CA, timeout=5, revocation_configuration=config
        ) as session:
            for _ in range(4):
                assert (await session.get(url, proxies=proxies)).ocsp_verified is None
            assert session._crl_cache.failure_count == 4
            assert (await session.get(url)).ocsp_verified is None
            assert revocation_requests.count(CRL_URL) == 4

            config.strict_mode = True
            assert (await session.get(url)).ocsp_verified is True
            assert revocation_requests.count(CRL_URL) == 5
            assert session._crl_cache.failure_count == 0

            config.strict_mode = False
            for _ in range(4):
                session._crl_cache.incr_failure()
            with pytest.raises(ConnectionError, match="cessation_of_operation"):
                await session.get("https://revoked-crl.httpbin.local:4443/get")
            assert revocation_requests.count(CRL_URL) == 5
