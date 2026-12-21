from __future__ import annotations

import asyncio
import pickle

import pytest
from niquests.packages.urllib3.exceptions import SecurityWarning

from niquests import AsyncSession, ConnectionError, Session
from niquests.extensions.revocation import RevocationConfiguration, RevocationStrategy

from .revocation import CRL_URL, DIRECTORY

ROOT_CA = str(DIRECTORY / "root.pem")


@pytest.mark.usefixtures("requires_revocation_stack")
class TestCertificateRevocationList:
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
            if error == "timeout":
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
            for _ in range(2):
                with pytest.raises(ConnectionError, match=r"certificate has been revoked by issuer \(cessation_of_operation\)"):
                    await session.get("https://revoked-crl.httpbin.local:4443/get")
            assert revocation_requests.count(CRL_URL) == 1
            assert session._ocsp_cache is None
            assert len(session._crl_cache) == 1
