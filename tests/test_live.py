from __future__ import annotations

import os
import socket
from unittest.mock import MagicMock, patch
from urllib.parse import urlsplit

import pytest
from niquests.packages.urllib3.exceptions import InsecureRequestWarning

from niquests import AsyncSession, Session
from niquests._compat import HAS_LEGACY_URLLIB3
from niquests.exceptions import ConnectionError
from niquests.utils import create_async_resolver, create_resolver, is_ipv4_address, is_ipv6_address

if not HAS_LEGACY_URLLIB3:
    from urllib3 import AsyncResolverDescription, HttpVersion, ResolverDescription
else:
    from urllib3_future import AsyncResolverDescription, HttpVersion, ResolverDescription

try:
    import qh3
except ImportError:
    qh3 = None


@pytest.fixture(scope="module")
def doh_url():
    from flask import Flask, request
    from pytest_httpbin.serve import SecureServer

    app = Flask(__name__)

    @app.route("/resolve")
    def resolve():
        name = request.args["name"]
        record = {"name": name, "type": int(request.args["type"])}
        if name != "niquests.test":
            return {"Status": 3, "Question": [record]}
        answers = [{**record, "TTL": 60, "data": "127.0.0.1"}] if record["type"] == 1 else []
        return {"Status": 0, "Question": [record], "Answer": answers}

    with SecureServer(application=app) as server:
        yield f"doh://127.0.0.1:{server.port}/resolve?verify=false"


class TestResolvers:
    @pytest.fixture(params=("empty", "urls", "description", "descriptions"))
    def local_resolver(self, request, httpbin, monkeypatch):
        monkeypatch.setenv("NIQUESTS_DNS_URL", "in-memory://default?hosts=other.test:127.0.0.1")
        host = "localhost" if request.param == "empty" else "niquests.test"
        url = f"http://{host}:{urlsplit(httpbin()).port}/headers"
        memory = "in-memory://default?hosts=niquests.test:127.0.0.1"
        system = "system://default?hosts=localhost"

        def configure(description):
            if request.param == "empty":
                return []
            if request.param == "urls":
                return [system, memory]
            if request.param == "description":
                return description.from_url(memory)
            return [description.from_url(system), description.from_url(memory)]

        return url, configure

    def test_local_resolver(self, local_resolver):
        url, configure = local_resolver
        with Session(resolver=configure(ResolverDescription), disable_ipv6=True) as s:
            s.trust_env = False
            r = s.get(url)
            assert r.json()["headers"]["Host"] == urlsplit(url).netloc
            assert r.conn_info.destination_address[0] == "127.0.0.1"

    @pytest.mark.asyncio
    async def test_async_local_resolver(self, local_resolver):
        url, configure = local_resolver
        async with AsyncSession(resolver=configure(AsyncResolverDescription), disable_ipv6=True) as s:
            s.trust_env = False
            r = await s.get(url)
            assert r.json()["headers"]["Host"] == urlsplit(url).netloc
            assert r.conn_info.destination_address[0] == "127.0.0.1"

    @pytest.fixture(params=("environment", "mixed"))
    def doh_resolver(self, request, doh_url, monkeypatch):
        if request.param == "environment":
            monkeypatch.setenv("NIQUESTS_DNS_URL", doh_url)
            return lambda description: None
        return lambda description: [
            description.from_url("in-memory://default?hosts=other.test:127.0.0.1"),
            "system://default?hosts=localhost",
            doh_url,
        ]

    def test_dns_over_https(self, doh_resolver):
        with Session(resolver=doh_resolver(ResolverDescription)) as s:
            with pytest.warns(InsecureRequestWarning):
                records = s.resolver.getaddrinfo("niquests.test", 443, socket.AF_INET, socket.SOCK_STREAM)
            assert records[0][4] == ("127.0.0.1", 443)

    @pytest.mark.asyncio
    async def test_async_dns_over_https(self, doh_resolver):
        async with AsyncSession(resolver=doh_resolver(AsyncResolverDescription)) as s:
            with pytest.warns(InsecureRequestWarning):
                records = await s.resolver.getaddrinfo("niquests.test", 443, socket.AF_INET, socket.SOCK_STREAM)
            assert records[0][4] == ("127.0.0.1", 443)

    @pytest.fixture(params=("url", "urls"))
    def doh_origin(self, request, doh_url, httpbin):
        resolver = doh_url if request.param == "url" else ["system://default?hosts=localhost", doh_url]
        return f"http://niquests.test:{urlsplit(httpbin()).port}/headers", resolver

    def test_request_over_doh(self, doh_origin):
        url, resolver = doh_origin
        with Session(resolver=resolver, disable_ipv6=True) as s:
            s.trust_env = False
            with pytest.warns(InsecureRequestWarning):
                r = s.get(url)
            assert r.json()["headers"]["Host"] == urlsplit(url).netloc
            assert r.conn_info.destination_address[0] == "127.0.0.1"

    @pytest.mark.asyncio
    async def test_async_request_over_doh(self, doh_origin):
        url, resolver = doh_origin
        async with AsyncSession(resolver=resolver, disable_ipv6=True) as s:
            s.trust_env = False
            with pytest.warns(InsecureRequestWarning):
                r = await s.get(url)
            assert r.json()["headers"]["Host"] == urlsplit(url).netloc
            assert r.conn_info.destination_address[0] == "127.0.0.1"

    def test_recycle_external_resolver(self, httpbin):
        url = f"http://niquests.test:{urlsplit(httpbin()).port}/headers"
        resolver = create_resolver("in-memory://default?hosts=niquests.test:127.0.0.1")
        with Session(resolver=resolver, disable_ipv6=True) as s:
            s.trust_env = False
            assert s.get(url).status_code == 200
        assert resolver.is_available()

        with Session(resolver=resolver, disable_ipv6=True) as s:
            s.trust_env = False
            assert s.get(url).status_code == 200
            resolver.close()
            with pytest.warns(UserWarning, match="externally instantiated resolver was closed"):
                r = s.get(url)
            assert r.json()["headers"]["Host"] == urlsplit(url).netloc
            assert s.resolver is not resolver
            assert not resolver.is_available()
        assert not s.resolver.is_available()

    @pytest.mark.asyncio
    async def test_async_recycle_external_resolver(self, httpbin):
        url = f"http://niquests.test:{urlsplit(httpbin()).port}/headers"
        resolver = create_async_resolver("in-memory://default?hosts=niquests.test:127.0.0.1")
        async with AsyncSession(resolver=resolver, disable_ipv6=True) as s:
            s.trust_env = False
            assert (await s.get(url)).status_code == 200
        assert resolver.is_available()

        async with AsyncSession(resolver=resolver, disable_ipv6=True) as s:
            s.trust_env = False
            assert (await s.get(url)).status_code == 200
            await resolver.close()
            with pytest.warns(ResourceWarning, match="externally instantiated resolver was closed"):
                r = await s.get(url)
            assert r.json()["headers"]["Host"] == urlsplit(url).netloc
            assert s.resolver is not resolver
            assert not resolver.is_available()
        assert not s.resolver.is_available()

    @pytest.mark.parametrize("session", (Session, AsyncSession))
    def test_invalid_resolver(self, session):
        with pytest.raises(ValueError, match="invalid resolver definition"):
            session(resolver=42)


class TestLiveStandardCase:
    @pytest.mark.usefixtures("requires_wan")
    def test_ensure_ipv4(self) -> None:
        with Session(disable_ipv6=True, resolver="doh+google://") as s:
            r = s.get("https://httpbingo.org/get")

            assert r.conn_info.destination_address is not None
            assert is_ipv4_address(r.conn_info.destination_address[0])

    @pytest.mark.usefixtures("requires_wan")
    def test_ensure_ipv6(self) -> None:
        if os.environ.get("CI", None) is not None:
            # GitHub hosted runner can't reach external IPv6...
            with pytest.raises(ConnectionError, match="No route to host|unreachable|timed out"):
                with Session(disable_ipv4=True, resolver="doh+google://") as s:
                    s.get("https://httpbingo.org/get")
            return

        with Session(disable_ipv4=True, resolver="doh+google://") as s:
            r = s.get("https://httpbingo.org/get")

            assert r.conn_info.destination_address is not None
            assert is_ipv6_address(r.conn_info.destination_address[0])

    def test_ensure_http2(self, local_httpbin, traefik_resolver, traefik_ca_bundle) -> None:
        with Session(
            disable_http3=True,
            base_url=local_httpbin.https_url,
            resolver=traefik_resolver,
            verify=traefik_ca_bundle,
        ) as s:
            r = s.get("/get")
            assert r.conn_info.http_version is not None
            assert r.conn_info.http_version == HttpVersion.h2
            assert r.url == f"{local_httpbin.https_url}/get"
            r = s.get("")
            assert r.url == local_httpbin.https_url  # guard against trailing slash...

    @pytest.mark.skipif(qh3 is None, reason="qh3 unavailable")
    @pytest.mark.usefixtures("requires_wan")
    def test_ensure_http3_default(self) -> None:
        with Session(resolver="doh+cloudflare://") as s:
            r = s.get("https://one.one.one.one")
            assert r.conn_info.http_version is not None
            assert r.conn_info.http_version == HttpVersion.h3

    @patch(
        "urllib3.contrib.resolver.doh.HTTPSResolver.getaddrinfo"
        if not HAS_LEGACY_URLLIB3
        else "urllib3_future.contrib.resolver.doh.HTTPSResolver.getaddrinfo"
    )
    def test_manual_resolver(self, getaddrinfo_mock: MagicMock) -> None:
        with Session(resolver="doh+cloudflare://") as s:
            with pytest.raises(ConnectionError):
                s.get("https://httpbingo.org/get")

        assert getaddrinfo_mock.call_count

    @pytest.mark.usefixtures("requires_wan")
    def test_not_owned_resolver(self) -> None:
        resolver = ResolverDescription.from_url("doh+cloudflare://").new()

        with Session(resolver=resolver) as s:
            s.get("https://httpbingo.org/get")

            assert resolver.is_available()

        assert resolver.is_available()

    @pytest.mark.usefixtures("requires_wan")
    def test_owned_resolver_must_close(self) -> None:
        with Session(resolver="doh+cloudflare://") as s:
            s.get("https://httpbingo.org/get")

            assert s.resolver.is_available()

        assert not s.resolver.is_available()

    @pytest.mark.usefixtures("requires_wan")
    def test_owned_resolver_must_recycle(self) -> None:
        s = Session(resolver="doh+cloudflare://")

        s.get("https://httpbingo.org/get")

        s.resolver.close()

        assert not s.resolver.is_available()

        s.get("https://httpbingo.org/get")

        assert s.resolver.is_available()

    @pytest.mark.skipif(os.environ.get("CI") is None, reason="Worth nothing locally")
    @pytest.mark.usefixtures("requires_wan")
    def test_happy_eyeballs(self) -> None:
        """A bit of context, this test, running it locally does not get us
        any confidence about Happy Eyeballs. This test is valuable in Github CI where IPv6 addresses are unreachable.
        We're using a custom DNS resolver that will yield the IPv6 addresses and IPv4 ones.
        If this hang in CI, then you did something wrong...!"""
        with Session(resolver="doh+cloudflare://", happy_eyeballs=True) as s:
            r = s.get("https://httpbingo.org/get")

            assert r.ok

    @pytest.mark.usefixtures("requires_wan")
    def test_early_response(self) -> None:
        received_early_response: bool = False

        def callback_on_early(early_resp) -> None:
            nonlocal received_early_response
            if early_resp.status_code == 103:
                received_early_response = True

        with Session() as s:
            resp = s.get(
                "https://early-hints.fastlylabs.com/",
                hooks={"early_response": [callback_on_early]},
            )

            assert resp.status_code == 200
            assert received_early_response is True

    @pytest.mark.skipif(qh3 is None, reason="qh3 unavailable")
    def test_preemptive_add_http3_domain(self, local_httpbin, traefik_resolver, traefik_ca_bundle) -> None:
        with Session(resolver=traefik_resolver, verify=traefik_ca_bundle) as s:
            s.quic_cache_layer.add_domain("httpbin.local", 4443)

            resp = s.get(local_httpbin.https_url)

            assert resp.http_version == 30

    @pytest.mark.skipif(qh3 is None, reason="qh3 unavailable")
    def test_preemptive_add_http3_domain_wrong_port(self, local_httpbin, traefik_resolver, traefik_ca_bundle) -> None:
        with Session(resolver=traefik_resolver, verify=traefik_ca_bundle) as s:
            s.quic_cache_layer.add_domain("httpbin.local", 6666)

            resp = s.get(local_httpbin.https_url)

            assert resp.http_version == 20

    @pytest.mark.skipif(qh3 is None, reason="qh3 unavailable")
    def test_preemptive_exclude_http3_domain(self, local_httpbin, traefik_resolver, traefik_ca_bundle) -> None:
        with Session(resolver=traefik_resolver, verify=traefik_ca_bundle) as s:
            s.quic_cache_layer.exclude_domain("httpbin.local", 4443)

            for _ in range(2):
                resp = s.get(local_httpbin.https_url)
                assert resp.http_version == 20
