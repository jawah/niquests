from __future__ import annotations

import asyncio
import pickle
import sys

import pytest
from niquests.packages.urllib3.exceptions import SecurityWarning

from niquests import AsyncSession, Request, Session
from niquests.exceptions import ConnectionError
from niquests.extensions.revocation import RevocationConfiguration, RevocationStrategy

from .revocation import DIRECTORY, ISSUER_URL, OCSP_URL

OCSP_CASES = [("unknown", False), ("unknown", True), ("try_later", True), ("error_with_answer", True)]
if sys.version_info < (3, 10):
    OCSP_CASES.append(("issuer_version", True))

ROOT_CA = str(DIRECTORY / "root.pem")


@pytest.mark.usefixtures("requires_revocation_stack")
class TestOnlineCertificateRevocationProtocol:
    def test_sync_cache_eviction(self, traefik_resolver, revocation_requests):
        from niquests.extensions.revocation._ocsp import InMemoryRevocationStatus

        good = "https://good-ocsp.httpbin.local:4443/get"
        revoked = "https://revoked-ocsp.httpbin.local:4443/get"
        with Session(resolver=traefik_resolver, verify=ROOT_CA, timeout=5) as session:
            session._ocsp_cache = InMemoryRevocationStatus(max_size=1)
            assert session.get(good).ocsp_verified is True
            with pytest.raises(ConnectionError, match="affiliation_changed"):
                session.get(revoked)
            assert session.get(good).ocsp_verified is True
            assert len(session._ocsp_cache) == 1
            assert revocation_requests.count(OCSP_URL) == 3

    @pytest.mark.asyncio
    async def test_async_cache_eviction(self, traefik_resolver, revocation_requests):
        from niquests.extensions.revocation._ocsp._async import InMemoryRevocationStatus

        good = "https://good-ocsp.httpbin.local:4443/get"
        revoked = "https://revoked-ocsp.httpbin.local:4443/get"
        async with AsyncSession(resolver=traefik_resolver, verify=ROOT_CA, timeout=5) as session:
            session._ocsp_cache = InMemoryRevocationStatus(max_size=1)
            assert (await session.get(good)).ocsp_verified is True
            with pytest.raises(ConnectionError, match="affiliation_changed"):
                await session.get(revoked)
            assert (await session.get(good)).ocsp_verified is True
            assert len(session._ocsp_cache) == 1
            assert revocation_requests.count(OCSP_URL) == 3

    @pytest.mark.asyncio
    async def test_concurrent_checks_share_cache(self, traefik_resolver, revocation_requests):
        url = "https://good-ocsp.httpbin.local:4443/get"
        async with AsyncSession(resolver=traefik_resolver, verify=ROOT_CA, timeout=5) as session:
            responses = await asyncio.gather(session.get(url), session.get(url))
            assert all(response.ocsp_verified is True for response in responses)
            assert revocation_requests.count(OCSP_URL) == 1

    def test_sync_pickled_session_after_revoked_redirect(self, traefik_resolver, revocation_requests, monkeypatch):
        good = "https://good-ocsp.httpbin.local:4443"
        revoked = "https://revoked-ocsp.httpbin.local:4443/get"
        with Session(resolver=traefik_resolver, verify=ROOT_CA, timeout=5, multiplexed=True) as session:
            response = session.get(f"{good}/redirect-to", params={"url": revoked})
            assert response.lazy
            with pytest.raises(ConnectionError, match="affiliation_changed"):
                session.gather(response)
            data = pickle.dumps(session)

        # Restoring a session constructs a fresh resolver.
        monkeypatch.setenv("NIQUESTS_DNS_URL", traefik_resolver)
        with pickle.loads(data) as restored:
            response = restored.get(f"{good}/get")
            restored.gather(response)
            assert response.status_code == 200
            assert response.ocsp_verified is True
            with pytest.raises(ConnectionError, match="affiliation_changed"):
                restored.get(revoked)
            assert revocation_requests.count(OCSP_URL) == 2

    def test_sync_proxy_error(self, traefik_resolver, revocation_proxy):
        error, proxies = revocation_proxy
        url = "https://good-ocsp.httpbin.local:4443/get"
        with Session(
            resolver=traefik_resolver,
            verify=ROOT_CA,
            timeout=5,
            revocation_configuration=RevocationConfiguration(strategy=RevocationStrategy.PREFER_CRL, strict_mode=True),
        ) as session:
            if error == "bad_signature":
                with pytest.raises(ConnectionError, match="OCSP response received has been tampered"):
                    session.get(url, proxies=proxies)
            else:
                with pytest.warns(SecurityWarning, match="timed out" if error == "timeout" else "via OCSP"):
                    response = session.get(url, proxies=proxies)
                assert response.ocsp_verified is None
            if error.startswith("issuer_"):
                assert session._ocsp_cache.failure_count == 1
            assert len(session._ocsp_cache) == 0
            assert session.get(url).ocsp_verified is True

    @pytest.mark.asyncio
    async def test_async_pickled_session_after_revoked_redirect(self, traefik_resolver, revocation_requests, monkeypatch):
        good = "https://good-ocsp.httpbin.local:4443"
        revoked = "https://revoked-ocsp.httpbin.local:4443/get"
        async with AsyncSession(resolver=traefik_resolver, verify=ROOT_CA, timeout=5, multiplexed=True) as session:
            response = await session.get(f"{good}/redirect-to", params={"url": revoked})
            assert response.lazy
            with pytest.raises(ConnectionError, match="affiliation_changed"):
                await session.gather(response)
            data = pickle.dumps(session)

        # Restoring a session constructs a fresh resolver.
        monkeypatch.setenv("NIQUESTS_DNS_URL", traefik_resolver)
        async with pickle.loads(data) as restored:
            response = await restored.get(f"{good}/get")
            await restored.gather(response)
            assert response.status_code == 200
            assert response.ocsp_verified is True
            with pytest.raises(ConnectionError, match="affiliation_changed"):
                await restored.get(revoked)
            assert revocation_requests.count(OCSP_URL) == 2

    @pytest.mark.asyncio
    async def test_cancel_revocation_check(self, traefik_resolver, pending_revocation_proxy):
        started, proxies = pending_revocation_proxy
        url = "https://good-ocsp.httpbin.local:4443/get"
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
            assert session._ocsp_cache.failure_count == 0
            assert len(session._ocsp_cache) == 0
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
                    await session.get("https://good-ocsp.httpbin.local:4443/get", proxies=proxies)
                    pytest.fail("The interrupted download suppressed cancellation")

            task = asyncio.create_task(worker())
            await asyncio.wait_for(started.wait(), timeout=5)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert session._ocsp_cache.failure_count == 0

    @pytest.mark.asyncio
    async def test_async_proxy_error(self, traefik_resolver, revocation_proxy):
        error, proxies = revocation_proxy
        url = "https://good-ocsp.httpbin.local:4443/get"
        async with AsyncSession(
            resolver=traefik_resolver,
            verify=ROOT_CA,
            timeout=5,
            revocation_configuration=RevocationConfiguration(strategy=RevocationStrategy.PREFER_CRL, strict_mode=True),
        ) as session:
            if error == "bad_signature":
                with pytest.raises(ConnectionError, match="OCSP response received has been tampered"):
                    await session.get(url, proxies=proxies)
            else:
                with pytest.warns(SecurityWarning, match="timed out" if error == "timeout" else "via OCSP"):
                    response = await session.get(url, proxies=proxies)
                assert response.ocsp_verified is None
            if error == "timeout" or error.startswith("issuer_"):
                assert session._ocsp_cache.failure_count == 1
            assert len(session._ocsp_cache) == 0
            assert (await session.get(url)).ocsp_verified is True

    def test_sync_revoked_certificate(self, traefik_resolver, revocation_requests, ocsp_records) -> None:
        from niquests.extensions.revocation._ocsp import InMemoryRevocationStatus

        with Session(
            resolver=traefik_resolver,
            verify=ROOT_CA,
            timeout=5,
            revocation_configuration=RevocationConfiguration(strict_mode=True),
        ) as session:
            session._ocsp_cache = InMemoryRevocationStatus(max_size=2)
            for record in ocsp_records[1:3]:
                session._ocsp_cache.save(*record)
                with pytest.raises(ConnectionError, match=r"certificate has been revoked by issuer \(affiliation_changed\)"):
                    session.get("https://revoked-ocsp.httpbin.local:4443/get")
            assert revocation_requests.count(OCSP_URL) == 1
            assert len(session._ocsp_cache) == 2

    def test_sync_valid_ensure_cached(self, traefik_resolver, revocation_requests) -> None:
        with Session(
            resolver=traefik_resolver,
            verify=ROOT_CA,
            timeout=5,
            revocation_configuration=RevocationConfiguration(strict_mode=True),
        ) as session:
            url = "https://good-ocsp.httpbin.local:4443/get"
            for _ in range(2):
                response = session.get(url)
                assert response.status_code == 200
                assert response.ocsp_verified is True
            assert revocation_requests.count(OCSP_URL) == 1
            assert len(session._ocsp_cache) == 1

    @pytest.mark.asyncio
    async def test_async_revoked_certificate(self, traefik_resolver, revocation_requests, ocsp_records) -> None:
        from niquests.extensions.revocation._ocsp._async import InMemoryRevocationStatus

        async with AsyncSession(
            resolver=traefik_resolver,
            verify=ROOT_CA,
            timeout=5,
            revocation_configuration=RevocationConfiguration(strict_mode=True),
        ) as session:
            session._ocsp_cache = InMemoryRevocationStatus(max_size=2)

            async def check():
                with pytest.raises(ConnectionError, match=r"certificate has been revoked by issuer \(affiliation_changed\)"):
                    await session.get("https://revoked-ocsp.httpbin.local:4443/get")

            await asyncio.gather(check(), check())
            for record in ocsp_records[1:3]:
                session._ocsp_cache.save(*record)
            await check()
            assert revocation_requests.count(OCSP_URL) == 1
            assert len(session._ocsp_cache) == 2

    @pytest.mark.asyncio
    async def test_async_valid_ensure_cached(self, traefik_resolver, revocation_requests) -> None:
        async with AsyncSession(
            resolver=traefik_resolver,
            verify=ROOT_CA,
            timeout=5,
            revocation_configuration=RevocationConfiguration(strict_mode=True),
        ) as session:
            url = "https://good-ocsp.httpbin.local:4443/get"
            for _ in range(2):
                response = await session.get(url)
                assert response.status_code == 200
                assert response.ocsp_verified is True
            assert revocation_requests.count(OCSP_URL) == 1
            assert len(session._ocsp_cache) == 1

    def test_sync_verify_without_session_cache(self, traefik_resolver, revocation_requests):
        from niquests.extensions.revocation._ocsp import verify

        with Session(resolver=traefik_resolver, verify=ROOT_CA, timeout=5, revocation_configuration=None) as session:
            request = session.prepare_request(Request("GET", "https://good-ocsp.httpbin.local:4443/get"))
            verify(request)
            assert request.ocsp_verified is None

            other = session.get("https://good-crl.httpbin.local:4443/get")
            verify(other.request)
            assert other.ocsp_verified is None

            response = session.send(request)
            assert response.ocsp_verified is None
            verify(response.request, strict=True, timeout=2)
            assert response.ocsp_verified is True
            assert revocation_requests.count(OCSP_URL) == 1

    @pytest.mark.asyncio
    async def test_async_verify_without_session_cache(self, traefik_resolver, revocation_requests):
        from niquests.extensions.revocation._ocsp._async import verify

        async with AsyncSession(resolver=traefik_resolver, verify=ROOT_CA, timeout=5, revocation_configuration=None) as session:
            request = session.prepare_request(Request("GET", "https://good-ocsp.httpbin.local:4443/get"))
            await verify(request)
            assert request.ocsp_verified is None

            other = await session.get("https://good-crl.httpbin.local:4443/get")
            await verify(other.request)
            assert other.ocsp_verified is None

            response = await session.send(request)
            assert response.ocsp_verified is None
            await verify(response.request, strict=True, timeout=2)
            assert response.ocsp_verified is True
            assert revocation_requests.count(OCSP_URL) == 1

    @pytest.mark.parametrize("revocation_proxy, strict", OCSP_CASES, indirect=["revocation_proxy"])
    def test_sync_ocsp_status(self, traefik_resolver, revocation_requests, revocation_proxy, strict):
        status, proxies = revocation_proxy
        url = "https://good-ocsp.httpbin.local:4443/get"
        with Session(
            resolver=traefik_resolver,
            verify=ROOT_CA,
            timeout=5,
            # HTTP/3 supplies the issuer directly, bypassing the second download.
            disable_http3=status == "issuer_version",
            revocation_configuration=RevocationConfiguration(strict_mode=strict),
        ) as session:
            if status == "error_with_answer":
                from niquests.extensions.revocation._ocsp import InMemoryRevocationStatus

                session._ocsp_cache = InMemoryRevocationStatus(max_size=1)
                with pytest.warns(SecurityWarning, match="OCSP Server Status"):
                    response = session.get(url, proxies=proxies)
                assert response.ocsp_verified is None
                with pytest.raises(ConnectionError, match="affiliation_changed"):
                    session.get("https://revoked-ocsp.httpbin.local:4443/get")
                assert session.get(url).ocsp_verified is True
                return

            if status != "unknown":
                message = "failed to assemble" if status == "issuer_version" else "parser failed"
                with pytest.warns(SecurityWarning, match=message):
                    response = session.get(url, proxies=proxies)
                assert response.ocsp_verified is None
                assert len(session._ocsp_cache) == 0
                assert session.get(url).ocsp_verified is True
                if status == "issuer_version":
                    assert revocation_requests.count(ISSUER_URL) == 2
                    assert revocation_requests.count(OCSP_URL) == 1
                return

            for _ in range(2):
                if strict:
                    with pytest.raises(ConnectionError, match="issuer does not know"):
                        session.get(url, proxies=proxies)
                else:
                    response = session.get(url, proxies=proxies)
                    assert response.status_code == 200
                    assert response.ocsp_verified is False
            assert revocation_requests.count(OCSP_URL) == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize("revocation_proxy, strict", OCSP_CASES, indirect=["revocation_proxy"])
    async def test_async_ocsp_status(self, traefik_resolver, revocation_requests, revocation_proxy, strict):
        status, proxies = revocation_proxy
        url = "https://good-ocsp.httpbin.local:4443/get"
        async with AsyncSession(
            resolver=traefik_resolver,
            verify=ROOT_CA,
            timeout=5,
            # HTTP/3 supplies the issuer directly, bypassing the second download.
            disable_http3=status == "issuer_version",
            revocation_configuration=RevocationConfiguration(strict_mode=strict),
        ) as session:
            if status == "error_with_answer":
                from niquests.extensions.revocation._ocsp._async import InMemoryRevocationStatus

                session._ocsp_cache = InMemoryRevocationStatus(max_size=1)
                with pytest.warns(SecurityWarning, match="OCSP Server Status"):
                    response = await session.get(url, proxies=proxies)
                assert response.ocsp_verified is None
                with pytest.raises(ConnectionError, match="affiliation_changed"):
                    await session.get("https://revoked-ocsp.httpbin.local:4443/get")
                assert (await session.get(url)).ocsp_verified is True
                return

            if status != "unknown":
                message = "failed to assemble" if status == "issuer_version" else "parser failed"
                with pytest.warns(SecurityWarning, match=message):
                    response = await session.get(url, proxies=proxies)
                assert response.ocsp_verified is None
                assert len(session._ocsp_cache) == 0
                assert (await session.get(url)).ocsp_verified is True
                if status == "issuer_version":
                    assert revocation_requests.count(ISSUER_URL) == 2
                    assert revocation_requests.count(OCSP_URL) == 1
                return

            async def check():
                if strict:
                    with pytest.raises(ConnectionError, match="issuer does not know"):
                        await session.get(url, proxies=proxies)
                else:
                    response = await session.get(url, proxies=proxies)
                    assert response.status_code == 200
                    assert response.ocsp_verified is False

            await asyncio.gather(check(), check())
            await check()
            assert revocation_requests.count(OCSP_URL) == 1

    @pytest.fixture(scope="module")
    def ocsp_records(self, tmp_path_factory, requires_revocation_stack):
        from datetime import datetime, timedelta, timezone

        from cryptography.hazmat.primitives.serialization import Encoding, load_pem_private_key
        from qh3._hazmat import Certificate, OCSPResponse

        from .revocation.generate import issue_leaf
        from .revocation.ocsp_responder import load_certificate, response_signer

        directory = tmp_path_factory.mktemp("ocsp")
        issuer = load_certificate(DIRECTORY / "intermediate.pem")
        key = load_pem_private_key((DIRECTORY / "intermediate.key").read_bytes(), password=None)
        ca = Certificate(issuer.public_bytes(Encoding.DER))
        sign = response_signer(DIRECTORY)
        now = datetime.now(timezone.utc)
        records = []
        # The first reply has expired. Ten distinct fresh replies reach the rate limit.
        for hours in (-1, *range(1, 11)):
            leaf = issue_leaf(directory, f"cache-{hours}", issuer, key, serial_number=3000 + hours, now=now, include_ocsp=True)
            reply = sign(leaf, this_update=now - timedelta(hours=2), next_update=now + timedelta(hours=hours))
            records.append((Certificate(leaf.public_bytes(Encoding.DER)), ca, OCSPResponse(reply.public_bytes(Encoding.DER))))
        return records

    def test_cache_expiry_and_capacity(self, ocsp_records):
        from niquests.extensions.revocation._ocsp import InMemoryRevocationStatus
        from niquests.extensions.revocation._ocsp._async import InMemoryRevocationStatus as AsyncInMemoryRevocationStatus

        expired, *fresh = ocsp_records
        for cache_type in (InMemoryRevocationStatus, AsyncInMemoryRevocationStatus):
            cache = cache_type(max_size=2)
            cache.save(*expired)
            assert cache.check(expired[0]) is None
            assert len(cache) == 0

            for record in fresh[:3]:
                cache.save(*record)
            assert len(cache) == 2
            assert cache.check(fresh[2][0]) is not None
            assert cache.check(fresh[0][0]) is None
            assert cache.check(fresh[1][0]) is not None

            # An expired entry must leave before a live entry, regardless of insertion order.
            cache.save(*expired)
            cache.save(*fresh[3])
            assert cache.check(fresh[2][0]) is not None
            assert cache.check(fresh[3][0]) is not None
            assert len(cache) == 2

            assert cache.support_pickle()
            state = cache.__getstate__()
            del state["_issuers_map"]
            with pytest.raises(OSError, match="unrecoverable state"):
                cache.__setstate__(state)

    def test_unknown_cache_lifetime(self, ocsp_records):
        from datetime import datetime, timedelta, timezone
        from time import time

        from cryptography.hazmat.primitives.serialization import Encoding
        from cryptography.x509 import ocsp
        from qh3._hazmat import Certificate, OCSPResponse

        from niquests.extensions.revocation._ocsp import InMemoryRevocationStatus
        from niquests.extensions.revocation._ocsp._async import InMemoryRevocationStatus as AsyncInMemoryRevocationStatus

        from .revocation.ocsp_responder import load_certificate, response_signer

        leaf = load_certificate(DIRECTORY / "good-ocsp.pem")
        peer = Certificate(leaf.public_bytes(Encoding.DER))
        issuer = Certificate(load_certificate(DIRECTORY / "intermediate.pem").public_bytes(Encoding.DER))
        sign = response_signer(DIRECTORY)
        now = datetime.now(timezone.utc)

        def unknown(hours):
            reply = sign(
                leaf,
                ocsp.OCSPCertStatus.UNKNOWN,
                this_update=now - timedelta(hours=2),
                next_update=now + timedelta(hours=hours),
            )
            return OCSPResponse(reply.public_bytes(Encoding.DER))

        for cache_type in (InMemoryRevocationStatus, AsyncInMemoryRevocationStatus):
            cache = cache_type()
            cache.save(peer, issuer, unknown(-1))
            assert cache.check(peer) is None

            before = time()
            cache.save(peer, issuer, unknown(2))
            restored = pickle.loads(pickle.dumps(cache))
            assert restored.check(peer) is not None
            state = restored.__getstate__()
            assert state["_unknown_until"] == cache.__getstate__()["_unknown_until"]
            fingerprint, deadline = next(iter(state["_unknown_until"].items()))
            assert before + 3600 <= deadline <= time() + 3600

            # Restore a cache saved an hour ago, then one from before UNKNOWN had a TTL.
            state["_unknown_until"][fingerprint] -= 3600
            restored.__setstate__(state)
            assert restored.check(peer) is None
            del state["_unknown_until"]
            restored.__setstate__(state)
            assert restored.check(peer) is None

            # UNKNOWN expires at one hour even when the signed nextUpdate is later.
            cache = cache_type(max_size=2)
            cache.save(*ocsp_records[2])
            cache.save(peer, issuer, unknown(4))
            cache.save(*ocsp_records[3])
            assert cache.check(peer) is None
            assert cache.check(ocsp_records[2][0]) is not None

    def test_rate_limit_resets(self, ocsp_records):
        from time import monotonic

        from niquests.extensions.revocation._ocsp import InMemoryRevocationStatus
        from niquests.extensions.revocation._ocsp._async import InMemoryRevocationStatus as AsyncInMemoryRevocationStatus

        for cache_type in (InMemoryRevocationStatus, AsyncInMemoryRevocationStatus):
            cache = cache_type()
            for _ in range(2):
                start = monotonic()
                for record in ocsp_records[1:10]:
                    cache.save(*record)
                assert not cache.hold
                assert cache.rate() <= 1.0
                cache.save(*ocsp_records[10])
                assert cache.hold
                assert start + 60 <= cache._hold_until <= monotonic() + 60
                cache._hold_until -= 60
                assert not cache.hold

            # Restoring ten entries must not count as ten new requests.
            restored = pickle.loads(pickle.dumps(cache))
            assert not restored.hold
            assert restored.rate() == 0

    def test_sync_rate_limit(self, traefik_resolver, revocation_requests, ocsp_records):
        from niquests.extensions.revocation._ocsp import InMemoryRevocationStatus

        url = "https://good-ocsp.httpbin.local:4443/get"
        config = RevocationConfiguration()
        with Session(resolver=traefik_resolver, verify=ROOT_CA, timeout=5, revocation_configuration=config) as session:
            session._ocsp_cache = InMemoryRevocationStatus()
            for record in ocsp_records[1:]:
                session._ocsp_cache.save(*record)
            assert session.get(url).ocsp_verified is None
            assert session._ocsp_cache.hold
            assert OCSP_URL not in revocation_requests

            config.strict_mode = True
            assert session.get(url).ocsp_verified is True
            assert revocation_requests.count(OCSP_URL) == 1
            config.strict_mode = False
            assert session.get(url).ocsp_verified is True
            assert session._ocsp_cache.hold
            assert revocation_requests.count(OCSP_URL) == 1

            # Expire the cooldown without delaying the suite for a minute.
            session._ocsp_cache._hold_until -= 60
            assert not session._ocsp_cache.hold
            with pytest.raises(ConnectionError, match="affiliation_changed"):
                session.get("https://revoked-ocsp.httpbin.local:4443/get")
            assert revocation_requests.count(OCSP_URL) == 2
            assert not session._ocsp_cache.hold

    @pytest.mark.asyncio
    async def test_async_rate_limit(self, traefik_resolver, revocation_requests, ocsp_records):
        from niquests.extensions.revocation._ocsp._async import InMemoryRevocationStatus

        url = "https://good-ocsp.httpbin.local:4443/get"
        config = RevocationConfiguration()
        async with AsyncSession(
            resolver=traefik_resolver, verify=ROOT_CA, timeout=5, revocation_configuration=config
        ) as session:
            session._ocsp_cache = InMemoryRevocationStatus()
            for record in ocsp_records[1:]:
                session._ocsp_cache.save(*record)
            assert (await session.get(url)).ocsp_verified is None
            assert session._ocsp_cache.hold
            assert OCSP_URL not in revocation_requests

            config.strict_mode = True
            assert (await session.get(url)).ocsp_verified is True
            assert revocation_requests.count(OCSP_URL) == 1
            config.strict_mode = False
            assert (await session.get(url)).ocsp_verified is True
            assert session._ocsp_cache.hold
            assert revocation_requests.count(OCSP_URL) == 1

            # Expire the cooldown without delaying the suite for a minute.
            session._ocsp_cache._hold_until -= 60
            assert not session._ocsp_cache.hold
            with pytest.raises(ConnectionError, match="affiliation_changed"):
                await session.get("https://revoked-ocsp.httpbin.local:4443/get")
            assert revocation_requests.count(OCSP_URL) == 2
            assert not session._ocsp_cache.hold

    @pytest.mark.parametrize("revocation_proxy", ["incomplete"], indirect=True)
    def test_sync_cached_revocation_after_failures(self, traefik_resolver, revocation_proxy, revocation_requests):
        _, proxies = revocation_proxy
        good = "https://good-ocsp.httpbin.local:4443/get"
        revoked = "https://revoked-ocsp.httpbin.local:4443/get"
        with Session(resolver=traefik_resolver, verify=ROOT_CA, timeout=5) as session:
            with pytest.raises(ConnectionError, match="affiliation_changed"):
                session.get(revoked)
            for _ in range(4):
                assert session.get(good, proxies=proxies).ocsp_verified is None
            assert session._ocsp_cache.failure_count == 4
            assert session.get(good).ocsp_verified is None
            assert revocation_requests.count(OCSP_URL) == 5
            with pytest.raises(ConnectionError, match="affiliation_changed"):
                session.get(revoked)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("revocation_proxy", ["incomplete"], indirect=True)
    async def test_async_cached_revocation_after_failures(self, traefik_resolver, revocation_proxy, revocation_requests):
        _, proxies = revocation_proxy
        good = "https://good-ocsp.httpbin.local:4443/get"
        revoked = "https://revoked-ocsp.httpbin.local:4443/get"
        async with AsyncSession(resolver=traefik_resolver, verify=ROOT_CA, timeout=5) as session:
            with pytest.raises(ConnectionError, match="affiliation_changed"):
                await session.get(revoked)
            for _ in range(4):
                assert (await session.get(good, proxies=proxies)).ocsp_verified is None
            assert session._ocsp_cache.failure_count == 4
            assert (await session.get(good)).ocsp_verified is None
            assert revocation_requests.count(OCSP_URL) == 5
            with pytest.raises(ConnectionError, match="affiliation_changed"):
                await session.get(revoked)
