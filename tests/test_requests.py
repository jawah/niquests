"""Tests for Requests."""

from __future__ import annotations

import collections
import contextlib
import gzip
import io
import json
import os
import pickle
import re
from collections.abc import MutableMapping
from http import cookiejar as cookielib
from http.client import parse_headers
from http.cookies import Morsel, SimpleCookie
from io import StringIO
from pathlib import Path
from unittest import mock
from urllib.parse import urlparse
from urllib.request import getproxies

import pytest

from niquests._compat import HAS_LEGACY_URLLIB3

if not HAS_LEGACY_URLLIB3:
    import urllib3
    from urllib3.util import Timeout as Urllib3Timeout
else:
    import urllib3_future as urllib3
    from urllib3_future.util import Timeout as Urllib3Timeout

import niquests
from niquests.adapters import AsyncHTTPAdapter, HTTPAdapter
from niquests.auth import BearerTokenAuth, HTTPBasicAuth, HTTPDigestAuth, HTTPProxyAuth, _basic_auth_str
from niquests.cookies import cookiejar_from_dict, morsel_to_cookie
from niquests.exceptions import (
    ChunkedEncodingError,
    ConnectionError,
    ConnectTimeout,
    ContentDecodingError,
    HTTPError,
    InvalidHeader,
    InvalidProxyURL,
    InvalidSchema,
    InvalidURL,
    MissingSchema,
    ProxyError,
    ReadTimeout,
    RetryError,
    Timeout,
    TooManyRedirects,
    UnrewindableBodyError,
)
from niquests.exceptions import SSLError as RequestsSSLError
from niquests.hooks import default_hooks
from niquests.models import PreparedRequest, urlencode
from niquests.sessions import Session
from niquests.structures import CaseInsensitiveDict
from niquests.utils import default_headers

from .testserver.server import Server
from .utils import override_environ

# Requests to this URL should always fail with a connection timeout (nothing
# listening on that port)
TARPIT = "http://10.255.255.1"

# This is to avoid waiting the timeout of using TARPIT
INVALID_PROXY = "http://localhost:1"


class _StopSend(Exception):
    """Sentinel raised from a patched ``Session.send`` to capture the prepared URL without I/O."""


class TestRequests:
    digest_auth_algo = ("MD5", "SHA-256", "SHA-512")

    def test_deprecated_imports(self):
        with pytest.warns(DeprecationWarning, match="niquests._async is deprecated"):
            from niquests import _async
        with pytest.warns(DeprecationWarning, match="niquests._typing is deprecated"):
            from niquests import _typing

        assert _async.AsyncSession is niquests.AsyncSession
        assert _typing.TimeoutType is niquests.typing.TimeoutType

    def test_default_ca_bundle(self):
        from niquests import _constant

        bundle = _constant.DEFAULT_CA_BUNDLE
        assert "-----BEGIN CERTIFICATE-----" in bundle
        assert _constant.DEFAULT_CA_BUNDLE is bundle

    @pytest.mark.parametrize("session", (Session, niquests.AsyncSession))
    def test_disable_both_ip_versions(self, session):
        with pytest.raises(RuntimeError, match="Cannot disable both IPv4 and IPv6"):
            session(disable_ipv4=True, disable_ipv6=True)

    @pytest.fixture(params=("get", "head", "options", "post", "put", "patch", "delete", "query"))
    def entry_point(self, request):
        method = request.param
        kwargs = {"params": {"tag": ["a", "b"]}, "headers": {"X-Test": "forwarded"}}
        if method == "post":
            kwargs["data"] = b"\x00niquests\xff"
        elif method in ("put", "patch", "query"):
            kwargs["json"] = {"name": "café"}

        def handler(sock):
            sock.settimeout(5)
            with sock.makefile("rb") as stream:
                line = stream.readline()
                headers = parse_headers(stream)
                body = stream.read(int(headers.get("Content-Length", 0)))

            if b" /target " in line:
                status = b"200 OK"
            else:
                status = b"307 Temporary Redirect\r\nLocation: /target"
            sock.sendall(b"HTTP/1.1 " + status + b"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            return line, headers, body

        server = Server(handler, requests_to_handle=1 if method == "head" else 2)
        return method, kwargs, server

    def _check_entry_point(self, entry_point, response):
        method, kwargs, server = entry_point
        paths = ["/start?tag=a&tag=b"]
        if method == "head":
            assert response.status_code == 307
            assert not response.history
            assert response.next.method == "HEAD"
            assert response.next.url == f"http://{server.host}:{server.port}/target"
        else:
            assert response.status_code == 200
            assert [r.status_code for r in response.history] == [307]
            paths.append("/target")

        assert len(server.handler_results) == len(paths)
        for (line, headers, body), path in zip(server.handler_results, paths):
            assert line == f"{method.upper()} {path} HTTP/1.1\r\n".encode()
            assert headers["X-Test"] == "forwarded"
            if "json" in kwargs:
                assert headers.get_content_type() == "application/json"
                assert json.loads(body) == kwargs["json"]
            else:
                assert body == kwargs.get("data", b"")

    @pytest.mark.parametrize("use_session", (False, True), ids=("api", "session"))
    def test_entry_points(self, entry_point, use_session):
        method, kwargs, server = entry_point
        with server as (host, port):
            url = f"http://{host}:{port}/start"
            if use_session:
                with niquests.Session() as s:
                    r = getattr(s, method)(url, **kwargs)
            else:
                r = getattr(niquests, method)(url, **kwargs)
        self._check_entry_point(entry_point, r)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("use_session", (False, True), ids=("api", "session"))
    async def test_async_entry_points(self, entry_point, use_session):
        method, kwargs, server = entry_point
        with server as (host, port):
            url = f"http://{host}:{port}/start"
            if use_session:
                async with niquests.AsyncSession() as s:
                    r = await getattr(s, method)(url, **kwargs)
            else:
                r = await getattr(niquests, "a" + method)(url, **kwargs)
        self._check_entry_point(entry_point, r)

    @pytest.mark.parametrize(
        "exception, url",
        (
            (MissingSchema, "hiwpefhipowhefopw"),
            (InvalidSchema, "localhost:3128"),
            (InvalidSchema, "localhost.localdomain:3128/"),
            (MissingSchema, "10.122.1.1:3128/"),
            (InvalidURL, "http://"),
            (InvalidURL, "http://*example.com"),
            (InvalidURL, "http://.example.com"),
        ),
    )
    def test_invalid_url(self, exception, url):
        with pytest.raises(exception):
            niquests.get(url)

    @pytest.mark.asyncio
    async def test_gather_without_multiplexing(self, httpbin):
        with Session() as s:
            response = s.request("get", httpbin("anything"))
            assert s.gather(response) is None
            assert response.json()["method"] == "GET"

        async with niquests.AsyncSession() as s:
            response = await s.request("get", httpbin("anything"))
            assert await s.gather(response) is None
            assert response.json()["method"] == "GET"

    def test_basic_building(self):
        req = niquests.Request()
        req.url = "http://kennethreitz.org/"
        req.data = {"life": "42"}

        pr = req.prepare()
        assert pr.url == req.url
        assert pr.body == "life=42"

    @pytest.mark.parametrize("method", ("GET", "HEAD"))
    def test_no_content_length(self, httpbin, method):
        req = niquests.Request(method, httpbin(method.lower())).prepare()
        assert "Content-Length" not in req.headers

    @pytest.mark.parametrize("method", ("POST", "PUT", "PATCH", "OPTIONS"))
    def test_no_body_content_length(self, httpbin, method):
        req = niquests.Request(method, httpbin(method.lower())).prepare()
        assert req.headers["Content-Length"] == "0"

    @pytest.mark.parametrize("method", ("POST", "PUT", "PATCH", "OPTIONS"))
    def test_empty_content_length(self, httpbin, method):
        req = niquests.Request(method, httpbin(method.lower()), data="").prepare()
        assert req.headers["Content-Length"] == "0"

    def test_override_content_length(self, httpbin):
        headers = {"Content-Length": "not zero"}
        r = niquests.Request("POST", httpbin("post"), headers=headers).prepare()
        assert "Content-Length" in r.headers
        assert r.headers["Content-Length"] == "not zero"

    def test_upload_progress(self, httpbin):
        pulse = []

        def track(req):
            nonlocal pulse
            pulse.append(req.upload_progress)

        r = niquests.post(httpbin("post"), data=b"foo" * 1024 * 10, hooks={"on_upload": [track]})
        assert r.status_code == 200

        assert all(item is not None for item in pulse)
        assert pulse[-1].is_completed
        assert pulse[-1].percentage == 100
        assert repr(pulse[-1]) == "<Progress 100.0 % (30720 / 30720)>"
        assert pulse[0].content_length == 3 * 1024 * 10
        assert len(pulse) > 1

    def test_path_is_not_double_encoded(self):
        request = niquests.Request("GET", "http://0.0.0.0/get/test case").prepare()

        assert request.path_url == "/get/test%20case"

    @pytest.mark.parametrize(
        "url, expected",
        (
            (
                "http://example.com/path#fragment",
                "http://example.com/path?a=b#fragment",
            ),
            (
                "http://example.com/path?key=value#fragment",
                "http://example.com/path?key=value&a=b#fragment",
            ),
        ),
    )
    def test_params_are_added_before_fragment(self, url, expected):
        request = niquests.Request("GET", url, params={"a": "b"}).prepare()
        assert request.url == expected

    def test_params_original_order_is_preserved_by_default(self):
        param_ordered_dict = collections.OrderedDict((("z", 1), ("a", 1), ("k", 1), ("d", 1)))
        session = niquests.Session()
        request = niquests.Request("GET", "http://example.com/", params=param_ordered_dict)
        prep = session.prepare_request(request)
        assert prep.url == "http://example.com/?z=1&a=1&k=1&d=1"

    def test_binary_query_with_list_headers(self, httpbin):
        req = niquests.Request("GET", httpbin("get") + "?a=1", params=bytearray(b"b=2&b=3"), headers=[("X-Note", "hello")])
        assert repr(req) == "<Request [GET]>"
        assert str(req.oheaders.x_note) == "hello"
        prepared = req.prepare()
        assert repr(prepared) == "<PreparedRequest [GET]>"
        assert req.oheaders == prepared.oheaders
        with niquests.Session() as s:
            r = s.send(prepared)
        body = r.json()
        assert body["args"] == {"a": "1", "b": ["2", "3"]}
        assert body["headers"]["X-Note"] == "hello"

    def test_invalid_params_type(self, httpbin):
        with pytest.raises(ValueError, match="unexpected type"):
            niquests.Request("GET", httpbin("get"), params=42).prepare()

    def test_params_bytes_are_encoded(self):
        request = niquests.Request("GET", "http://example.com", params=b"test=foo").prepare()
        assert request.url == "http://example.com/?test=foo"

    def test_binary_put(self):
        request = niquests.Request("PUT", "http://example.com", data="ööö".encode()).prepare()
        assert isinstance(request.body, bytes)

    def test_whitespaces_are_removed_from_url(self):
        # Test for issue #3696
        request = niquests.Request("GET", " http://example.com/").prepare()
        assert request.url == "http://example.com/"

    @pytest.mark.parametrize("scheme", ("http://", "HTTP://", "hTTp://", "HttP://"))
    def test_mixed_case_scheme_acceptable(self, httpbin, scheme):
        s = niquests.Session()
        s.proxies = getproxies()
        parts = urlparse(httpbin("get"))
        url = scheme + parts.netloc + parts.path
        r = niquests.Request("GET", url)
        r = s.send(r.prepare())
        assert r.status_code == 200, f"failed for scheme {scheme}"

    def test_HTTP_200_OK_GET_ALTERNATIVE(self, httpbin):
        r = niquests.Request("GET", httpbin("get"))
        s = niquests.Session()
        s.proxies = getproxies()

        r = s.send(r.prepare())

        assert r.status_code == 200

    @pytest.mark.asyncio
    @pytest.mark.parametrize("client", ["sync", "async"])
    async def test_redirect_with_empty_location(self, client):
        server = Server.text_response_server("HTTP/1.1 302 Found\r\nLocation: \r\nContent-Length: 0\r\n\r\n")
        with server as (host, port):
            url = f"http://{host}:{port}/"
            if client == "sync":
                response = niquests.get(url, allow_redirects=False)
            else:
                response = await niquests.aget(url, allow_redirects=False)
        assert response.status_code == 302
        assert response.headers["Location"] == ""
        assert response.next is None

    def test_HTTP_302_ALLOW_REDIRECT_GET(self, httpbin):
        r = niquests.get(httpbin("redirect", "1"))
        assert r.status_code == 200
        assert r.history[0].status_code == 302
        assert r.history[0].is_redirect

    def test_HTTP_307_ALLOW_REDIRECT_POST(self, httpbin):
        r = niquests.post(
            httpbin("redirect-to"),
            data="test",
            params={"url": "post", "status_code": 307},
        )
        assert r.status_code == 200
        assert r.history[0].status_code == 307
        assert r.history[0].is_redirect
        assert r.json()["data"] == "test"

    def test_HTTP_307_ALLOW_REDIRECT_POST_WITH_SEEKABLE(self, httpbin):
        byte_str = b"test"
        r = niquests.post(
            httpbin("redirect-to"),
            data=io.BytesIO(byte_str),
            params={"url": "post", "status_code": 307},
        )
        assert r.status_code == 200
        assert r.history[0].status_code == 307
        assert r.history[0].is_redirect
        assert r.json()["data"] == byte_str.decode("utf-8")

    def test_HTTP_302_TOO_MANY_REDIRECTS(self, httpbin):
        try:
            niquests.get(httpbin("relative-redirect", "50"))
        except TooManyRedirects as e:
            url = httpbin("relative-redirect", "20")
            assert e.request.url == url
            assert e.response.url == url
            assert len(e.response.history) == 30
        else:
            pytest.fail("Expected redirect to raise TooManyRedirects but it did not")

    def test_HTTP_302_TOO_MANY_REDIRECTS_WITH_PARAMS(self, httpbin):
        s = niquests.Session()
        s.max_redirects = 5
        try:
            s.get(httpbin("relative-redirect", "50"))
        except TooManyRedirects as e:
            url = httpbin("relative-redirect", "45")
            assert e.request.url == url
            assert e.response.url == url
            assert len(e.response.history) == 5
        else:
            pytest.fail("Expected custom max number of redirects to be respected but was not")

    def test_http_301_changes_post_to_get(self, httpbin):
        r = niquests.post(httpbin("status", "301"))
        assert r.status_code == 200
        assert r.request.method == "GET"
        assert r.history[0].status_code == 301
        assert r.history[0].is_redirect

    def test_http_301_doesnt_change_head_to_get(self, httpbin):
        r = niquests.head(httpbin("status", "301"), allow_redirects=True)
        print(r.content)
        assert r.status_code == 200
        assert r.request.method == "HEAD"
        assert r.history[0].status_code == 301
        assert r.history[0].is_redirect

    def test_http_302_changes_post_to_get(self, httpbin):
        r = niquests.post(httpbin("status", "302"))
        assert r.status_code == 200
        assert r.request.method == "GET"
        assert r.history[0].status_code == 302
        assert r.history[0].is_redirect

    def test_http_302_doesnt_change_head_to_get(self, httpbin):
        r = niquests.head(httpbin("status", "302"), allow_redirects=True)
        assert r.status_code == 200
        assert r.request.method == "HEAD"
        assert r.history[0].status_code == 302
        assert r.history[0].is_redirect

    def test_http_303_changes_post_to_get(self, httpbin):
        r = niquests.post(httpbin("status", "303"))
        assert r.status_code == 200
        assert r.request.method == "GET"
        assert r.history[0].status_code == 303
        assert r.history[0].is_redirect

    def test_http_303_doesnt_change_head_to_get(self, httpbin):
        r = niquests.head(httpbin("status", "303"), allow_redirects=True)
        assert r.status_code == 200
        assert r.request.method == "HEAD"
        assert r.history[0].status_code == 303
        assert r.history[0].is_redirect

    def test_header_and_body_removal_on_redirect(self, httpbin):
        purged_headers = ("Content-Length", "Content-Type")
        ses = niquests.Session()
        req = niquests.Request("POST", httpbin("post"), data={"test": "data"})
        prep = ses.prepare_request(req)
        resp = ses.send(prep)

        # Mimic a redirect response
        resp.status_code = 302
        resp.headers["location"] = "get"

        # Run request through resolve_redirects
        next_resp = next(ses.resolve_redirects(resp, prep))
        assert next_resp.request.body is None
        for header in purged_headers:
            assert header not in next_resp.request.headers

    def test_transfer_enc_removal_on_redirect(self, httpbin):
        purged_headers = ("Transfer-Encoding", "Content-Type")
        ses = niquests.Session()
        req = niquests.Request("POST", httpbin("post"), data=(b"x" for x in range(1)))
        prep = ses.prepare_request(req)
        assert "Transfer-Encoding" in prep.headers

        # Create Response to avoid https://github.com/kevin1024/pytest-httpbin/issues/33
        resp = niquests.Response()
        resp.raw = io.BytesIO(b"the content")
        resp.request = prep
        setattr(resp.raw, "release_conn", lambda *args: args)

        # Mimic a redirect response
        resp.status_code = 302
        resp.headers["location"] = httpbin("get")

        # Run request through resolve_redirect
        next_resp = next(ses.resolve_redirects(resp, prep))
        assert next_resp.request.body is None
        for header in purged_headers:
            assert header not in next_resp.request.headers

    def test_fragment_maintained_on_redirect(self, httpbin):
        fragment = "#view=edit&token=hunter2"
        r = niquests.get(httpbin("redirect-to?url=get") + fragment)

        assert len(r.history) > 0
        assert r.history[0].request.url == httpbin("redirect-to?url=get") + fragment
        assert r.url == httpbin("get") + fragment

    @pytest.mark.parametrize("location", (b"/caf\xe9", b"/caf\xc3\xa9"))
    def test_redirect_location_encoding(self, location):
        def handler(sock):
            with sock.makefile("rb") as stream:
                stream.readline()
                parse_headers(stream)
            sock.sendall(b"HTTP/1.1 302 Found\r\nLocation: " + location + b"\r\nContent-Length: 0\r\n\r\n")

        with Server(handler) as (host, port):
            r = niquests.get(f"http://{host}:{port}/", allow_redirects=False)
        assert r.next.url == f"http://{host}:{port}/caf%C3%A9"

    def test_redirect_location_unreadable_bytes(self):
        r = niquests.Response()
        r.status_code = 302
        r.headers["Location"] = b"/\xff"
        with Session() as s, pytest.raises(HTTPError, match="unreadable") as caught:
            s.get_redirect_target(r)
        assert isinstance(caught.value.__cause__, UnicodeDecodeError)

    def test_scheme_relative_redirect_with_byte_response_url(self, httpbin):
        def encode_url(response, **kwargs):
            if response.is_redirect:
                response.url = response.url.encode("ascii")

        target = httpbin("get")
        r = niquests.get(httpbin("redirect-to"), params={"url": target.split(":", 1)[1]}, hooks={"response": [encode_url]})
        assert isinstance(r.history[0].url, bytes)
        assert r.url == target
        assert r.status_code == 200

    def test_HTTP_200_OK_GET_WITH_PARAMS(self, httpbin):
        heads = {"User-agent": "Mozilla/5.0"}

        r = niquests.get(httpbin("user-agent"), headers=heads)

        assert heads["User-agent"] in r.text
        assert r.status_code == 200

    def test_HTTP_200_OK_GET_WITH_MIXED_PARAMS(self, httpbin):
        heads = {"User-agent": "Mozilla/5.0"}

        r = niquests.get(httpbin("get") + "?test=true", params={"q": "test"}, headers=heads)
        assert r.status_code == 200

    def test_set_cookie_on_301(self, httpbin):
        s = niquests.Session()
        url = httpbin("cookies/set?foo=bar")
        s.get(url)
        assert s.cookies["foo"] == "bar"

    def test_allow_incoming_cookies_default_keeps_incoming(self, httpbin):
        s = niquests.Session()
        assert s.allow_incoming_cookies is True
        s.get(httpbin("cookies/set?foo=bar"), allow_redirects=False)
        assert s.cookies["foo"] == "bar"

    def test_allow_incoming_cookies_false_ignores_incoming(self, httpbin):
        s = niquests.Session(allow_incoming_cookies=False)
        assert s.allow_incoming_cookies is False
        r = s.get(httpbin("cookies/set?foo=bar"), allow_redirects=False)
        # incoming cookies are not merged into the session jar
        assert "foo" not in s.cookies
        # but the server cookies are still reported on the response
        assert r.cookies["foo"] == "bar"

    def test_allow_incoming_cookies_false_still_sends_outgoing(self, httpbin):
        s = niquests.Session(allow_incoming_cookies=False)
        s.cookies.set("foo", "bar")
        r = s.get(httpbin("cookies"))
        assert r.json()["cookies"] == {"foo": "bar"}

    def test_allow_incoming_cookies_false_on_redirect(self, httpbin):
        s = niquests.Session(allow_incoming_cookies=False)
        s.get(httpbin("cookies/set?foo=bar"))  # sets cookie then redirects
        assert "foo" not in s.cookies

    def test_cookie_sent_on_redirect(self, httpbin):
        s = niquests.Session()
        r = s.get(httpbin("cookies/set?foo=bar"))
        r = s.get(httpbin("redirect/1"))  # redirects to httpbin('get')
        assert "Cookie" in r.json()["headers"]

    def test_cookie_removed_on_expire(self, httpbin):
        s = niquests.Session()
        s.get(httpbin("cookies/set?foo=bar"))
        assert s.cookies["foo"] == "bar"
        s.get(
            httpbin("response-headers"),
            params={"Set-Cookie": "foo=deleted; expires=Thu, 01-Jan-1970 00:00:01 GMT"},
        )
        assert "foo" not in s.cookies

    def test_cookie_removal_by_domain_and_path(self, httpbin):
        with niquests.Session() as s:
            s.get(httpbin("cookies/set?token=root&keep=yes"))
            s.get(httpbin("response-headers"), params={"Set-Cookie": "token=scoped; Path=/cookies"})
            domain = urlparse(httpbin()).hostname
            jar = s.cookies
            jar.set("token", "other", domain="example.test", path="/cookies")

            assert jar.multiple_domains()
            assert sorted(jar.list_domains()) == sorted([domain, "example.test"])
            assert sorted(jar.list_paths()) == ["/", "/cookies"]
            assert jar.get_dict(domain=domain, path="/cookies") == {"token": "scoped"}
            assert jar._find("token", domain=domain, path="/cookies") == "scoped"

            jar.set("token", None, domain=domain, path="/cookies")
            with pytest.raises(KeyError):
                jar._find("token", domain=domain, path="/cookies")
            assert jar.get("token", domain=domain, path="/cookies") is None
            assert jar.get("token", domain="example.test") == "other"
            assert s.get(httpbin("cookies")).json()["cookies"] == {"token": "root", "keep": "yes"}

            del jar["token"]
            assert "token" not in jar
            assert s.get(httpbin("cookies")).json()["cookies"] == {"keep": "yes"}

    def test_cookie_update_from_simple_cookie(self, httpbin):
        with niquests.Session() as s:
            s.cookies.update(SimpleCookie("token=scoped; Path=/cookies"))
            assert s.get(httpbin("cookies")).json()["cookies"] == {"token": "scoped"}
            assert "Cookie" not in s.get(httpbin("headers")).json()["headers"]

    def test_cookie_policy_request_headers(self, httpbin):
        class Policy(cookielib.DefaultCookiePolicy):
            def set_ok(self, cookie, request):
                return (
                    request.get_type() == "http"
                    and request.host == urlparse(httpbin()).netloc
                    and request.get_header("X-Accept-Cookies") == "yes"
                    and super().set_ok(cookie, request)
                )

        with niquests.Session() as s:
            s.cookies.set_policy(Policy())
            s.get(httpbin("cookies/set?skip=1"), allow_redirects=False)
            s.get(httpbin("cookies/set?keep=2"), headers={"X-Accept-Cookies": "yes"}, allow_redirects=False)
            assert s.get(httpbin("cookies")).json()["cookies"] == {"keep": "2"}

    def test_cookie_response_headers(self, httpbin):
        class CustomCookieJar(cookielib.CookieJar):
            def extract_cookies(self, response, request):
                self.fields = response.getheaders("Set-Cookie") or response.info().get_all("Set-Cookie")
                super().extract_cookies(response, request)

        with Session() as s:
            s.cookies = CustomCookieJar()
            s.get(httpbin("cookies/set?a=1&b=2"), allow_redirects=False)
            assert len(s.cookies.fields) == 2
            assert s.get(httpbin("cookies")).json()["cookies"] == {"a": "1", "b": "2"}

    def test_cookie_request_without_scheme(self):
        request = niquests.cookies.MockRequest(niquests.Request("GET", "/cookies"))
        assert request.get_type() is None

    def test_invalid_cookie_arguments(self):
        with pytest.raises(TypeError, match="unexpected keyword"):
            niquests.cookies.create_cookie("token", "value", unknown=True)
        with pytest.raises(ValueError, match="only merge into CookieJar"):
            niquests.cookies.merge_cookies({}, {"token": "value"})
        with pytest.raises(ValueError, match="undefined request"):
            niquests.cookies.extract_cookies_to_jar(cookielib.CookieJar(), None, None)

    def test_cookie_quote_wrapped(self, httpbin):
        s = niquests.Session()
        s.get(httpbin('cookies/set?foo="bar:baz"'))
        assert s.cookies["foo"] == '"bar:baz"'

    def test_cookie_persists_via_api(self, httpbin):
        s = niquests.Session()
        r = s.get(httpbin("redirect/1"), cookies={"foo": "bar"})
        assert "foo" in r.request.headers["Cookie"]
        assert "foo" in r.history[0].request.headers["Cookie"]

    def test_request_cookie_overrides_session_cookie(self, httpbin):
        s = niquests.Session()
        s.cookies["foo"] = "bar"
        r = s.get(httpbin("cookies"), cookies={"foo": "baz"})
        assert r.json()["cookies"]["foo"] == "baz"
        # Session cookie should not be modified
        assert s.cookies["foo"] == "bar"

    def test_request_cookies_not_persisted(self, httpbin):
        s = niquests.Session()
        s.get(httpbin("cookies"), cookies={"foo": "baz"})
        # Sending a request with cookies should not add cookies to the session
        assert not s.cookies

    def test_generic_cookiejar_works(self, httpbin):
        cj = cookielib.CookieJar()
        cookiejar_from_dict({"foo": "bar"}, cj)
        s = niquests.Session()
        s.cookies = cj
        r = s.get(httpbin("cookies"))
        # Make sure the cookie was sent
        assert r.json()["cookies"]["foo"] == "bar"
        # Make sure the session cj is still the custom one
        assert s.cookies is cj

    def test_param_cookiejar_works(self, httpbin):
        cj = cookielib.CookieJar()
        cookiejar_from_dict({"foo": "bar"}, cj)
        s = niquests.Session()
        r = s.get(httpbin("cookies"), cookies=cj)
        # Make sure the cookie was sent
        assert r.json()["cookies"]["foo"] == "bar"

    def test_cookielib_cookiejar_on_redirect(self, httpbin):
        """Tests resolve_redirect doesn't fail when merging cookies
        with a non-RequestsCookieJar cookiejar.

        See GH #3579

        An unknown CookieJar subclass must be preserved as-is (not coerced into a
        RequestsCookieJar) so that file-backed/custom jars keep their behavior.
        """

        class CustomCookieJar(cookielib.CookieJar):
            pass

        cj = cookiejar_from_dict({"foo": "bar"}, CustomCookieJar())
        s = niquests.Session()
        s.cookies = cookiejar_from_dict({"cookie": "tasty"})

        # Prepare request without using Session
        req = niquests.Request("GET", httpbin("headers"), cookies=cj)
        prep_req = req.prepare()

        # Send request and simulate redirect
        resp = s.send(prep_req)
        resp.status_code = 302
        resp.headers["location"] = httpbin("get")
        redirects = s.resolve_redirects(resp, prep_req)
        resp = next(redirects)

        # Verify the unknown CookieJar subclass isn't being converted to RequestsCookieJar
        assert isinstance(prep_req._cookies, CustomCookieJar)
        assert isinstance(resp.request._cookies, cookielib.CookieJar)
        assert not isinstance(resp.request._cookies, niquests.cookies.RequestsCookieJar)

        cookies = {}
        for c in resp.request._cookies:
            cookies[c.name] = c.value
        assert cookies["foo"] == "bar"
        assert cookies["cookie"] == "tasty"

    def test_plain_cookiejar_is_coerced_on_prepare(self):
        """A plain stdlib CookieJar passed at request level is coerced (GH #401/#404)."""
        cj = cookiejar_from_dict({"foo": "bar"}, cookielib.CookieJar())
        assert type(cj) is cookielib.CookieJar

        req = niquests.Request("GET", "http://example.com", cookies=cj)
        prep = req.prepare()

        assert isinstance(prep._cookies, niquests.cookies.RequestsCookieJar)
        assert prep._cookies.get("foo") == "bar"

    def test_requests_in_history_are_not_overridden(self, httpbin):
        resp = niquests.get(httpbin("redirect/3"))
        urls = [r.url for r in resp.history]
        req_urls = [r.request.url for r in resp.history]
        assert urls == req_urls

    def test_history_is_always_a_list(self, httpbin):
        """Show that even with redirects, Response.history is always a list."""
        resp = niquests.get(httpbin("get"))
        assert isinstance(resp.history, list)
        resp = niquests.get(httpbin("redirect/1"))
        assert isinstance(resp.history, list)
        assert not isinstance(resp.history, tuple)

    def test_headers_on_session_with_None_are_not_sent(self, httpbin):
        """Do not send headers in Session.headers with None values."""
        ses = niquests.Session()
        ses.headers["Accept-Encoding"] = None
        req = niquests.Request("GET", httpbin("get"))
        prep = ses.prepare_request(req)
        assert "Accept-Encoding" not in prep.headers

    def test_prepared_request_isolation(self, httpbin):
        calls = []
        with Session() as s:
            s.headers["X-Test"] = "session"
            req = niquests.Request("GET", httpbin("headers"))
            first = s.prepare_request(req)
            second = s.prepare_request(req)
            first.headers["X-Test"] = "first"
            first.register_hook("response", calls.append)
            first._cookies.set("private", "first")
            first.prepare_cookies(first._cookies)

            response = s.send(first)
            assert response.json()["headers"]["X-Test"] == "first"
            assert response.json()["headers"]["Cookie"] == "private=first"
            headers = s.send(second).json()["headers"]
            assert headers["X-Test"] == s.headers["X-Test"] == "session"
            assert "Cookie" not in headers
            assert not second._cookies and not s.cookies
            assert calls == [response]
            assert not req.hooks["response"] and not s.hooks["response"]

    def test_prepared_header_names_and_repeated_values(self, httpbin):
        headers = urllib3.HTTPHeaderDict()
        headers.add("X-Repeat", "first")
        headers.add("X-Repeat", "second")
        req = niquests.Request("GET", httpbin("headers"), headers=CaseInsensitiveDict(headers))
        prepared = req.prepare()
        headers.add("X-Repeat", "third")
        with Session() as s:
            assert s.send(prepared).json()["headers"]["X-Repeat"] == "first, second"
            response = s.get(httpbin("headers"), headers={b"X-Test": "bytes"})
            assert response.request.headers["X-Test"] == "bytes"
            assert response.json()["headers"]["X-Test"] == "bytes"

    def test_headers_preserve_order(self, httpbin):
        """Preserve order when headers provided as OrderedDict."""
        ses = niquests.Session()
        ses.headers = collections.OrderedDict()
        ses.headers["Accept-Encoding"] = "identity"
        ses.headers["First"] = "1"
        ses.headers["Second"] = "2"
        headers = collections.OrderedDict([("Third", "3"), ("Fourth", "4")])
        headers["Fifth"] = "5"
        headers["Second"] = "222"
        req = niquests.Request("GET", httpbin("get"), headers=headers)
        prep = ses.prepare_request(req)
        items = list(prep.headers.items())
        assert items[0] == ("Accept-Encoding", "identity")
        assert items[1] == ("First", "1")
        assert items[2] == ("Second", "222")
        assert items[3] == ("Third", "3")
        assert items[4] == ("Fourth", "4")
        assert items[5] == ("Fifth", "5")

    @pytest.mark.parametrize(
        "init_headers, expected_headers",
        [(None, default_headers()), ({"X-Custom": "value"}, CaseInsensitiveDict({"X-Custom": "value"}))],
    )
    def test_session_init_headers(self, init_headers, expected_headers):
        """Session accepts custom headers at initialization."""
        s = niquests.Session(headers=init_headers)
        assert s.headers == expected_headers

    def test_default_request_headers(self, httpbin):
        r = niquests.get(httpbin("headers"))
        assert r.request.headers["Connection"] == "keep-alive"
        if niquests.utils.BACKEND == "utls":
            # Leave the choice of headers to the transport.
            assert "User-Agent" not in r.request.headers
            assert "Accept-Encoding" not in r.request.headers
        else:
            assert r.json()["headers"]["User-Agent"] == niquests.utils.default_user_agent()
            assert r.json()["headers"]["Accept"] == "*/*"

    @pytest.mark.parametrize(
        "init_auth, expected_auth",
        [
            pytest.param(None, None, id="default-none"),
            pytest.param(("user", "pass"), ("user", "pass"), id="basic-tuple"),
        ],
    )
    def test_session_init_auth(self, init_auth, expected_auth):
        """Session accepts custom auth at initialization."""
        s = niquests.Session(auth=init_auth)
        assert s.auth == expected_auth

    def test_invalid_auth_tuple(self):
        with pytest.raises(ValueError, match="unsupported tuple"):
            niquests.Request("GET", "https://example.test/", auth=("user",)).prepare()

    @pytest.mark.parametrize(
        "init_auth, expected_auth",
        [
            pytest.param(None, None, id="default-none"),
            pytest.param(("user", "pass"), ("user", "pass"), id="basic-tuple"),
        ],
    )
    def test_async_session_init_auth(self, init_auth, expected_auth):
        """AsyncSession accepts custom auth at initialization."""
        s = niquests.AsyncSession(auth=init_auth)
        assert s.auth == expected_auth

    @pytest.mark.parametrize("session_cls", (niquests.Session, niquests.AsyncSession))
    def test_session_init_params(self, session_cls):
        """Session/AsyncSession accept default params at initialization (issue #400)."""
        s = session_cls(params={"foo": "bar"})
        assert s.params == {"foo": "bar"}
        # default stays an empty dict when not provided
        assert session_cls().params == {}

    @pytest.mark.parametrize("session_cls", (niquests.Session, niquests.AsyncSession))
    def test_session_init_proxies(self, session_cls):
        """Session/AsyncSession accept default proxies at initialization (issue #400)."""
        s = session_cls(proxies={"https": "http://localhost:3128"})
        assert s.proxies == {"https": "http://localhost:3128"}
        assert session_cls().proxies == {}

    @pytest.mark.parametrize("session_cls", (niquests.Session, niquests.AsyncSession))
    def test_session_init_verify_and_cert(self, session_cls):
        """Session/AsyncSession accept default verify/cert at initialization (issue #400)."""
        s = session_cls(verify=False, cert="/tmp/client.pem")
        assert s.verify is False
        assert s.cert == "/tmp/client.pem"
        # defaults are preserved when not provided
        default = session_cls()
        assert default.verify is True
        assert default.cert is None

    @pytest.mark.parametrize("session_cls", (niquests.Session, niquests.AsyncSession))
    def test_session_init_cookies_from_dict(self, session_cls):
        """Session/AsyncSession accept default cookies as a mapping (issue #400/#401)."""
        s = session_cls(cookies={"foo": "bar"})
        assert isinstance(s.cookies, niquests.cookies.RequestsCookieJar)
        assert s.cookies.get("foo") == "bar"

    @pytest.mark.parametrize("session_cls", (niquests.Session, niquests.AsyncSession))
    def test_session_init_cookies_coerce_native_jar(self, session_cls):
        """A native CookieJar passed at init is silently coerced (issue #401/#404)."""
        cj = cookiejar_from_dict({"foo": "bar"}, cookielib.CookieJar())
        s = session_cls(cookies=cj)
        # always exposed as a RequestsCookieJar so .get/.set work like a mapping
        assert isinstance(s.cookies, niquests.cookies.RequestsCookieJar)
        assert s.cookies.get("foo") == "bar"
        # the mapping/method API is now available (issue #404)
        s.cookies.set("baz", "qux")
        assert s.cookies.get("baz") == "qux"

    @pytest.mark.parametrize("session_cls", (niquests.Session, niquests.AsyncSession))
    def test_session_init_cookies_passthrough_requests_jar(self, session_cls):
        """A RequestsCookieJar passed at init is used as-is."""
        jar = niquests.cookies.RequestsCookieJar()
        jar.set("foo", "bar")
        s = session_cls(cookies=jar)
        assert s.cookies is jar

    @pytest.mark.parametrize("key", ("User-agent", "user-agent"))
    def test_user_agent_transfers(self, httpbin, key):
        heads = {key: "Mozilla/5.0 (github.com/psf/requests)"}

        r = niquests.get(httpbin("user-agent"), headers=heads)
        assert heads[key] in r.text

    def test_HTTP_200_OK_HEAD(self, httpbin):
        r = niquests.head(httpbin("get"))
        assert r.status_code == 200

    def test_HTTP_200_OK_PUT(self, httpbin):
        r = niquests.put(httpbin("put"))
        assert r.status_code == 200

    def test_BASICAUTH_TUPLE_HTTP_200_OK_GET(self, httpbin):
        auth = ("user", "pass")
        url = httpbin("basic-auth", "user", "pass")

        r = niquests.get(url, auth=auth)
        assert r.status_code == 200

        r = niquests.get(url)
        assert r.status_code == 401

        s = niquests.Session()
        s.auth = auth
        r = s.get(url)
        assert r.status_code == 200

    @pytest.mark.parametrize(
        "username, password",
        (
            ("user", "pass"),
            ("имя".encode(), "пароль".encode()),
        ),
    )
    def test_set_basicauth(self, httpbin, username, password):
        auth = (username, password)
        url = httpbin("get")

        r = niquests.Request("GET", url, auth=auth)
        p = r.prepare()

        assert p.headers["Authorization"] == _basic_auth_str(username, password)

    @pytest.mark.parametrize(
        "auth, expected", (("abc", "Bearer abc"), ("Bearer abc", "Bearer abc"), ("Token abc", "Token abc"))
    )
    def test_token_auth(self, httpbin, auth, expected):
        r = niquests.get(httpbin("headers"), auth=auth)
        assert r.json()["headers"]["Authorization"] == expected

    def test_token_auth_equality(self):
        assert BearerTokenAuth("token") == BearerTokenAuth("token")
        assert BearerTokenAuth("token") != BearerTokenAuth("other")

    @pytest.mark.parametrize("auth", (HTTPBasicAuth, HTTPDigestAuth))
    def test_auth_equality(self, auth):
        credentials = auth("user", "pass")
        assert credentials == auth("user", "pass")
        assert credentials != auth("other", "pass")
        assert credentials != auth("user", "other")

    def test_basicauth_encodes_byte_strings(self):
        """Ensure b'test' formats as the byte string "test" rather
        than the unicode string "b'test'" in Python 3.
        """
        auth = (b"\xc5\xafsername", b"test\xc6\xb6")
        r = niquests.Request("GET", "http://localhost", auth=auth)
        p = r.prepare()

        assert p.headers["Authorization"] == "Basic xa9zZXJuYW1lOnRlc3TGtg=="

    @pytest.mark.parametrize(
        "url, exception",
        (
            # Connecting to an unknown domain should raise a ConnectionError
            ("http://does-not-exist.invalid", ConnectionError),
            # Connecting to an invalid port should raise a ConnectionError
            ("http://localhost:1", ConnectionError),
            # Inputing a URL that cannot be parsed should raise an InvalidURL error
            ("http://fe80::5054:ff:fe5a:fc0", InvalidURL),
        ),
    )
    def test_errors(self, url, exception):
        with pytest.raises(exception):
            niquests.get(url, timeout=1)

    def test_proxy_error(self):
        # any proxy related error (address resolution, no route to host, etc) should result in a ProxyError
        with pytest.raises(ProxyError):
            niquests.get("http://localhost:1", proxies={"http": "non-resolvable-address"})

    def test_proxy_error_on_bad_url(self, httpbin, httpbin_secure):
        with pytest.raises(InvalidProxyURL):
            niquests.get(httpbin_secure(), proxies={"https": "http:/badproxyurl:3128"})

        with pytest.raises(InvalidProxyURL):
            niquests.get(httpbin(), proxies={"http": "http://:8080"})

        with pytest.raises(InvalidProxyURL):
            niquests.get(httpbin_secure(), proxies={"https": "https://"})

        with pytest.raises(InvalidProxyURL):
            niquests.get(httpbin(), proxies={"http": "http:///example.com:8080"})

    @pytest.mark.asyncio
    async def test_async_proxy_error_on_bad_url(self, httpbin):
        async with niquests.AsyncSession(timeout=5) as session:
            session.trust_env = False
            with pytest.raises(InvalidProxyURL):
                await session.get(httpbin(), proxies={"http": "http://:8080"})
            with pytest.raises(ProxyError) as exc:
                await session.get(httpbin(), proxies={"http": "127.0.0.1:8080"})
            assert isinstance(exc.value.__cause__, MissingSchema)
            assert (await session.get(httpbin("get"))).status_code == 200

    def test_respect_proxy_env_on_send_self_prepared_request(self, httpbin):
        with override_environ(http_proxy=INVALID_PROXY):
            with pytest.raises(ProxyError):
                session = niquests.Session()
                request = niquests.Request("GET", httpbin())
                session.send(request.prepare())

    def test_respect_proxy_env_on_send_session_prepared_request(self, httpbin):
        with override_environ(http_proxy=INVALID_PROXY):
            with pytest.raises(ProxyError):
                session = niquests.Session()
                request = niquests.Request("GET", httpbin())
                prepared = session.prepare_request(request)
                session.send(prepared)

    def test_respect_proxy_env_on_send_with_redirects(self, httpbin):
        with override_environ(http_proxy=INVALID_PROXY):
            with pytest.raises(ProxyError):
                session = niquests.Session()
                url = httpbin("redirect/1")
                print(url)
                request = niquests.Request("GET", url)
                session.send(request.prepare())

    def test_respect_proxy_env_on_get(self, httpbin):
        with override_environ(http_proxy=INVALID_PROXY):
            with pytest.raises(ProxyError):
                session = niquests.Session()
                session.get(httpbin())

    def test_respect_proxy_env_on_request(self, httpbin):
        with override_environ(http_proxy=INVALID_PROXY):
            with pytest.raises(ProxyError):
                session = niquests.Session()
                session.request(method="GET", url=httpbin())

    @pytest.mark.parametrize("per_host", [False, True])
    def test_sse_implementation_uses_http_proxy(self, per_host):
        proxy = Server.text_response_server(
            "HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nContent-Length: 13\r\n\r\ndata: ready\n\n",
            request_timeout=0.1,
        )
        with proxy as (host, port), niquests.Session() as s:
            s.trust_env = False
            proxy_url = f"http://{host}:{port}"
            proxies = {"http": INVALID_PROXY, "http://example.test": proxy_url} if per_host else {"http": proxy_url}
            with s.get("psse+native://example.test/events", proxies=proxies, timeout=5) as r:
                assert r.extension.next_payload().data == "ready"

    def test_http_proxy_auth(self):
        proxy = Server.basic_response_server(request_timeout=0.1)
        with proxy as (host, port):
            r = niquests.get(
                "http://example.test/resource",
                proxies={"http": f"http://{host}:{port}"},
                auth=HTTPProxyAuth("user", "pass"),
            )
        assert r.status_code == 200
        request = proxy.handler_results[0]
        assert request.startswith(b"GET http://example.test/resource HTTP/1.1\r\n")
        assert b"\r\nProxy-Authorization: Basic dXNlcjpwYXNz\r\n" in request
        assert b"\r\nAuthorization:" not in request

    @pytest.mark.asyncio
    async def test_async_http_proxy_auth(self):
        proxy = Server.basic_response_server(request_timeout=0.1)
        with proxy as (host, port):
            async with niquests.AsyncSession(timeout=5) as session:
                session.trust_env = False
                proxies = {"http": f"http://user:p%40ss@{host}:{port}"}
                r = await session.get("http://example.test/resource", proxies=proxies)
        assert r.status_code == 200
        request = proxy.handler_results[0]
        assert request.startswith(b"GET http://example.test/resource HTTP/1.1\r\n")
        assert b"\r\nProxy-Authorization: Basic dXNlcjpwQHNz\r\n" in request
        assert b"\r\nAuthorization:" not in request

    def test_proxy_authorization_preserved_on_request(self, httpbin):
        proxy_auth_value = "Bearer XXX"
        session = niquests.Session()
        session.headers.update({"Proxy-Authorization": proxy_auth_value})
        resp = session.request(method="GET", url=httpbin("get"))
        sent_headers = resp.json().get("headers", {})

        assert sent_headers.get("Proxy-Authorization") == proxy_auth_value

    @pytest.mark.parametrize(
        "url,has_proxy_auth",
        (
            ("http://example.com", True),
            ("https://example.com", False),
        ),
    )
    def test_proxy_authorization_not_appended_to_https_request(self, url, has_proxy_auth):
        session = niquests.Session()
        proxies = {
            "http": "http://test:pass@localhost:8080",
            "https": "http://test:pass@localhost:8090",
        }
        req = niquests.Request("GET", url)
        prep = req.prepare()
        session.rebuild_proxies(prep, proxies)

        assert ("Proxy-Authorization" in prep.headers) is has_proxy_auth

    def test_basicauth_with_netrc(self, httpbin, tmp_path, monkeypatch):
        wrong_auth = ("wronguser", "wrongpass")
        url = httpbin("basic-auth", "user", "pass")

        netrc = tmp_path / ".netrc"
        netrc.write_text(f"machine {urlparse(url).hostname} login user password pass\n")
        monkeypatch.setenv("NETRC", str(netrc))
        niquests.utils.get_netrc_auth.cache_clear()

        try:
            # Should use netrc and work.
            r = niquests.get(url)
            assert r.status_code == 200

            # Given auth should override and fail.
            r = niquests.get(url, auth=wrong_auth)
            assert r.status_code == 401

            r = niquests.get(url, headers={"Authorization": "SHOULD DISCARD NETRC!"})
            assert r.status_code == 401

            s = niquests.Session()

            # Should use netrc and work.
            r = s.get(url)
            assert r.status_code == 200

            # Given auth should override and fail.
            s.auth = wrong_auth
            r = s.get(url)
            assert r.status_code == 401

            s.auth = None
            s.headers["Authorization"] = "SHOULD DISCARD NETRC!"
            r = s.get(url)
            assert r.status_code == 401
        finally:
            niquests.utils.get_netrc_auth.cache_clear()

    @pytest.mark.parametrize("trust_env", (True, False))
    def test_redirect_credentials(self, httpbin, tmp_path, monkeypatch, trust_env):
        target = httpbin("headers")
        netrc = tmp_path / ".netrc"
        netrc.write_text(f"machine {urlparse(target).hostname} login target password secret\n")
        monkeypatch.setenv("NETRC", str(netrc))
        niquests.utils.get_netrc_auth.cache_clear()
        try:
            with Session() as s:
                s.trust_env = trust_env
                r = s.get(
                    httpbin("redirect-to").replace("127.0.0.1", "localhost"),
                    params={"url": target},
                    auth=("source", "secret"),
                    headers={"Proxy-Authorization": "Basic cHJveHk6cGFzcw=="},
                )
            original = r.history[0].request.headers
            assert original["Authorization"] == _basic_auth_str("source", "secret")
            assert "Proxy-Authorization" in original
            headers = r.json()["headers"]
            assert "Proxy-Authorization" not in headers
            assert headers.get("Authorization") == (_basic_auth_str("target", "secret") if trust_env else None)
        finally:
            niquests.utils.get_netrc_auth.cache_clear()

    def test_digest_auth_ignores_basic_challenge(self, httpbin):
        r = niquests.get(httpbin("basic-auth", "user", "pass"), auth=HTTPDigestAuth("user", "pass"))
        assert r.status_code == 401
        assert not r.history
        assert "Authorization" not in r.request.headers

    def test_DIGEST_HTTP_200_OK_GET(self, httpbin):
        for authtype in self.digest_auth_algo:
            auth = HTTPDigestAuth("user", "pass")
            url = httpbin("digest-auth", "auth", "user", "pass", authtype, "never")

            r = niquests.get(url, auth=auth)
            assert r.status_code == 200

            r = niquests.get(url)
            assert r.status_code == 401
            print(r.headers["WWW-Authenticate"])

            s = niquests.Session()
            s.auth = HTTPDigestAuth("user", "pass")
            r = s.get(url)
            assert r.status_code == 200

    def test_DIGEST_AUTH_RETURNS_COOKIE(self, httpbin):
        for authtype in self.digest_auth_algo:
            url = httpbin("digest-auth", "auth", "user", "pass", authtype)
            auth = HTTPDigestAuth("user", "pass")
            r = niquests.get(url)
            assert r.cookies["fake"] == "fake_value"

            r = niquests.get(url, auth=auth)
            assert r.status_code == 200

    def test_DIGEST_AUTH_SETS_SESSION_COOKIES(self, httpbin):
        for authtype in self.digest_auth_algo:
            url = httpbin("digest-auth", "auth", "user", "pass", authtype)
            auth = HTTPDigestAuth("user", "pass")
            s = niquests.Session()
            s.get(url, auth=auth)
            assert s.cookies["fake"] == "fake_value"

    def test_DIGEST_STREAM(self, httpbin):
        for authtype in self.digest_auth_algo:
            auth = HTTPDigestAuth("user", "pass")
            url = httpbin("digest-auth", "auth", "user", "pass", authtype)

            r = niquests.get(url, auth=auth, stream=True)
            assert r.raw.read() != b""

            r = niquests.get(url, auth=auth, stream=False)
            assert r.raw.read() == b""

    def test_DIGESTAUTH_WRONG_HTTP_401_GET(self, httpbin):
        for authtype in self.digest_auth_algo:
            auth = HTTPDigestAuth("user", "wrongpass")
            url = httpbin("digest-auth", "auth", "user", "pass", authtype)

            r = niquests.get(url, auth=auth)
            assert r.status_code == 401

            r = niquests.get(url)
            assert r.status_code == 401

            s = niquests.Session()
            s.auth = auth
            r = s.get(url)
            assert r.status_code == 401

    @pytest.mark.parametrize("algorithm", digest_auth_algo)
    def test_DIGESTAUTH_AUTH_INT(self, httpbin, algorithm):
        # Existing subclasses override this method with two arguments.
        class CustomDigestAuth(HTTPDigestAuth):
            def build_digest_header(self, method, url):
                return super().build_digest_header(method, url)

        url = httpbin("digest-auth", "auth-int", "user", "pass", algorithm, "never")
        bodies = [None, b"\x00body\xff", "café"]
        if hasattr(memoryview, "__iter__"):  # Required for request body preparation.
            bodies.append(memoryview(b"a-b-c")[::2])
        with niquests.Session(auth=CustomDigestAuth("user", "pass")) as s:
            for count, data in enumerate(bodies, start=1):
                r = s.get(url, data=data)
                assert r.status_code == 200
                assert [hop.status_code for hop in r.history] == ([401] if count == 1 else [])
                assert f"qop=auth-int, nc={count:08x}," in r.request.headers["Authorization"]

    def test_DIGESTAUTH_UNQUOTED_TOKENS(self, httpbin):
        for authtype in self.digest_auth_algo:
            auth = HTTPDigestAuth("user", "pass")
            url = httpbin("digest-auth", "auth", "user", "pass", authtype)

            r = niquests.get(url, auth=auth)
            assert "qop=auth," in r.request.headers["Authorization"]
            assert f"algorithm={authtype}," in r.request.headers["Authorization"]

    def test_POSTBIN_GET_POST_FILES(self, httpbin):
        url = httpbin("post")
        niquests.post(url).raise_for_status()

        post1 = niquests.post(url, data={"some": "data"})
        assert post1.status_code == 200

        with open("requirements-dev.txt") as f:
            post2 = niquests.post(url, files={"some": f})
        assert post2.status_code == 200

        post4 = niquests.post(url, data='[{"some": "json"}]')
        assert post4.status_code == 200

        with pytest.raises(ValueError):
            niquests.post(url, files=["bad file data"])

    def test_invalid_files_input(self, httpbin):
        url = httpbin("post")
        with pytest.raises(ValueError):
            niquests.post(url, files={"random-file-1": None, "random-file-2": 1})

    def test_POSTBIN_SEEKED_OBJECT_WITH_NO_ITER(self, httpbin):
        class TestStream:
            def __init__(self, data):
                self.data = data.encode()
                self.length = len(self.data)
                self.index = 0

            def __len__(self):
                return self.length

            def read(self, size=None):
                if size:
                    ret = self.data[self.index : self.index + size]
                    self.index += size
                else:
                    ret = self.data[self.index :]
                    self.index = self.length
                return ret

            def tell(self):
                return self.index

            def seek(self, offset, where=0):
                if where == 0:
                    self.index = offset
                elif where == 1:
                    self.index += offset
                elif where == 2:
                    self.index = self.length + offset

        test = TestStream("test")
        post1 = niquests.post(httpbin("post"), data=test)
        assert post1.status_code == 200
        assert post1.json()["data"] == "test"

        test = TestStream("test")
        test.seek(2)
        post2 = niquests.post(httpbin("post"), data=test)
        assert post2.status_code == 200
        assert post2.json()["data"] == "st"

    def test_POSTBIN_GET_POST_FILES_WITH_DATA(self, httpbin):
        url = httpbin("post")
        niquests.post(url).raise_for_status()

        post1 = niquests.post(url, data={"some": "data"})
        assert post1.status_code == 200

        with open("requirements-dev.txt") as f:
            post2 = niquests.post(url, data={"some": "data"}, files={"some": f})
        assert post2.status_code == 200

        post4 = niquests.post(url, data='[{"some": "json"}]')
        assert post4.status_code == 200

        with pytest.raises(ValueError):
            niquests.post(url, files=["bad file data"])

    def test_post_with_custom_mapping(self, httpbin):
        class CustomMapping(MutableMapping):
            def __init__(self, *args, **kwargs):
                self.data = dict(*args, **kwargs)

            def __delitem__(self, key):
                del self.data[key]

            def __getitem__(self, key):
                return self.data[key]

            def __setitem__(self, key, value):
                self.data[key] = value

            def __iter__(self):
                return iter(self.data)

            def __len__(self):
                return len(self.data)

        data = CustomMapping({"some": "data"})
        url = httpbin("post")
        found_json = niquests.post(url, data=data).json().get("form")
        assert found_json == {"some": "data"}

        with Session() as s:
            s.params = CustomMapping({"keep": "yes", "remove": "yes"})
            response = s.post(url, params={"remove": None, "add": "yes"})
            assert response.json()["args"] == {"keep": "yes", "add": "yes"}
            assert s.params == {"keep": "yes", "remove": "yes"}

    def test_conflicting_post_params(self, httpbin):
        url = httpbin("post")
        with open("requirements-dev.txt") as f:
            with pytest.raises(ValueError):
                niquests.post(url, data='[{"some": "data"}]', files={"some": f})

    def test_request_ok_set(self, httpbin):
        r = niquests.get(httpbin("status", "404"))
        assert not r.ok
        assert not r

    def test_status_raising(self, httpbin):
        r = niquests.get(httpbin("status", "404"))
        with pytest.raises(niquests.exceptions.HTTPError):
            r.raise_for_status()

        r = niquests.get(httpbin("status", "500"))
        assert not r.ok

    def test_decompress_gzip(self, httpbin):
        r = niquests.get(httpbin("gzip"))
        r.content.decode("ascii")

    @pytest.mark.parametrize("raw", (True, False))
    def test_stream_gzip(self, httpbin, raw):
        with niquests.get(httpbin("gzip"), stream=True) as r:
            assert r.headers["Content-Encoding"] == "gzip"
            iterator = r.iter_raw if raw else r.iter_content
            body = b"".join(iterator(16))
            assert json.loads(gzip.decompress(body) if raw else body)["gzipped"] is True
            assert r.download_progress.total == int(r.headers["Content-Length"])
            assert r.download_progress.percentage == 100
            assert r.download_progress.is_completed
            assert not r.download_progress.any_error

            with pytest.raises(niquests.exceptions.StreamConsumedError):
                iterator(16)
            with pytest.raises(RuntimeError, match="already consumed"):
                r.content

    @pytest.mark.parametrize("raw", (True, False))
    def test_empty_download_progress(self, httpbin, raw):
        with niquests.get(httpbin("status/200"), stream=True) as r:
            chunks = r.iter_raw() if raw else r.iter_content()
            assert list(chunks) == []
            assert r.download_progress.content_length == 0
            assert r.download_progress.percentage == 100
            assert r.download_progress.is_completed
            assert not r.download_progress.any_error

    def test_stream_invalid_gzip(self, httpbin):
        with niquests.get(httpbin("response-headers?Content-Encoding=gzip"), stream=True) as r:
            with pytest.raises(ContentDecodingError):
                next(r.iter_content(16))
            assert r.download_progress.any_error
            assert not r.download_progress.is_completed

    def test_content_invalid_gzip(self, httpbin):
        with niquests.get(httpbin("response-headers?Content-Encoding=gzip"), stream=True) as r:
            with pytest.raises(ContentDecodingError):
                r.content

    @pytest.mark.parametrize(
        "url, params",
        (
            ("/get", {"foo": "føø"}),
            ("/get", {"føø": "føø"}),
            ("/get", {"føø": "føø"}),
            ("/get", {"foo": "foo"}),
            ("ø", {"foo": "foo"}),
        ),
    )
    def test_unicode_get(self, httpbin, url, params):
        niquests.get(httpbin(url), params=params)

    def test_unicode_header_name(self, httpbin):
        niquests.put(
            httpbin("put"),
            headers={"Content-Type": "application/octet-stream"},
            data="\xff",
        )  # compat.str is unicode.

    def test_pyopenssl_redirect(self, httpbin_secure, httpbin_ca_bundle):
        niquests.get(httpbin_secure("status", "301"), verify=httpbin_ca_bundle)

    def test_invalid_ca_certificate_path(self, httpbin_secure):
        INVALID_PATH = "/garbage"
        with pytest.raises(IOError) as e:
            niquests.get(httpbin_secure(), verify=INVALID_PATH)
        assert str(e.value) == f"Could not find a suitable TLS CA certificate bundle, invalid path: {INVALID_PATH}"

    def test_invalid_ssl_certificate_files(self, httpbin_secure):
        INVALID_PATH = "/garbage"
        with pytest.raises(IOError) as e:
            niquests.get(httpbin_secure(), cert=INVALID_PATH)
        assert str(e.value) == f"Could not find the TLS certificate file, invalid path: {INVALID_PATH}"

        with pytest.raises(IOError) as e:
            niquests.get(httpbin_secure(), cert=(".", INVALID_PATH))
        assert str(e.value) == (f"Could not find the TLS key file, invalid path: {INVALID_PATH}")

    def test_ssl_certificate_as_pathlike(self, san_server):
        _, port, ca_bundle = san_server

        s = niquests.Session()

        r = s.get(f"https://localhost:{port}/", verify=Path(ca_bundle))

        assert r.status_code == 204

        s.close()

    @pytest.mark.asyncio
    async def test_async_ssl_certificate_as_pathlike(self, san_server):
        _, port, ca_bundle = san_server

        s = niquests.AsyncSession()

        r = await s.get(f"https://localhost:{port}/", verify=Path(ca_bundle))

        assert r.status_code == 204

        await s.close()

    @pytest.mark.parametrize(
        "env, expected",
        (
            ({}, True),
            ({"REQUESTS_CA_BUNDLE": "/some/path"}, "/some/path"),
            ({"REQUESTS_CA_BUNDLE": ""}, True),
            ({"CURL_CA_BUNDLE": "/some/path"}, "/some/path"),
            ({"CURL_CA_BUNDLE": ""}, True),
            ({"REQUESTS_CA_BUNDLE": "", "CURL_CA_BUNDLE": ""}, True),
            (
                {
                    "REQUESTS_CA_BUNDLE": "/some/path",
                    "CURL_CA_BUNDLE": "/curl/path",
                },
                "/some/path",
            ),
            (
                {
                    "REQUESTS_CA_BUNDLE": "",
                    "CURL_CA_BUNDLE": "/curl/path",
                },
                "/curl/path",
            ),
        ),
    )
    def test_env_cert_bundles(self, httpbin, env, expected):
        s = niquests.Session()
        with mock.patch("os.environ", env):
            settings = s.merge_environment_settings(url=httpbin("get"), proxies={}, stream=False, verify=True, cert=None)
        assert settings["verify"] == expected

    def test_http_with_certificate(self, httpbin):
        r = niquests.get(httpbin(), cert=".")
        assert r.status_code == 200

    @pytest.mark.parametrize(
        "url, proxies, expected",
        (
            pytest.param("http://origin.test", {}, False, id="http"),
            pytest.param("https://origin.test", {}, True, id="https"),
            pytest.param("psse://origin.test", {}, False, id="psse"),
            pytest.param("sse://origin.test", {}, True, id="sse"),
            pytest.param("psse+native://origin.test", {}, False, id="psse-implementation"),
            pytest.param("sse+native://origin.test", {}, True, id="sse-implementation"),
            pytest.param(
                "http://origin.test",
                {"http": "https://proxy.test:8443"},
                False,
                id="http-via-https-proxy",
            ),
            pytest.param(
                "https://origin.test",
                {"https": "https://proxy.test:8443"},
                True,
                id="https-via-https-proxy",
            ),
        ),
    )
    def test_cert_verify_follows_destination_transport(self, url, proxies, expected):
        adapter = HTTPAdapter()
        request = niquests.Request("GET", url).prepare()
        connection = adapter.get_connection(url, proxies)

        try:
            with contextlib.ExitStack() as stack:
                stack.enter_context(mock.patch.object(adapter, "get_connection", return_value=connection))
                stack.enter_context(mock.patch.object(connection, "urlopen", side_effect=_StopSend))
                stack.enter_context(pytest.raises(_StopSend))
                adapter.send(request, proxies=proxies, verify=False)
        finally:
            adapter.close()

        assert hasattr(connection, "_niquests_verify") is expected
        if expected:
            assert connection._niquests_verify is False

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "url, proxies, expected",
        (
            pytest.param("http://origin.test", {}, False, id="http"),
            pytest.param("https://origin.test", {}, True, id="https"),
            pytest.param("psse://origin.test", {}, False, id="psse"),
            pytest.param("sse://origin.test", {}, True, id="sse"),
            pytest.param("psse+native://origin.test", {}, False, id="psse-implementation"),
            pytest.param("sse+native://origin.test", {}, True, id="sse-implementation"),
            pytest.param(
                "http://origin.test",
                {"http": "https://proxy.test:8443"},
                False,
                id="http-via-https-proxy",
            ),
            pytest.param(
                "https://origin.test",
                {"https": "https://proxy.test:8443"},
                True,
                id="https-via-https-proxy",
            ),
        ),
    )
    async def test_async_cert_verify_follows_destination_transport(self, url, proxies, expected):
        adapter = AsyncHTTPAdapter()
        request = niquests.Request("GET", url).prepare()
        connection = await adapter.get_connection(url, proxies)

        async def get_connection(*args, **kwargs):
            return connection

        async def stop_urlopen(*args, **kwargs):
            raise _StopSend

        try:
            with contextlib.ExitStack() as stack:
                stack.enter_context(mock.patch.object(adapter, "get_connection", new=get_connection))
                stack.enter_context(mock.patch.object(connection, "urlopen", new=stop_urlopen))
                stack.enter_context(pytest.raises(_StopSend))
                await adapter.send(request, proxies=proxies, verify=False)
        finally:
            await adapter.close()

        assert hasattr(connection, "_niquests_verify") is expected
        if expected:
            assert connection._niquests_verify is False

    def test_certificate_failure(self, httpbin_secure):
        """
        When underlying SSL problems occur, an SSLError is raised.
        """
        with pytest.raises(RequestsSSLError):
            # Our local httpbin does not have a trusted CA, so this call will
            # fail if we use our default trust bundle.
            niquests.get(httpbin_secure("status", "200"))

    def test_urlencoded_get_query_multivalued_param(self, httpbin):
        r = niquests.get(httpbin("get"), params={"test": ["foo", "baz"]})
        assert r.status_code == 200
        assert r.url == httpbin("get?test=foo&test=baz")

    def test_form_encoded_post_query_multivalued_element(self, httpbin):
        r = niquests.Request(method="POST", url=httpbin("post"), data=dict(test=["foo", "baz"]))
        prep = r.prepare()
        assert prep.body == "test=foo&test=baz"

    def test_different_encodings_dont_break_post(self, httpbin):
        with open(__file__, "rb") as f:
            r = niquests.post(
                httpbin("post"),
                data={"stuff": json.dumps({"a": 123})},
                params={"blah": "asdf1234"},
                files={"file": ("test_niquests.py", f)},
            )
        assert r.status_code == 200

    @pytest.mark.parametrize(
        "data",
        (
            {"stuff": "ëlïxr"},
            {"stuff": "ëlïxr".encode()},
            {"stuff": "elixr"},
            {"stuff": b"elixr"},
        ),
    )
    def test_unicode_multipart_post(self, httpbin, data):
        with open(__file__, "rb") as f:
            r = niquests.post(
                httpbin("post"),
                data=data,
                files={"file": ("test_niquests.py", f)},
            )
        assert r.status_code == 200

    @pytest.mark.parametrize("structured", (False, True))
    def test_multipart_post_with_part_headers(self, httpbin, structured):
        headers = niquests.Request(headers={"X-Part": "first"}).oheaders if structured else {b"X-Part": b"first"}
        files = {"file": ("note.txt", b"hello", "text/plain", headers)}
        r = niquests.post(httpbin("post"), data={"tag": ["foo", "bar"]}, files=files)

        assert r.status_code == 200
        body = r.json()
        assert body["form"] == {"tag": ["foo", "bar"]}
        assert body["files"] == {"file": "hello"}
        assert b"X-Part: first\r\n" in r.request.body
        assert "X-Part" not in body["headers"]

    def test_multipart_invalid_part_header_name(self, httpbin):
        files = {"file": ("note.txt", b"hello", "text/plain", {b"X-\xff": b"value"})}
        with pytest.raises(ValueError, match="non-decodable headers"):
            niquests.post(httpbin("post"), files=files)

    def test_unicode_multipart_post_fieldnames(self, httpbin):
        filename = os.path.splitext(__file__)[0] + ".py"
        with open(filename, "rb") as f:
            r = niquests.Request(
                method="POST",
                url=httpbin("post"),
                data={b"stuff": "elixr"},
                files={"file": ("test_niquests.py", f)},
            )
            prep = r.prepare()

        assert b'name="stuff"' in prep.body
        assert b"name=\"b'stuff'\"" not in prep.body

    def test_unicode_method_name(self, httpbin):
        with open(__file__, "rb") as f:
            files = {"file": f}
            r = niquests.request(
                method="POST",
                url=httpbin("post"),
                files=files,
            )
        assert r.status_code == 200

    def test_unicode_method_name_with_request_object(self, httpbin):
        s = niquests.Session()
        with open(__file__, "rb") as f:
            files = {"file": f}
            req = niquests.Request("POST", httpbin("post"), files=files)
            prep = s.prepare_request(req)
        assert isinstance(prep.method, str)
        assert prep.method == "POST"

        resp = s.send(prep)
        assert resp.status_code == 200

    def test_non_prepared_request_error(self):
        s = niquests.Session()
        req = niquests.Request("POST", "/")

        with pytest.raises(ValueError) as e:
            s.send(req)
        assert str(e.value) == "You can only send PreparedRequests."

    def test_custom_content_type(self, httpbin):
        with open(__file__, "rb") as f1:
            with open(__file__, "rb") as f2:
                data = {"stuff": json.dumps({"a": 123})}
                files = {
                    "file1": ("test_niquests.py", f1),
                    "file2": ("test_requests", f2, "text/py-content-type"),
                }
                r = niquests.post(httpbin("post"), data=data, files=files)
        assert r.status_code == 200
        assert b"text/py-content-type" in r.request.body

    def test_hook_receives_request_arguments(self, httpbin):
        def hook(resp, **kwargs):
            assert resp is not None
            assert kwargs != {}

        s = niquests.Session()
        r = niquests.Request("GET", httpbin(), hooks={"response": hook})
        prep = s.prepare_request(r)
        s.send(prep)

    @pytest.mark.parametrize("missing", ["request", "session"])
    def test_merge_hooks_with_none(self, httpbin, missing):
        calls = []
        with Session() as s:
            request = niquests.Request("GET", httpbin("get"))
            if missing == "request":
                request.hooks = None
                s.hooks["response"].append(calls.append)
            else:
                s.hooks = None
                request.hooks["response"].append(calls.append)
            response = s.send(s.prepare_request(request))
            assert calls == [response]

    def test_session_hooks_are_used_with_no_request_hooks(self, httpbin):
        def hook(*args, **kwargs):
            pass

        s = niquests.Session()
        s.hooks["response"].append(hook)
        r = niquests.Request("GET", httpbin())
        prep = s.prepare_request(r)
        assert prep.hooks["response"] != []
        assert prep.hooks["response"] == [hook]

    def test_session_pre_request_fired(self, httpbin):
        hook_called = False

        def hook(*args, **kwargs):
            nonlocal hook_called
            hook_called = True

        s = niquests.Session()
        s.hooks["pre_request"] = [hook]

        s.get(httpbin())

        assert hook_called

        hook_called = False

        s.hooks["pre_request"] = []

        s.get(httpbin(), hooks={"pre_request": [hook]})

        assert hook_called

    def test_session_pre_request_fired_on_send(self, httpbin):
        """Regression: pre_request must also fire when calling Session.send()
        directly with a manually-prepared PreparedRequest (jawah/niquests#389)."""
        call_count = 0

        def hook(*args, **kwargs):
            nonlocal call_count
            call_count += 1

        s = niquests.Session()

        req = niquests.Request("GET", httpbin(), hooks={"pre_request": [hook]})
        s.send(req.prepare())

        assert call_count == 1

        # And ensure it still fires exactly once through the high-level API
        # (i.e. no double-dispatch regression).
        call_count = 0
        s.get(httpbin(), hooks={"pre_request": [hook]})
        assert call_count == 1

    def test_session_hooks_are_overridden_by_request_hooks(self, httpbin):
        def hook1(*args, **kwargs):
            pass

        def hook2(*args, **kwargs):
            pass

        assert hook1 is not hook2
        s = niquests.Session()
        s.hooks["response"].append(hook2)
        r = niquests.Request("GET", httpbin(), hooks={"response": [hook1]})
        prep = s.prepare_request(r)
        assert prep.hooks["response"] == [hook1]

    def test_prepared_request_hook(self, httpbin):
        def hook(resp, **kwargs):
            resp.hook_working = True
            return resp

        req = niquests.Request("GET", httpbin(), hooks={"response": hook})
        prep = req.prepare()

        s = niquests.Session()
        s.proxies = getproxies()
        resp = s.send(prep)

        assert hasattr(resp, "hook_working")

    @pytest.mark.parametrize("prepared", (False, True))
    def test_register_unknown_hook(self, httpbin, prepared):
        req = niquests.Request("GET", httpbin("get"))
        if prepared:
            req = req.prepare()
        with pytest.raises(ValueError, match="Unsupported event"):
            req.register_hook("unknown", repr)

    @pytest.mark.parametrize("prepared", (False, True))
    def test_deregister_hook(self, httpbin, prepared):
        def hook(request, **kwargs):
            request.headers["X-Removed"] = "yes"

        req = niquests.Request("GET", httpbin("headers"), hooks={"pre_request": hook})
        if prepared:
            req = req.prepare()

        assert req.deregister_hook("pre_request", hook) is True
        assert req.deregister_hook("pre_request", hook) is False
        with niquests.Session() as s:
            r = s.send(req if prepared else req.prepare())
        assert "X-Removed" not in r.json()["headers"]

    def test_prepared_from_session(self, httpbin):
        class DummyAuth(niquests.auth.AuthBase):
            def __call__(self, r):
                r.headers["Dummy-Auth-Test"] = "dummy-auth-test-ok"
                return r

        req = niquests.Request("GET", httpbin("headers"))
        assert not req.auth

        s = niquests.Session()
        s.auth = DummyAuth()

        prep = s.prepare_request(req)
        resp = s.send(prep)

        assert resp.json()["headers"]["Dummy-Auth-Test"] == "dummy-auth-test-ok"

    def test_prepare_request_with_bytestring_url(self):
        req = niquests.Request("GET", b"https://httpbingo.org/")
        s = niquests.Session()
        prep = s.prepare_request(req)
        assert prep.url == "https://httpbingo.org/"

    def test_request_with_bytestring_host(self, httpbin):
        s = niquests.Session()
        resp = s.request(
            "GET",
            httpbin("cookies/set?cookie=value"),
            allow_redirects=False,
            headers={"Host": b"httpbingo.org"},
        )
        assert resp.cookies.get("cookie") == "value"

    @pytest.mark.parametrize("binary", (False, True))
    def test_links(self, binary):
        r = niquests.Response()
        r.headers = {
            "cache-control": "public, max-age=60, s-maxage=60",
            "connection": "keep-alive",
            "content-encoding": "gzip",
            "content-type": "application/json; charset=utf-8",
            "date": "Sat, 26 Jan 2013 16:47:56 GMT",
            "etag": '"6ff6a73c0e446c1f61614769e3ceb778"',
            "last-modified": "Sat, 26 Jan 2013 16:22:39 GMT",
            "link": (
                "<https://api.github.com/users/kennethreitz/repos?"
                'page=2&per_page=10>; rel="next", <https://api.github.'
                "com/users/kennethreitz/repos?page=7&per_page=10>; "
                ' rel="last"'
            ),
            "server": "GitHub.com",
            "status": "200 OK",
            "vary": "Accept",
            "x-content-type-options": "nosniff",
            "x-github-media-type": "github.beta",
            "x-ratelimit-limit": "60",
            "x-ratelimit-remaining": "57",
        }
        if binary:
            r.headers["link"] = r.headers["link"].encode()
        assert r.links["next"]["rel"] == "next"

    def test_cookie_parameters(self):
        key = "some_cookie"
        value = "some_value"
        secure = True
        domain = "test.com"
        rest = {"HttpOnly": True}

        jar = niquests.cookies.RequestsCookieJar()
        jar.set(key, value, secure=secure, domain=domain, rest=rest)

        assert len(jar) == 1
        assert not jar.multiple_domains()
        assert "some_cookie" in jar

        cookie = list(jar)[0]
        assert cookie.secure == secure
        assert cookie.domain == domain
        assert cookie._rest["HttpOnly"] == rest["HttpOnly"]

    def test_cookie_as_dict_keeps_len(self):
        key = "some_cookie"
        value = "some_value"

        key1 = "some_cookie1"
        value1 = "some_value1"

        jar = niquests.cookies.RequestsCookieJar()
        jar.set(key, value)
        jar.set(key1, value1)

        d1 = dict(jar)
        d2 = dict(jar.iteritems())
        d3 = dict(jar.items())

        assert len(jar) == 2
        assert len(d1) == 2
        assert len(d2) == 2
        assert len(d3) == 2

    def test_cookie_as_dict_keeps_items(self):
        key = "some_cookie"
        value = "some_value"

        key1 = "some_cookie1"
        value1 = "some_value1"

        jar = niquests.cookies.RequestsCookieJar()
        jar.set(key, value)
        jar.set(key1, value1)

        d1 = dict(jar)
        d2 = dict(jar.iteritems())
        d3 = dict(jar.items())

        assert d1["some_cookie"] == "some_value"
        assert d2["some_cookie"] == "some_value"
        assert d3["some_cookie1"] == "some_value1"

    def test_cookie_as_dict_keys(self):
        key = "some_cookie"
        value = "some_value"

        key1 = "some_cookie1"
        value1 = "some_value1"

        jar = niquests.cookies.RequestsCookieJar()
        jar.set(key, value)
        jar.set(key1, value1)

        keys = jar.keys()
        assert keys == list(keys)
        # make sure one can use keys multiple times
        assert list(keys) == list(keys)

    def test_cookie_as_dict_values(self):
        key = "some_cookie"
        value = "some_value"

        key1 = "some_cookie1"
        value1 = "some_value1"

        jar = niquests.cookies.RequestsCookieJar()
        jar.set(key, value)
        jar.set(key1, value1)

        values = jar.values()
        assert values == list(values)
        # make sure one can use values multiple times
        assert list(values) == list(values)

    def test_cookie_as_dict_items(self):
        key = "some_cookie"
        value = "some_value"

        key1 = "some_cookie1"
        value1 = "some_value1"

        jar = niquests.cookies.RequestsCookieJar()
        jar.set(key, value)
        jar.set(key1, value1)

        items = jar.items()
        assert items == list(items)
        # make sure one can use items multiple times
        assert list(items) == list(items)

    def test_cookie_duplicate_names_different_domains(self):
        key = "some_cookie"
        value = "some_value"
        domain1 = "test1.com"
        domain2 = "test2.com"

        jar = niquests.cookies.RequestsCookieJar()
        jar.set(key, value, domain=domain1)
        jar.set(key, value, domain=domain2)
        assert key in jar
        items = jar.items()
        assert len(items) == 2

        # Verify that CookieConflictError is raised if domain is not specified
        with pytest.raises(niquests.cookies.CookieConflictError):
            jar.get(key)

        # Verify that CookieConflictError is not raised if domain is specified
        cookie = jar.get(key, domain=domain1)
        assert cookie == value

    def test_cookie_duplicate_names_raises_cookie_conflict_error(self):
        key = "some_cookie"
        value = "some_value"
        path = "some_path"

        jar = niquests.cookies.RequestsCookieJar()
        jar.set(key, value, path=path)
        jar.set(key, value)
        with pytest.raises(niquests.cookies.CookieConflictError):
            jar.get(key)

    def test_cookie_policy_copy(self):
        class MyCookiePolicy(cookielib.DefaultCookiePolicy):
            pass

        jar = niquests.cookies.RequestsCookieJar()
        jar.set_policy(MyCookiePolicy())
        assert isinstance(jar.copy().get_policy(), MyCookiePolicy)

    def test_cookie_allow_localhost_default(self, san_server):
        server, port, ca_bundle = san_server

        s = niquests.Session()

        r = s.get(f"https://localhost:{port}/", verify=ca_bundle)

        assert r.cookies
        assert r.cookies["hello"] == "world"

        r = s.get(f"https://localhost:{port}/", verify=ca_bundle)

        assert "x-cookie-pass" in r.headers
        assert r.headers["x-cookie-pass"] == "1"

    def test_time_elapsed_blank(self, httpbin):
        r = niquests.get(httpbin("get"))
        td = r.elapsed
        total_seconds = (td.microseconds + (td.seconds + td.days * 24 * 3600) * 10**6) / 10**6
        assert total_seconds > 0.0

    def test_empty_response(self):
        r = niquests.Response()
        assert r.content is None
        assert r.conn_info is None
        assert r.ocsp_verified is None
        assert not r.oheaders
        assert not r.otrailers
        assert r.raise_for_status() is r
        assert repr(r) == "<Response Dummy [None]>"

    def test_response_is_iterable(self):
        r = niquests.Response()
        io = StringIO("abc")
        read_ = io.read

        def read_mock(amt, decode_content=None):
            return read_(amt)

        setattr(io, "read", read_mock)
        r.raw = io
        assert next(iter(r))
        io.close()

    def test_response_decode_unicode(self):
        """When called with decode_unicode, Response.iter_content should always
        return unicode.
        """
        r = niquests.Response()
        r._content_consumed = True
        r._content = b"the content"
        r.encoding = "ascii"

        chunks = r.iter_content(decode_unicode=True)
        assert all(isinstance(chunk, str) for chunk in chunks)

        # also for streaming
        r = niquests.Response()
        r.raw = io.BytesIO(b"the content")
        r.encoding = "ascii"
        chunks = r.iter_content(decode_unicode=True)
        assert all(isinstance(chunk, str) for chunk in chunks)

    def test_response_reason_unicode(self):
        # check for unicode HTTP status
        r = niquests.Response()
        r.url = "unicode URL"
        r.reason = "Komponenttia ei löydy".encode()
        r.status_code = 404
        r.encoding = None
        assert not r.ok  # old behaviour - crashes here

    def test_response_reason_unicode_fallback(self):
        # check raise_status falls back to ISO-8859-1
        r = niquests.Response()
        r.url = "some url"
        reason = "Komponenttia ei löydy"
        r.reason = reason.encode("latin-1")
        r.status_code = 500
        r.encoding = None
        with pytest.raises(niquests.exceptions.HTTPError) as e:
            r.raise_for_status()
        assert reason in e.value.args[0]

    @pytest.mark.parametrize("iterator", (niquests.Response.iter_content, niquests.Response.iter_raw))
    def test_response_chunk_size_type(self, iterator):
        """Ensure that chunk_size is passed as None or an integer, otherwise
        raise a TypeError.
        """
        r = niquests.Response()
        r.raw = io.BytesIO(b"abc")
        assert list(iterator(r, 1)) == [b"a", b"b", b"c"]

        r = niquests.Response()
        r.raw = io.BytesIO(b"the content")
        chunks = iterator(r, None)
        assert list(chunks) == [b"the content"]

        r = niquests.Response()
        r.raw = io.BytesIO(b"the content")
        with pytest.raises(TypeError):
            iterator(r, "1024")

    @pytest.mark.parametrize(
        "exception, args, expected",
        (
            (urllib3.exceptions.ProtocolError, tuple(), ChunkedEncodingError),
            (urllib3.exceptions.DecodeError, tuple(), ContentDecodingError),
            (urllib3.exceptions.ReadTimeoutError, (None, "", ""), ConnectionError),
            (urllib3.exceptions.SSLError, tuple(), RequestsSSLError),
        ),
    )
    def test_iter_content_wraps_exceptions(self, httpbin, exception, args, expected):
        r = niquests.Response()
        r.raw = mock.Mock()
        # ReadTimeoutError can't be initialized by mock
        # so we'll manually create the instance with args
        r.raw.stream.side_effect = exception(*args)

        with pytest.raises(expected):
            next(r.iter_content(1024))

    @pytest.mark.parametrize("stream", (False, True))
    def test_request_and_response_are_pickleable(self, httpbin, stream):
        r = niquests.get(httpbin("get"), stream=stream)
        assert not r.otrailers

        # verify we can pickle the original request
        assert pickle.loads(pickle.dumps(r.request))

        # verify we can pickle the response and that we have access to
        # the original request.
        pr = pickle.loads(pickle.dumps(r))
        assert r.request.url == pr.request.url
        assert r.request.headers == pr.request.headers
        assert pr.raw is None
        assert pr.oheaders.content_type == r.oheaders.content_type
        assert not pr.otrailers
        assert pr.json()["url"] == r.url

    def test_unpickle_response_without_trailers(self):
        # Older pickles did not include the trailers mapping.
        state = niquests.Response().__getstate__()
        state.pop("trailers", None)
        r = niquests.Response.__new__(niquests.Response)
        r.__setstate__(state)
        assert not r.trailers
        assert not r.otrailers

    @pytest.mark.asyncio
    async def test_async_response_pickling(self, httpbin):
        async with await niquests.aget(httpbin("get"), stream=True) as r:
            with pytest.raises(TypeError, match=r"await response\.content"):
                pickle.dumps(r)

            content = await r.content
            pr = pickle.loads(pickle.dumps(r))

        assert pr.raw is None
        assert await pr.content == content
        assert (await pr.json())["url"] == r.url

    @pytest.mark.asyncio
    async def test_async_response_pickling_after_iteration(self, httpbin):
        async with await niquests.aget(httpbin("get"), stream=True) as r:
            assert [chunk async for chunk in await r.iter_content(128)]
            with pytest.raises(TypeError, match=r"await response\.content"):
                pickle.dumps(r)

    def test_prepared_request_is_pickleable(self, httpbin):
        p = niquests.Request("GET", httpbin("get")).prepare()

        # Verify PreparedRequest can be pickled and unpickled
        r = pickle.loads(pickle.dumps(p))
        assert r.url == p.url
        assert r.headers == p.headers
        assert r.body == p.body

        # Verify unpickled PreparedRequest sends properly
        s = niquests.Session()
        resp = s.send(r)
        assert resp.status_code == 200

    def test_prepared_request_with_file_is_pickleable(self, httpbin):
        with open(__file__, "rb") as f:
            r = niquests.Request("POST", httpbin("post"), files={"file": f})
            p = r.prepare()

        # Verify PreparedRequest can be pickled and unpickled
        r = pickle.loads(pickle.dumps(p))
        assert r.url == p.url
        assert r.headers == p.headers
        assert r.body == p.body

        # Verify unpickled PreparedRequest sends properly
        s = niquests.Session()
        resp = s.send(r)
        assert resp.status_code == 200

    def test_prepared_request_with_hook_is_pickleable(self, httpbin):
        r = niquests.Request("GET", httpbin("get"), hooks=default_hooks())
        p = r.prepare()

        # Verify PreparedRequest can be pickled
        r = pickle.loads(pickle.dumps(p))
        assert r.url == p.url
        assert r.headers == p.headers
        assert r.body == p.body
        assert r.hooks == p.hooks

        # Verify unpickled PreparedRequest sends properly
        s = niquests.Session()
        resp = s.send(r)
        assert resp.status_code == 200

    def test_cannot_send_unprepared_requests(self, httpbin):
        r = niquests.Request(url=httpbin())
        with pytest.raises(ValueError):
            niquests.Session().send(r)

    def test_http_error(self):
        error = niquests.exceptions.HTTPError()
        assert not error.response
        response = niquests.Response()
        error = niquests.exceptions.HTTPError(response=response)
        assert error.response == response
        error = niquests.exceptions.HTTPError("message", response=response)
        assert str(error) == "message"
        assert error.response == response

    def test_session_pickling(self, httpbin):
        with niquests.Session(base_url=httpbin(), headers={"X-Test": "pickle"}, auth=("user", "pass")) as s:
            s.get("/cookies/set?foo=bar", allow_redirects=False)
            s.quic_cache_layer.add_domain("example.test", alt_port=8443)
            s.quic_cache_layer.exclude_domain("excluded.test")
            data = pickle.dumps(s)

        with pickle.loads(data) as s:
            r = s.send(s.prepare_request(niquests.Request("GET", "/headers")))
            self._check_pickled_session(s, r)

    @pytest.mark.asyncio
    async def test_async_session_pickling(self, httpbin):
        async with niquests.AsyncSession(base_url=httpbin(), headers={"X-Test": "pickle"}, auth=("user", "pass")) as s:
            await s.get("/cookies/set?foo=bar", allow_redirects=False)
            s.quic_cache_layer.add_domain("example.test", alt_port=8443)
            s.quic_cache_layer.exclude_domain("excluded.test")
            data = pickle.dumps(s)

        async with pickle.loads(data) as s:
            r = await s.get("/headers")
            self._check_pickled_session(s, r)

    def _check_pickled_session(self, s, r):
        assert r.status_code == 200
        headers = r.json()["headers"]
        assert headers["X-Test"] == "pickle"
        assert headers["Authorization"] == "Basic dXNlcjpwYXNz"
        assert headers["Cookie"] == "foo=bar"

        cache = s.quic_cache_layer
        assert cache["example.test", 443] == ("example.test", 8443)
        cache.add_domain("excluded.test")
        assert ("excluded.test", 443) not in cache
        cache.add_domain("excluded.test", port=8443)
        assert cache["excluded.test", 8443] == ("excluded.test", 8443)

        # Removing a cached domain also excludes it from future additions.
        del cache["example.test", 443]
        cache.add_domain("example.test")
        assert ("example.test", 443) not in cache

    def test_session_pickled_without_json_encoder(self, httpbin):
        with niquests.Session() as s:
            state = s.__getstate__()
        del state["json_encoder"]
        restored = niquests.Session.__new__(niquests.Session)
        restored.__setstate__(state)
        with restored:
            r = restored.post(httpbin("post"), json={"value": 42})
            assert r.json()["json"] == {"value": 42}

    @pytest.mark.asyncio
    async def test_async_session_pickled_without_json_encoder(self, httpbin):
        async with niquests.AsyncSession() as s:
            state = s.__getstate__()
        del state["json_encoder"]
        restored = niquests.AsyncSession.__new__(niquests.AsyncSession)
        restored.__setstate__(state)
        async with restored:
            r = await restored.post(httpbin("post"), json={"value": 42})
            assert r.json()["json"] == {"value": 42}

    @pytest.mark.asyncio
    async def test_deprecated_max_in_flight_multiplexed(self):
        with pytest.warns(DeprecationWarning, match="max_in_flight_multiplexed is deprecated"):
            adapter = HTTPAdapter(max_in_flight_multiplexed=1)
        adapter.close()
        with pytest.warns(DeprecationWarning, match="max_in_flight_multiplexed is deprecated"):
            async_adapter = AsyncHTTPAdapter(max_in_flight_multiplexed=1)
        await async_adapter.close()

    def test_legacy_adapter_send(self, httpbin):
        # The module name test_requests must not be mistaken for requests.adapters.
        class LegacyAdapter(HTTPAdapter):
            def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
                return super().send(request, stream, timeout, verify, cert, proxies)

        with Session() as s:
            adapter = LegacyAdapter()
            s.mount(httpbin(), adapter)
            with s.post(httpbin("post"), data=b"payload", stream=True, timeout=5) as r:
                assert r.connection is adapter
                assert r.json()["data"] == "payload"

    def test_adapter_pickling(self, httpbin):
        retry = urllib3.util.Retry(total=1, status_forcelist=[503])
        with niquests.Session(retries=retry, disable_http2=True, disable_http3=True) as s:
            adapter = pickle.loads(pickle.dumps(s.get_adapter(httpbin())))
            s.mount(httpbin(), adapter)
            assert s.get(httpbin("get")).connection is adapter
            with pytest.raises(RetryError):
                s.get(httpbin("status/503"))

    @pytest.mark.asyncio
    async def test_async_adapter_pickling(self, httpbin):
        retry = urllib3.util.Retry(total=1, status_forcelist=[503])
        async with niquests.AsyncSession(retries=retry, disable_http2=True, disable_http3=True) as s:
            adapter = pickle.loads(pickle.dumps(s.get_adapter(httpbin())))
            s.mount(httpbin(), adapter)
            assert (await s.get(httpbin("get"))).connection is adapter
            with pytest.raises(RetryError):
                await s.get(httpbin("status/503"))

    def test_fixes_1329(self, httpbin):
        """Ensure that header updates are done case-insensitively."""
        s = niquests.Session()
        s.headers.update({"ACCEPT": "BOGUS"})
        s.headers.update({"accept": "application/json"})
        r = s.get(httpbin("get"))
        headers = r.request.headers
        assert headers["accept"] == "application/json"
        assert headers["Accept"] == "application/json"
        assert headers["ACCEPT"] == "application/json"

    def test_uppercase_scheme_redirect(self, httpbin):
        parts = urlparse(httpbin("html"))
        url = "HTTP://" + parts.netloc + parts.path
        r = niquests.get(httpbin("redirect-to"), params={"url": url})
        assert r.status_code == 200
        assert r.url.lower() == url.lower()

    def test_transport_adapter_ordering(self):
        s = niquests.Session()
        order = ["http+unix://", "https://", "http://"]
        assert order == list(s.adapters)
        s.mount("http://git", HTTPAdapter())
        s.mount("http://github", HTTPAdapter())
        s.mount("http://github.com", HTTPAdapter())
        s.mount("http://github.com/about/", HTTPAdapter())
        order = [
            "http://github.com/about/",
            "http://github.com",
            "http://github",
            "http+unix://",
            "http://git",
            "https://",
            "http://",
        ]
        assert order == list(s.adapters)
        s.mount("http://gittip", HTTPAdapter())
        s.mount("http://gittip.com", HTTPAdapter())
        s.mount("http://gittip.com/about/", HTTPAdapter())
        order = [
            "http://github.com/about/",
            "http://gittip.com/about/",
            "http://github.com",
            "http://gittip.com",
            "http://github",
            "http://gittip",
            "http+unix://",
            "http://git",
            "https://",
            "http://",
        ]
        assert order == list(s.adapters)
        s2 = niquests.Session()
        s2.adapters = {"http://": HTTPAdapter()}
        s2.mount("https://", HTTPAdapter())
        assert "http://" in s2.adapters
        assert "https://" in s2.adapters

    @pytest.mark.asyncio
    @pytest.mark.parametrize("scheme, prefix", [("ws", "http://"), ("wss", "https://")])
    async def test_websocket_without_http_adapter(self, scheme, prefix):
        url = f"{scheme}://example.test/"
        with Session() as s:
            s.adapters.pop(prefix).close()
            with pytest.raises(InvalidSchema, match=r"pip install niquests\[ws\]"):
                s.get(url)
        async with niquests.AsyncSession() as s:
            await s.adapters.pop(prefix).close()
            with pytest.raises(InvalidSchema, match=r"pip install niquests\[ws\]"):
                await s.get(url)

    def test_session_get_adapter_prefix_matching(self):
        prefix = "https://example.com"
        more_specific_prefix = prefix + "/some/path"

        url_matching_only_prefix = prefix + "/another/path"
        url_matching_more_specific_prefix = more_specific_prefix + "/longer/path"
        url_not_matching_prefix = "https://another.example.com/"

        s = niquests.Session()
        prefix_adapter = HTTPAdapter()
        more_specific_prefix_adapter = HTTPAdapter()
        s.mount(prefix, prefix_adapter)
        s.mount(more_specific_prefix, more_specific_prefix_adapter)

        assert s.get_adapter(url_matching_only_prefix) is prefix_adapter
        assert s.get_adapter(url_matching_more_specific_prefix) is more_specific_prefix_adapter
        assert s.get_adapter(url_not_matching_prefix) not in (
            prefix_adapter,
            more_specific_prefix_adapter,
        )

    def test_session_get_adapter_prefix_matching_mixed_case(self):
        mixed_case_prefix = "hTtPs://eXamPle.CoM/MixEd_CAse_PREfix"
        url_matching_prefix = mixed_case_prefix + "/full_url"

        s = niquests.Session()
        my_adapter = HTTPAdapter()
        s.mount(mixed_case_prefix, my_adapter)

        assert s.get_adapter(url_matching_prefix) is my_adapter

    def test_session_get_adapter_prefix_matching_is_case_insensitive(self):
        mixed_case_prefix = "hTtPs://eXamPle.CoM/MixEd_CAse_PREfix"
        url_matching_prefix_with_different_case = "HtTpS://exaMPLe.cOm/MiXeD_caSE_preFIX/another_url"

        s = niquests.Session()
        my_adapter = HTTPAdapter()
        s.mount(mixed_case_prefix, my_adapter)

        assert s.get_adapter(url_matching_prefix_with_different_case) is my_adapter

    def test_header_remove_is_case_insensitive(self, httpbin):
        # From issue #1321
        s = niquests.Session()
        s.headers["foo"] = "bar"
        r = s.get(httpbin("get"), headers={"FOO": None})
        assert "foo" not in r.request.headers

    def test_params_are_merged_case_sensitive(self, httpbin):
        s = niquests.Session()
        s.params["foo"] = "bar"
        r = s.get(httpbin("get"), params={"FOO": "bar"})
        assert r.json()["args"] == {"foo": "bar", "FOO": "bar"}

    def test_long_authinfo_in_url(self):
        url = "http://{}:{}@{}:9000/path?query#frag".format(
            "E8A3BE87-9E3F-4620-8858-95478E385B5B",
            "EA770032-DA4D-4D84-8CE9-29C6D910BF1E",
            "exactly-------------sixty-----------three------------characters",
        )
        r = niquests.Request("GET", url).prepare()
        assert r.url == url

    def test_header_keys_are_native(self, httpbin):
        headers = {"unicode": "blah", b"byte": "blah"}
        r = niquests.Request("GET", httpbin("get"), headers=headers)
        p = r.prepare()

        # This is testing that they are builtin strings. A bit weird, but there
        # we go.
        assert "unicode" in p.headers.keys()
        assert "byte" in p.headers.keys()

    def test_header_validation(self, httpbin):
        """Ensure prepare_headers regex isn't flagging valid header contents."""
        valid_headers = {
            "foo": "bar baz qux",
            "bar": b"fbbq",
            "baz": "",
            "qux": "1",
        }
        r = niquests.get(httpbin("get"), headers=valid_headers)
        for key in valid_headers.keys():
            assert valid_headers[key] == r.request.headers[key]

    @pytest.mark.parametrize(
        "invalid_header, key",
        (
            ({"foo": ...}, "foo"),
            ({"bar": {"foo": "bar"}}, "bar"),
            ({"baz": ["foo", "bar"]}, "baz"),
        ),
    )
    def test_header_value_not_str(self, httpbin, invalid_header, key):
        """Ensure the header value is of type string or bytes as
        per discussion in GH issue #3386
        """
        with pytest.raises(InvalidHeader) as excinfo:
            niquests.get(httpbin("get"), headers=invalid_header)
        assert key in str(excinfo.value)

    @pytest.mark.parametrize(
        "invalid_header",
        (
            {"foo": "bar\r\nbaz: qux"},
            {"foo": "bar\n\rbaz: qux"},
            {"foo": "bar\nbaz: qux"},
            {"foo": "bar\rbaz: qux"},
            {"fo\ro": "bar"},
            {"fo\r\no": "bar"},
            {"fo\n\ro": "bar"},
            {"fo\no": "bar"},
        ),
    )
    def test_header_no_return_chars(self, httpbin, invalid_header):
        """Ensure that a header containing return character sequences raise an
        exception. Otherwise, multiple headers are created from single string.
        """
        with pytest.raises(InvalidHeader):
            niquests.get(httpbin("get"), headers=invalid_header)

    @pytest.mark.parametrize(
        "invalid_header",
        (
            {" foo": "bar"},
            {"\tfoo": "bar"},
            {"    foo": "bar"},
            {"foo": " bar"},
            {"foo": "    bar"},
            {"foo": "\tbar"},
            {" ": "bar"},
        ),
    )
    def test_header_no_leading_space(self, httpbin, invalid_header):
        """Ensure headers containing leading whitespace raise
        InvalidHeader Error before sending.
        """
        with pytest.raises(InvalidHeader):
            niquests.get(httpbin("get"), headers=invalid_header)

    def test_header_with_subclass_types(self, httpbin):
        """If the subclasses does not behave *exactly* like
        the base bytes/str classes, this is not supported.
        This test is for backwards compatibility.
        """

        class MyString(str):
            pass

        class MyBytes(bytes):
            pass

        r_str = niquests.get(httpbin("get"), headers={MyString("x-custom"): "myheader"})
        assert r_str.request.headers["x-custom"] == "myheader"

        r_bytes = niquests.get(httpbin("get"), headers={MyBytes(b"x-custom"): b"myheader"})
        assert r_bytes.request.headers["x-custom"] == b"myheader"

        r_mixed = niquests.get(httpbin("get"), headers={MyString("x-custom"): MyBytes(b"myheader")})
        assert r_mixed.request.headers["x-custom"] == b"myheader"

    @pytest.mark.parametrize("files", ("foo", b"foo", bytearray(b"foo")))
    def test_can_send_objects_with_files(self, httpbin, files):
        data = {"a": "this is a string"}
        files = {"b": files}
        r = niquests.Request("POST", httpbin("post"), data=data, files=files)
        p = r.prepare()
        assert "multipart/form-data" in p.headers["Content-Type"]

    def test_can_send_file_object_with_non_string_filename(self, httpbin):
        f = io.BytesIO()
        f.name = 2
        r = niquests.Request("POST", httpbin("post"), files={"f": f})
        p = r.prepare()

        assert "multipart/form-data" in p.headers["Content-Type"]

    def test_autoset_header_values_are_native(self, httpbin):
        data = "this is a string"
        length = "16"
        req = niquests.Request("POST", httpbin("post"), data=data)
        p = req.prepare()

        assert p.headers["Content-Length"] == length

    def test_nonhttp_schemes_dont_check_URLs(self):
        test_urls = (
            "data:image/gif;base64,R0lGODlhAQABAHAAACH5BAUAAAAALAAAAAABAAEAAAICRAEAOw==",
            "file:///etc/passwd",
            "magnet:?xt=urn:btih:be08f00302bc2d1d3cfa3af02024fa647a271431",
        )
        for test_url in test_urls:
            req = niquests.Request("GET", test_url)
            preq = req.prepare()
            assert test_url == preq.url

    def test_auth_is_stripped_on_http_downgrade(self, httpbin, httpbin_secure, httpbin_ca_bundle):
        r = niquests.get(
            httpbin_secure("redirect-to"),
            params={"url": httpbin("get")},
            auth=("user", "pass"),
            verify=httpbin_ca_bundle,
        )
        assert r.history[0].request.headers["Authorization"]
        assert "Authorization" not in r.request.headers

    def test_auth_is_retained_for_redirect_on_host(self, httpbin):
        r = niquests.get(httpbin("redirect/1"), auth=("user", "pass"))
        h1 = r.history[0].request.headers["Authorization"]
        h2 = r.request.headers["Authorization"]

        assert h1 == h2

    def test_should_strip_auth_host_change(self):
        s = niquests.Session()
        assert s.should_strip_auth("http://example.com/foo", "http://another.example.com/")

    def test_should_strip_auth_http_downgrade(self):
        s = niquests.Session()
        assert s.should_strip_auth("https://example.com/foo", "http://example.com/bar")

    def test_should_strip_auth_https_upgrade(self):
        s = niquests.Session()
        assert not s.should_strip_auth("http://example.com/foo", "https://example.com/bar")
        assert not s.should_strip_auth("http://example.com:80/foo", "https://example.com/bar")
        assert not s.should_strip_auth("http://example.com/foo", "https://example.com:443/bar")
        # Non-standard ports should trigger stripping
        assert s.should_strip_auth("http://example.com:8080/foo", "https://example.com/bar")
        assert s.should_strip_auth("http://example.com/foo", "https://example.com:8443/bar")

    def test_should_strip_auth_port_change(self):
        s = niquests.Session()
        assert s.should_strip_auth("http://example.com:1234/foo", "https://example.com:4321/bar")

    @pytest.mark.parametrize(
        "old_uri, new_uri",
        (
            ("https://example.com:443/foo", "https://example.com/bar"),
            ("http://example.com:80/foo", "http://example.com/bar"),
            ("https://example.com/foo", "https://example.com:443/bar"),
            ("http://example.com/foo", "http://example.com:80/bar"),
        ),
    )
    def test_should_strip_auth_default_port(self, old_uri, new_uri):
        s = niquests.Session()
        assert not s.should_strip_auth(old_uri, new_uri)

    def test_manual_redirect_with_partial_body_read(self, httpbin):
        s = niquests.Session()
        r1 = s.get(httpbin("redirect/2"), allow_redirects=False, stream=True)
        assert r1.is_redirect
        rg = s.resolve_redirects(r1, r1.request, stream=True)

        # read only the first eight bytes of the response body,
        # then follow the redirect
        r1.iter_content(8)
        r2 = next(rg)
        assert r2.is_redirect

        # read all of the response via iter_content,
        # then follow the redirect
        for _ in r2.iter_content():
            pass
        r3 = next(rg)
        assert not r3.is_redirect

    def test_prepare_body_position_non_stream(self):
        data = b"the data"
        prep = niquests.Request("GET", "http://example.com", data=data).prepare()
        assert prep._body_position is None

    def test_rewind_body(self):
        data = io.BytesIO(b"the data")
        prep = niquests.Request("GET", "http://example.com", data=data).prepare()
        assert prep._body_position == 0
        assert prep.body.read() == b"the data"

        # the data has all been read
        assert prep.body.read() == b""

        # rewind it back
        niquests.utils.rewind_body(prep)
        assert prep.body.read() == b"the data"

    def test_rewind_partially_read_body(self):
        data = io.BytesIO(b"the data")
        data.read(4)  # read some data
        prep = niquests.Request("GET", "http://example.com", data=data).prepare()
        assert prep._body_position == 4
        assert prep.body.read() == b"data"

        # the data has all been read
        assert prep.body.read() == b""

        # rewind it back
        niquests.utils.rewind_body(prep)
        assert prep.body.read() == b"data"

    def test_rewind_body_no_seek(self):
        class BadFileObj:
            def __init__(self, data):
                self.data = data

            def tell(self):
                return 0

            def __iter__(self):
                return

        data = BadFileObj("the data")
        prep = niquests.Request("GET", "http://example.com", data=data).prepare()
        assert prep._body_position == 0

        with pytest.raises(UnrewindableBodyError) as e:
            niquests.utils.rewind_body(prep)

        assert "Unable to rewind request body" in str(e)

    def test_rewind_body_failed_seek(self):
        class BadFileObj:
            def __init__(self, data):
                self.data = data

            def tell(self):
                return 0

            def seek(self, pos, whence=0):
                raise OSError()

            def __iter__(self):
                return

        data = BadFileObj("the data")
        prep = niquests.Request("GET", "http://example.com", data=data).prepare()
        assert prep._body_position == 0

        with pytest.raises(UnrewindableBodyError) as e:
            niquests.utils.rewind_body(prep)

        assert "error occurred when rewinding request body" in str(e)

    def test_rewind_body_failed_tell(self):
        class BadFileObj:
            def __init__(self, data):
                self.data = data

            def tell(self):
                raise OSError()

            def __iter__(self):
                return

        data = BadFileObj("the data")
        prep = niquests.Request("GET", "http://example.com", data=data).prepare()
        assert prep._body_position is not None

        with pytest.raises(UnrewindableBodyError) as e:
            niquests.utils.rewind_body(prep)

        assert "Unable to rewind request body" in str(e)

    def _patch_adapter_gzipped_redirect(self, session, url):
        adapter = session.get_adapter(url=url)
        org_build_response = adapter.build_response
        self._patched_response = False

        def build_response(*args, **kwargs):
            resp = org_build_response(*args, **kwargs)
            if not self._patched_response:
                resp.raw.headers["content-encoding"] = "gzip"
                self._patched_response = True
            return resp

        adapter.build_response = build_response

    def test_redirect_with_wrong_gzipped_header(self, httpbin):
        s = niquests.Session()
        url = httpbin("redirect/1")
        self._patch_adapter_gzipped_redirect(s, url)
        s.get(url)

    @pytest.mark.parametrize(
        "username, password, auth_str",
        (
            ("test", "test", "Basic dGVzdDp0ZXN0"),
            (
                "имя".encode(),
                "пароль".encode(),
                "Basic 0LjQvNGPOtC/0LDRgNC+0LvRjA==",
            ),
        ),
    )
    def test_basic_auth_str_is_always_native(self, username, password, auth_str):
        s = _basic_auth_str(username, password)
        assert isinstance(s, str)
        assert s == auth_str

    def test_requests_history_is_saved(self, httpbin):
        r = niquests.get(httpbin("redirect/5"))
        total = r.history[-1].history
        i = 0
        for item in r.history:
            assert item.history == total[0:i]
            i += 1

    def test_json_param_post_content_type_works(self, httpbin):
        r = niquests.post(httpbin("post"), json={"life": 42})
        assert r.status_code == 200
        assert "application/json" in r.request.headers["Content-Type"]
        assert {"life": 42} == r.json()["json"]

    def test_post_pre_encoded_json(self, httpbin):
        payload = b'{"life":  42}'
        r = niquests.post(httpbin("post"), json=payload)

        assert r.status_code == 200
        body = r.json()
        assert body["data"] == payload.decode()
        assert body["json"] == {"life": 42}
        assert "application/json" in body["headers"]["Content-Type"]

    def test_json_param_post_should_not_override_data_param(self, httpbin):
        r = niquests.Request(
            method="POST",
            url=httpbin("post"),
            data={"stuff": "elixr"},
            json={"music": "flute"},
        )
        prep = r.prepare()
        assert "stuff=elixr" == prep.body

    def test_response_iter_lines(self, httpbin):
        r = niquests.get(httpbin("stream/4"), stream=True)
        assert r.status_code == 200

        it = r.iter_lines()
        next(it)
        assert len(list(it)) == 3

    def test_response_context_manager(self, httpbin):
        with niquests.get(httpbin("stream/4"), stream=True) as response:
            assert isinstance(response, niquests.Response)

        assert response.raw.closed

    def test_unconsumed_session_response_closes_connection(self, httpbin):
        s = niquests.Session()

        with contextlib.closing(s.get(httpbin("stream/4"), stream=True)) as response:
            pass

        assert response._content_consumed is False
        assert response.raw.closed

    @pytest.mark.xfail
    def test_response_iter_lines_reentrant(self, httpbin):
        """Response.iter_lines() is not reentrant safe"""
        r = niquests.get(httpbin("stream/4"), stream=True)
        assert r.status_code == 200

        next(r.iter_lines())
        assert len(list(r.iter_lines())) == 3

    def test_session_close_proxy_clear(self):
        proxies = {
            "one": mock.Mock(),
            "two": mock.Mock(),
        }
        session = niquests.Session()
        with mock.patch.dict(session.adapters["http://"].proxy_manager, proxies):
            session.close()
            proxies["one"].clear.assert_called_once_with()
            proxies["two"].clear.assert_called_once_with()

    def test_proxy_auth(self):
        adapter = HTTPAdapter()
        headers = adapter.proxy_headers("http://user:pass@httpbingo.org")
        assert headers == {"Proxy-Authorization": "Basic dXNlcjpwYXNz"}

    def test_proxy_auth_empty_pass(self):
        adapter = HTTPAdapter()
        headers = adapter.proxy_headers("http://user:@httpbingo.org")
        assert headers == {"Proxy-Authorization": "Basic dXNlcjo="}

    def test_response_json_when_content_is_None(self, httpbin):
        r = niquests.get(httpbin("/status/204"))
        # Make sure r.content is None
        r.status_code = 0
        r._content = False
        r._content_consumed = False

        assert r.content is None
        with pytest.raises(ValueError):
            r.json()

    def test_response_without_release_conn(self):
        """Test `close` call for non-urllib3-like raw objects.
        Should work when `release_conn` attr doesn't exist on `response.raw`.
        """
        resp = niquests.Response()
        resp.raw = StringIO("test")
        assert not resp.raw.closed
        resp.close()
        assert resp.raw.closed

    def test_empty_stream_with_auth_does_not_set_content_length_header(self, httpbin):
        """Ensure that a byte stream with size 0 will not set both a Content-Length
        and Transfer-Encoding header.
        """
        auth = ("user", "pass")
        url = httpbin("post")
        file_obj = io.BytesIO(b"")
        r = niquests.Request("POST", url, auth=auth, data=file_obj)
        prepared_request = r.prepare()
        assert "Transfer-Encoding" in prepared_request.headers
        assert "Content-Length" not in prepared_request.headers

    def test_stream_with_auth_does_not_set_transfer_encoding_header(self, httpbin):
        """Ensure that a byte stream with size > 0 will not set both a Content-Length
        and Transfer-Encoding header.
        """
        auth = ("user", "pass")
        url = httpbin("post")
        file_obj = io.BytesIO(b"test data")
        r = niquests.Request("POST", url, auth=auth, data=file_obj)
        prepared_request = r.prepare()
        assert "Transfer-Encoding" not in prepared_request.headers
        assert "Content-Length" in prepared_request.headers

    def test_chunked_upload_does_not_set_content_length_header(self, httpbin):
        """Ensure that requests with a generator body stream using
        Transfer-Encoding: chunked, not a Content-Length header.
        """
        data = (i for i in [b"a", b"b", b"c"])
        url = httpbin("post")
        r = niquests.Request("POST", url, data=data)
        prepared_request = r.prepare()
        assert "Transfer-Encoding" in prepared_request.headers
        assert "Content-Length" not in prepared_request.headers

    def test_data_multipart_without_files(self, httpbin):
        payload = {"hello": "world", "Niquests": "Welcome you!"}
        url = httpbin("post")
        r = niquests.post(url, data=payload, headers={"Content-Type": "multipart/form-data"})

        assert r.status_code == 200
        assert b"Content-Disposition: form-data" in r.request.body
        assert r.json()["form"]["hello"] == "world"
        assert r.json()["form"]["Niquests"] == "Welcome you!"

    def test_data_multipart_pre_assigned_boundary_without_files(self, httpbin):
        payload = {"hello": "world", "Niquests": "Welcome you!"}
        url = httpbin("post")
        r = niquests.post(
            url,
            data=payload,
            headers={"Content-Type": "multipart/form-data; boundary=c5c0e7f46481be260be8e9f68fcabf12"},
        )

        assert r.status_code == 200
        assert b"Content-Disposition: form-data" in r.request.body
        assert b"--c5c0e7f46481be260be8e9f68fcabf12"
        assert r.json()["form"]["hello"] == "world"
        assert r.json()["form"]["Niquests"] == "Welcome you!"

    def test_custom_redirect_mixin(self, httpbin):
        """Tests a custom mixin to overwrite ``get_redirect_target``.

        Ensures a subclassed ``niquests.Session`` can handle a certain type of
        malformed redirect responses.

        1. original request receives a proper response: 302 redirect
        2. following the redirect, a malformed response is given:
            status code = HTTP 200
            location = alternate url
        3. the custom session catches the edge case and follows the redirect
        """
        url_final = httpbin("html")
        querystring_malformed = urlencode({"location": url_final})
        url_redirect_malformed = httpbin(f"response-headers?{querystring_malformed}")
        querystring_redirect = urlencode({"url": url_redirect_malformed})
        url_redirect = httpbin(f"redirect-to?{querystring_redirect}")
        urls_test = [
            url_redirect,
            url_redirect_malformed,
            url_final,
        ]

        class CustomRedirectSession(niquests.Session):
            def get_redirect_target(self, resp):
                # default behavior
                if resp.is_redirect:
                    return resp.headers["location"]
                # edge case - check to see if 'location' is in headers anyways
                location = resp.headers.get("location")
                if location and (location != resp.url):
                    return location
                return None

        session = CustomRedirectSession()
        r = session.get(urls_test[0])
        assert len(r.history) == 2
        assert r.status_code == 200
        assert r.history[0].status_code == 302
        assert r.history[0].is_redirect
        assert r.history[1].status_code == 200
        assert not r.history[1].is_redirect
        assert r.url == urls_test[2]


class TestCaseInsensitiveDict:
    @pytest.mark.parametrize(
        "cid",
        (
            CaseInsensitiveDict({"Foo": "foo", "BAr": "bar"}),
            CaseInsensitiveDict([("Foo", "foo"), ("BAr", "bar")]),
            CaseInsensitiveDict(FOO="foo", BAr="bar"),
        ),
    )
    def test_init(self, cid):
        assert len(cid) == 2
        assert "foo" in cid
        assert "bar" in cid

    def test_docstring_example(self):
        cid = CaseInsensitiveDict()
        cid["Accept"] = "application/json"
        assert cid["aCCEPT"] == "application/json"
        assert list(cid) == ["Accept"]

    def test_len(self):
        cid = CaseInsensitiveDict({"a": "a", "b": "b"})
        cid["A"] = "a"
        assert len(cid) == 2

    def test_getitem(self):
        cid = CaseInsensitiveDict({"Spam": "blueval"})
        assert cid["spam"] == "blueval"
        assert cid["SPAM"] == "blueval"

    def test_fixes_649(self):
        """__setitem__ should behave case-insensitively."""
        cid = CaseInsensitiveDict()
        cid["spam"] = "oneval"
        cid["Spam"] = "twoval"
        cid["sPAM"] = "redval"
        cid["SPAM"] = "blueval"
        assert cid["spam"] == "blueval"
        assert cid["SPAM"] == "blueval"
        assert list(cid.keys()) == ["SPAM"]

    def test_delitem(self):
        cid = CaseInsensitiveDict()
        cid["Spam"] = "someval"
        del cid["sPam"]
        assert "spam" not in cid
        assert len(cid) == 0

    def test_contains(self):
        cid = CaseInsensitiveDict()
        cid["Spam"] = "someval"
        assert "Spam" in cid
        assert "spam" in cid
        assert "SPAM" in cid
        assert "sPam" in cid
        assert "notspam" not in cid

    def test_get(self):
        cid = CaseInsensitiveDict()
        cid["spam"] = "oneval"
        cid["SPAM"] = "blueval"
        assert cid.get("spam") == "blueval"
        assert cid.get("SPAM") == "blueval"
        assert cid.get("sPam") == "blueval"
        assert cid.get("notspam", "default") == "default"

    def test_update(self):
        cid = CaseInsensitiveDict()
        cid["spam"] = "blueval"
        cid.update({"sPam": "notblueval"})
        assert cid["spam"] == "notblueval"
        cid = CaseInsensitiveDict({"Foo": "foo", "BAr": "bar"})
        cid.update({"fOO": "anotherfoo", "bAR": "anotherbar"})
        assert len(cid) == 2
        assert cid["foo"] == "anotherfoo"
        assert cid["bar"] == "anotherbar"

    def test_update_retains_unchanged(self):
        cid = CaseInsensitiveDict({"foo": "foo", "bar": "bar"})
        cid.update({"foo": "newfoo"})
        assert cid["bar"] == "bar"

    def test_iter(self):
        cid = CaseInsensitiveDict({"Spam": "spam", "Eggs": "eggs"})
        keys = frozenset(["Spam", "Eggs"])
        assert frozenset(iter(cid)) == keys

    def test_equality(self):
        cid = CaseInsensitiveDict({"SPAM": "blueval", "Eggs": "redval"})
        othercid = CaseInsensitiveDict({"spam": "blueval", "eggs": "redval"})
        assert cid == othercid
        del othercid["spam"]
        assert cid != othercid
        assert cid == {"spam": "blueval", "eggs": "redval"}
        assert cid != object()

    def test_setdefault(self):
        cid = CaseInsensitiveDict({"Spam": "blueval"})
        assert cid.setdefault("spam", "notblueval") == "blueval"
        assert cid.setdefault("notspam", "notblueval") == "notblueval"

    def test_lower_items(self):
        cid = CaseInsensitiveDict(
            {
                "Accept": "application/json",
                "user-Agent": "requests",
            }
        )
        keyset = frozenset(lowerkey for lowerkey, v in cid.lower_items())
        lowerkeyset = frozenset(["accept", "user-agent"])
        assert keyset == lowerkeyset

    def test_preserve_key_case(self):
        cid = CaseInsensitiveDict(
            {
                "Accept": "application/json",
                "user-Agent": "requests",
            }
        )
        keyset = frozenset(["Accept", "user-Agent"])
        assert frozenset(i[0] for i in cid.items()) == keyset
        assert frozenset(cid.keys()) == keyset
        assert frozenset(cid) == keyset

    def test_preserve_last_key_case(self):
        cid = CaseInsensitiveDict(
            {
                "Accept": "application/json",
                "user-Agent": "requests",
            }
        )
        cid.update({"ACCEPT": "application/json"})
        cid["USER-AGENT"] = "requests"
        keyset = frozenset(["ACCEPT", "USER-AGENT"])
        assert frozenset(i[0] for i in cid.items()) == keyset
        assert frozenset(cid.keys()) == keyset
        assert frozenset(cid) == keyset

    def test_copy(self):
        cid = CaseInsensitiveDict(
            {
                "Accept": "application/json",
                "user-Agent": "requests",
            }
        )
        cid_copy = cid.copy()
        assert cid == cid_copy
        cid["changed"] = "blabla"
        assert cid != cid_copy


class TestMorselToCookieExpires:
    """Tests for morsel_to_cookie when morsel contains expires."""

    def test_expires_valid_str(self):
        """Test case where we convert expires from string time."""

        morsel = Morsel()
        morsel["expires"] = "Thu, 01-Jan-1970 00:00:01 GMT"
        cookie = morsel_to_cookie(morsel)
        assert cookie.expires == 1

    @pytest.mark.parametrize(
        "value, exception",
        (
            (100, TypeError),
            ("woops", ValueError),
        ),
    )
    def test_expires_invalid_int(self, value, exception):
        """Test case where an invalid type is passed for expires."""
        morsel = Morsel()
        morsel["expires"] = value
        with pytest.raises(exception):
            morsel_to_cookie(morsel)

    def test_expires_none(self):
        """Test case where expires is None."""

        morsel = Morsel()
        morsel["expires"] = None
        cookie = morsel_to_cookie(morsel)
        assert cookie.expires is None


class TestMorselToCookieMaxAge:
    """Tests for morsel_to_cookie when morsel contains max-age."""

    def test_max_age_valid_int(self):
        """Test case where a valid max age in seconds is passed."""

        morsel = Morsel()
        morsel["max-age"] = 60
        cookie = morsel_to_cookie(morsel)
        assert isinstance(cookie.expires, int)

    def test_max_age_invalid_str(self):
        """Test case where a invalid max age is passed."""

        morsel = Morsel()
        morsel["max-age"] = "woops"
        with pytest.raises(TypeError):
            morsel_to_cookie(morsel)


class TestTimeout:
    def test_stream_timeout(self, httpbin):
        try:
            niquests.get(httpbin("delay/10"), timeout=2.0)
        except niquests.exceptions.Timeout as e:
            assert "Read timed out" in e.args[0].args[0]

    @pytest.mark.parametrize(
        "timeout, error_text",
        (
            ((3, 4, 5, 5), "(connect, read, total)"),
            ("foo", "must be an int, float or None"),
        ),
    )
    def test_invalid_timeout(self, httpbin, timeout, error_text):
        with pytest.raises(ValueError) as e:
            niquests.get(httpbin("get"), timeout=timeout)
        assert error_text in str(e)

    @pytest.mark.parametrize("timeout", (None, Urllib3Timeout(connect=None, read=None)))
    def test_none_timeout(self, httpbin, timeout):
        """Check that you can set None as a valid timeout value.

        To actually test this behavior, we'd want to check that setting the
        timeout to None actually lets the request block past the system default
        timeout. However, this would make the test suite unbearably slow.
        Instead we verify that setting the timeout to None does not prevent the
        request from succeeding.
        """
        r = niquests.get(httpbin("get"), timeout=timeout)
        assert r.status_code == 200

    @pytest.mark.parametrize("timeout", ((None, 0.1), Urllib3Timeout(connect=None, read=0.1)))
    def test_read_timeout(self, httpbin, timeout):
        try:
            niquests.get(httpbin("delay/10"), timeout=timeout)
            pytest.fail("The recv() request should time out.")
        except ReadTimeout:
            pass

    @pytest.mark.parametrize("timeout", ((0.1, None), Urllib3Timeout(connect=0.1, read=None)))
    def test_connect_timeout(self, timeout):
        try:
            niquests.get(TARPIT, timeout=timeout)
            pytest.fail("The connect() request should time out.")
        except ConnectTimeout as e:
            assert isinstance(e, ConnectionError)
            assert isinstance(e, Timeout)

    @pytest.mark.parametrize("timeout", ((0.1, 0.1), Urllib3Timeout(connect=0.1, read=0.1)))
    def test_total_timeout_connect(self, timeout):
        try:
            niquests.get(TARPIT, timeout=timeout)
            pytest.fail("The connect() request should time out.")
        except ConnectTimeout:
            pass


SendCall = collections.namedtuple("SendCall", ("args", "kwargs"))


class RedirectSession(Session):
    def __init__(self, order_of_redirects):
        self.redirects = order_of_redirects
        self.calls = []
        self.max_redirects = 30
        self.cookies = {}
        self.trust_env = False
        self.allow_incoming_cookies = True

    def send(self, *args, **kwargs):
        self.calls.append(SendCall(args, kwargs))
        return self.build_response()

    def build_response(self):
        request = self.calls[-1].args[0]
        r = niquests.Response()

        r.url = request.url

        try:
            r.status_code = int(self.redirects.pop(0))
        except IndexError:
            r.status_code = 200

        r.headers = CaseInsensitiveDict({"Location": "/"})
        r.raw = self._build_raw()
        r.request = request
        return r

    def _build_raw(self):
        string = StringIO("")
        setattr(string, "release_conn", lambda *args: args)
        return string


def test_json_encodes_as_bytes():
    # urllib3 expects bodies as bytes-like objects
    body = {"key": "value"}
    p = PreparedRequest()
    p.prepare(method="GET", url="https://www.example.com/", json=body)
    assert isinstance(p.body, bytes)


def test_data_encodes_noniterables(httpbin):
    class Class:
        pass

    class ClassStringable:
        def __str__(self):
            return "🔥arbClassStringable🔥"

    ClassObj = Class()

    body = {
        "string": "string",
        "bytes": b"string",
        "float": 0.01,
        "int": 100,
        "bool": True,
        "None": None,
        "plain_class": ClassObj,
        "stringable_class": ClassStringable(),
    }

    expected_response = {
        "bool": "True",
        "float": "0.01",
        "int": "100",
        "plain_class": str(ClassObj),
        "string": "string",
        "bytes": "string",
        "stringable_class": "🔥arbClassStringable🔥",
    }
    resp = niquests.post(httpbin("post"), data=body)
    assert resp.json()["form"] == expected_response


def test_requests_are_updated_each_time(httpbin):
    session = RedirectSession([303, 307])
    prep = niquests.Request("POST", httpbin("post")).prepare()
    r0 = session.send(prep)
    assert r0.request.method == "POST"
    assert session.calls[-1] == SendCall((r0.request,), {})
    redirect_generator = session.resolve_redirects(r0, prep)
    default_keyword_args = {
        "stream": False,
        "verify": True,
        "cert": None,
        "timeout": None,
        "allow_redirects": False,
        "proxies": {},
    }
    for response in redirect_generator:
        assert response.request.method == "GET"
        send_call = SendCall((response.request,), default_keyword_args)
        assert session.calls[-1] == send_call


@pytest.mark.parametrize(
    "var,url,proxy",
    [
        ("http_proxy", "http://example.com", "socks5://proxy.com:9876"),
        ("https_proxy", "https://example.com", "socks5://proxy.com:9876"),
        ("all_proxy", "http://example.com", "socks5://proxy.com:9876"),
        ("all_proxy", "https://example.com", "socks5://proxy.com:9876"),
    ],
)
def test_proxy_env_vars_override_default(var, url, proxy):
    session = niquests.Session()
    prep = PreparedRequest()
    prep.prepare(method="GET", url=url)

    kwargs = {var: proxy}
    scheme = urlparse(url).scheme
    with override_environ(**kwargs):
        proxies = session.rebuild_proxies(prep, {})
        assert scheme in proxies
        assert proxies[scheme] == proxy


@pytest.mark.parametrize(
    "data",
    (
        (("a", "b"), ("c", "d")),
        (("c", "d"), ("a", "b")),
        (("a", "b"), ("c", "d"), ("e", "f")),
    ),
)
def test_data_argument_accepts_tuples(data):
    """Ensure that the data argument will accept tuples of strings
    and properly encode them.
    """
    p = PreparedRequest()
    p.prepare(method="GET", url="http://www.example.com", data=data, hooks=default_hooks())
    assert p.body == urlencode(data)


@pytest.mark.parametrize(
    "kwargs",
    (
        None,
        {
            "method": "GET",
            "url": "http://www.example.com",
            "data": "foo=bar",
            "hooks": default_hooks(),
        },
        {
            "method": "GET",
            "url": "http://www.example.com",
            "data": "foo=bar",
            "hooks": default_hooks(),
            "cookies": {"foo": "bar"},
        },
        {"method": "GET", "url": "http://www.example.com/üniçø∂é"},
    ),
)
def test_prepared_copy(kwargs):
    p = PreparedRequest()
    if kwargs:
        p.prepare(**kwargs)
    copy = p.copy()
    for attr in ("method", "url", "headers", "_cookies", "body", "hooks"):
        assert getattr(p, attr) == getattr(copy, attr)


def test_urllib3_retries(httpbin):
    from niquests._compat import HAS_LEGACY_URLLIB3

    if not HAS_LEGACY_URLLIB3:
        from urllib3.util import Retry
    else:
        from urllib3_future.util import Retry

    s = niquests.Session()
    s.mount("http://", HTTPAdapter(max_retries=Retry(total=2, status_forcelist=[500])))

    with pytest.raises(RetryError):
        s.get(httpbin("status/500"))


def test_urllib3_retries_shortcut(httpbin):
    from niquests._compat import HAS_LEGACY_URLLIB3

    if not HAS_LEGACY_URLLIB3:
        from urllib3.util import Retry
    else:
        from urllib3_future.util import Retry

    s = niquests.Session(retries=Retry(total=2, status_forcelist=[500]))

    with pytest.raises(RetryError):
        s.get(httpbin("status/500"))


def test_urllib3_pool_connection_closed(httpbin):
    s = niquests.Session()
    s.mount("http://", HTTPAdapter(pool_connections=0, pool_maxsize=0))

    try:
        s.get(httpbin("status/200"))
    except ConnectionError as e:
        assert "Pool is closed." in str(e)


class TestPreparingURLs:
    @pytest.mark.parametrize(
        "url,expected",
        (
            ("http://google.com/", "http://google.com/"),
            ("http://ジェーピーニック.jp", "http://xn--hckqz9bzb1cyrb.jp/"),
            ("http://xn--n3h.net/", "http://xn--n3h.net/"),
            ("http://ジェーピーニック.jp".encode(), "http://xn--hckqz9bzb1cyrb.jp/"),
            ("http://straße.de/straße", "http://xn--strae-oqa.de/stra%C3%9Fe"),
            (
                "http://straße.de/straße".encode(),
                "http://xn--strae-oqa.de/stra%C3%9Fe",
            ),
            (
                "http://Königsgäßchen.de/straße",
                "http://xn--knigsgchen-b4a3dun.de/stra%C3%9Fe",
            ),
            (
                "http://Königsgäßchen.de/straße".encode(),
                "http://xn--knigsgchen-b4a3dun.de/stra%C3%9Fe",
            ),
            (b"http://xn--n3h.net/", "http://xn--n3h.net/"),
            (
                b"http://[1200:0000:ab00:1234:0000:2552:7777:1313]:12345/",
                "http://[1200:0000:ab00:1234:0000:2552:7777:1313]:12345/",
            ),
            (
                "http://[1200:0000:ab00:1234:0000:2552:7777:1313]:12345/",
                "http://[1200:0000:ab00:1234:0000:2552:7777:1313]:12345/",
            ),
        ),
    )
    def test_preparing_url(self, url, expected):
        def normalize_percent_encode(x):
            # Helper function that normalizes equivalent
            # percent-encoded bytes before comparisons
            for c in re.findall(r"%[a-fA-F0-9]{2}", x):
                x = x.replace(c, c.upper())
            return x

        r = niquests.Request("GET", url=url)
        p = r.prepare()
        assert normalize_percent_encode(p.url) == expected

    @pytest.mark.parametrize(
        "url",
        (
            b"http://*.google.com",
            b"http://*",
            "http://*.google.com",
            "http://*",
            # "http://☃.net/",
        ),
    )
    def test_preparing_bad_url(self, url):
        r = niquests.Request("GET", url=url)
        with pytest.raises(niquests.exceptions.InvalidURL):
            r.prepare()

    @pytest.mark.parametrize(
        "base_url, url, join_expected",
        [
            ("http://example.com/api/v1", "/token", "http://example.com/api/v1/token"),
            ("http://localhost/", "/hello", "http://localhost/hello"),
            ("http://httpbingo.org", "get", "http://httpbingo.org/get"),
            ("http://api.example.com", "/v1/users", "http://api.example.com/v1/users"),
            ("http://api.example.com", "v1/users", "http://api.example.com/v1/users"),
            ("https://example.com", "123456789/k:v", "https://example.com/123456789/k:v"),
            (
                "https://example.com",
                "sse+native://example.com/events",
                "sse+native://example.com/events",
            ),
            (
                "https://example.com",
                "psse+native://origin.test/events",
                "psse+native://origin.test/events",
            ),
        ],
    )
    def test_base_url_prepare(self, base_url, url, join_expected):
        r = niquests.Request("GET", url=url, base_url=base_url)

        prepared = r.prepare()

        assert prepared.url == join_expected

    def test_base_url_skip(self):
        r = niquests.Request("GET", url="https://google.com", base_url="http://example.com/api/v1")

        prepared = r.prepare()

        assert prepared.url == "https://google.com"

    @pytest.mark.parametrize(
        "url, expected",
        [
            ("sse://example.com/events", "sse://example.com/events?alt=sse"),
            ("sse+native://example.com/events", "sse+native://example.com/events?alt=sse"),
            ("wss+fast://example.com/sock", "wss+fast://example.com/sock?alt=sse"),
        ],
    )
    def test_extension_scheme_keeps_query_params(self, url, expected):
        prepared = niquests.Request("GET", url, params={"alt": "sse"}).prepare()

        assert prepared.url == expected

    @pytest.mark.parametrize(
        "base_url, url, override_scheme, expected",
        [
            ("http://localhost:8080", "/events", "sse", "sse://localhost:8080/events"),
            ("https://example.com", "/ws", "wss", "wss://example.com/ws"),
            (
                "http+unix://%2Ftmp%2Fx.sock",
                "/events",
                "sse+unix",
                "sse+unix://%2Ftmp%2Fx.sock/events",
            ),
        ],
    )
    def test_override_scheme_with_base_url(self, base_url, url, override_scheme, expected):
        s = niquests.Session(base_url=base_url)
        captured = {}

        def fake_send(prep, **kwargs):
            captured["url"] = prep.url
            raise _StopSend

        s.send = fake_send
        with pytest.raises(_StopSend):
            s.get(url, override_scheme=override_scheme)

        assert captured["url"] == expected

    def test_override_scheme_ignored_without_base_url(self):
        s = niquests.Session()
        captured = {}

        def fake_send(prep, **kwargs):
            captured["url"] = prep.url
            raise _StopSend

        s.send = fake_send
        with pytest.raises(_StopSend):
            s.get("http://localhost:8080/events", override_scheme="sse")

        assert captured["url"] == "http://localhost:8080/events"

    @pytest.mark.parametrize("url, exception", (("http://localhost:-1", InvalidURL),))
    def test_redirecting_to_bad_url(self, httpbin, url, exception):
        with pytest.raises(exception):
            niquests.get(httpbin("redirect-to"), params={"url": url})

    @pytest.mark.parametrize(
        "input, expected",
        (
            (
                b"http+unix://%2Fvar%2Frun%2Fsocket/path%7E",
                "http+unix://%2Fvar%2Frun%2Fsocket/path~",
            ),
            (
                "http+unix://%2Fvar%2Frun%2Fsocket/path%7E",
                "http+unix://%2Fvar%2Frun%2Fsocket/path~",
            ),
            (
                b"mailto:user@example.org",
                "mailto:user@example.org",
            ),
            (
                "mailto:user@example.org",
                "mailto:user@example.org",
            ),
            (
                b"data:SSDimaUgUHl0aG9uIQ==",
                "data:SSDimaUgUHl0aG9uIQ==",
            ),
        ),
    )
    def test_url_mutation(self, input, expected):
        """
        This test validates that we correctly exclude some URLs from
        preparation, and that we handle others. Specifically, it tests that
        any URL whose scheme doesn't begin with "http" is left alone, and
        those whose scheme *does* begin with "http" are mutated.
        """
        r = niquests.Request("GET", url=input)
        p = r.prepare()
        assert p.url == expected

    @pytest.mark.parametrize(
        "input, params, expected",
        (
            (
                b"http+unix://%2Fvar%2Frun%2Fsocket/path",
                {"key": "value"},
                "http+unix://%2Fvar%2Frun%2Fsocket/path?key=value",
            ),
            (
                "http+unix://%2Fvar%2Frun%2Fsocket/path",
                {"key": "value"},
                "http+unix://%2Fvar%2Frun%2Fsocket/path?key=value",
            ),
            (
                b"mailto:user@example.org",
                {"key": "value"},
                "mailto:user@example.org",
            ),
            (
                "mailto:user@example.org",
                {"key": "value"},
                "mailto:user@example.org",
            ),
        ),
    )
    def test_parameters_for_nonstandard_schemes(self, input, params, expected):
        """
        Setting parameters for nonstandard schemes is allowed if those schemes
        begin with "http", and is forbidden otherwise.
        """
        r = niquests.Request("GET", url=input, params=params)
        p = r.prepare()
        assert p.url == expected

    @pytest.mark.parametrize("data", ({"foo": float("nan")}, float("inf"), {"items": [None, (1, float("-inf"))]}))
    def test_post_json_nan(self, httpbin, data):
        with pytest.raises(niquests.exceptions.InvalidJSONError) as exc:
            niquests.post(httpbin("post"), json=data)
        assert exc.value.request.url == httpbin("post")

    def test_post_json_null(self, httpbin):
        data = {"items": [None, "null", "NaN", 1.5]}
        r = niquests.post(httpbin("post"), json=data)
        assert r.json()["json"] == data

    def test_post_meteorjson_dataclass(self, httpbin):
        pytest.importorskip("meteorjson")
        from dataclasses import dataclass
        from enum import Enum

        class Reading(Enum):
            MISSING = None
            INVALID = float("nan")

        @dataclass
        class Sample:
            reading: Reading

        r = niquests.post(httpbin("post"), json=Sample(Reading.MISSING))
        assert r.json()["json"] == {"reading": None}
        with pytest.raises(niquests.exceptions.InvalidJSONError):
            niquests.post(httpbin("post"), json=Sample(Reading.INVALID))

    @pytest.mark.parametrize("encoded", [b'{"id":2}', '{"id":2}'])
    def test_session_json_encoder(self, encoded):
        value = object()
        encoded_values = []

        def encoder(obj):
            encoded_values.append(obj)
            return encoded

        with niquests.Session(json_encoder=encoder) as session:
            request = session.prepare_request(niquests.Request("POST", "https://example.test", json=value))

        assert encoded_values == [value]
        assert request.body == b'{"id":2}'
        assert request.headers["Content-Type"] == "application/json;charset=utf-8"
        assert request.headers["Content-Length"] == "8"

    def test_session_json_encoder_requires_string_or_bytes(self):
        with niquests.Session(json_encoder=lambda obj: object()) as session:
            with pytest.raises(TypeError, match="must return str or bytes"):
                session.prepare_request(niquests.Request("POST", "https://example.test", json=object()))

    def test_top_level_json_encoder_and_tls_configuration(self):
        encoder = mock.Mock()
        tls_configuration = niquests.TLSConfiguration()

        with mock.patch("niquests.api.sessions.Session") as session_cls:
            session_cls.return_value.__enter__.return_value.request.return_value = object()
            niquests.post(
                "https://example.test",
                json=object(),
                json_encoder=encoder,
                tls_configuration=tls_configuration,
            )

        assert session_cls.call_args[1]["json_encoder"] is encoder
        assert session_cls.call_args[1]["tls_configuration"] is tls_configuration

    def test_http_version_forwarded(self, httpbin):
        r = niquests.get(httpbin("get"))
        assert r.http_version is not None
        assert r.http_version == 11
