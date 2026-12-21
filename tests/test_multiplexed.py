from __future__ import annotations

import pickle

import pytest

from niquests import RetryConfiguration, Session
from niquests.exceptions import MultiplexingError, ReadTimeout, RetryError, TooManyRedirects


@pytest.mark.usefixtures("requires_traefik_tls")
class TestMultiplexed:
    @pytest.fixture(autouse=True)
    def configure_local_stack(self, local_httpbin, traefik_resolver, traefik_ca_bundle):
        self.httpbin = local_httpbin
        self.session_kwargs = {"resolver": traefik_resolver, "verify": traefik_ca_bundle}

    def test_concurrent_request_in_sync(self):
        responses = []

        with Session(multiplexed=True, **self.session_kwargs) as s:
            responses.append(s.get(f"{self.httpbin.https_url}/delay/3"))
            responses.append(s.get(f"{self.httpbin.https_url}/delay/1"))
            responses.append(s.get(f"{self.httpbin.https_url}/delay/1"))
            responses.append(s.get(f"{self.httpbin.https_url}/delay/3"))

            assert all(r.lazy for r in responses)

            s.gather()

        assert all(r.lazy is False for r in responses)
        assert all(r.status_code == 200 for r in responses)

    def test_redirect_with_multiplexed(self):
        with Session(multiplexed=True, **self.session_kwargs) as s:
            resp = s.get(f"{self.httpbin.https_url}/redirect/3")
            assert resp.lazy
            s.gather()

            assert resp.status_code == 200
            assert resp.url == f"{self.httpbin.https_url}/get"
            assert len(resp.history) == 3

    def test_redirect_with_multiplexed_direct_access(self):
        with Session(multiplexed=True, **self.session_kwargs) as s:
            resp = s.get(f"{self.httpbin.https_url}/redirect/3")
            assert resp.lazy

            assert resp.status_code == 200
            assert resp.url == f"{self.httpbin.https_url}/get"
            assert len(resp.history) == 3
            assert resp.json()

    def test_lazy_access_sync_mode(self):
        with Session(multiplexed=True, **self.session_kwargs) as s:
            resp = s.get(f"{self.httpbin.https_url}/headers")
            assert repr(resp).startswith("<ResponsePromise HTTP/")
            assert resp.lazy

            assert resp.status_code == 200
            assert resp

    def test_gather_selected_responses(self):
        with Session(multiplexed=True, **self.session_kwargs) as s:
            first = s.get(f"{self.httpbin.https_url}/status/201")
            second = s.get(f"{self.httpbin.https_url}/status/202")
            third = s.get(f"{self.httpbin.https_url}/status/204")

            s.gather(second, first, max_fetch=1)
            assert first.lazy and third.lazy
            assert not second.lazy
            assert second.status_code == 202

            s.gather(second, first)
            assert not first.lazy
            assert first.status_code == 201
            assert third.lazy

            s.gather(max_fetch=1)
            assert not third.lazy
            assert third.status_code == 204

    def test_gather_another_sessions_response(self):
        kwargs = dict(multiplexed=True, **self.session_kwargs)
        with Session(**kwargs) as s, Session(**kwargs) as other:
            first = s.get(f"{self.httpbin.https_url}/status/201")
            second = other.get(f"{self.httpbin.https_url}/status/202")

            with pytest.raises(MultiplexingError):
                s.gather(second)
            assert first.lazy and second.lazy

            s.gather(first)
            other.gather(second)
            assert first.status_code == 201
            assert second.status_code == 202

    @pytest.mark.parametrize("targeted, total", [(True, 1), (False, 0)])
    def test_gather_status_retry_exhausted(self, targeted, total):
        retries = RetryConfiguration(total=total, status_forcelist=[503])
        with Session(multiplexed=True, retries=retries, **self.session_kwargs) as s:
            resp = s.get(f"{self.httpbin.https_url}/status/503")
            assert resp.lazy
            with pytest.raises(RetryError, match="503"):
                if targeted:
                    s.gather(resp)
                else:
                    s.gather()

    def test_gather_read_timeout(self):
        with Session(multiplexed=True, retries=False, **self.session_kwargs) as s:
            resp = s.get(f"{self.httpbin.https_url}/delay/2", timeout=(5, 0.25))
            assert resp.lazy
            with pytest.raises(ReadTimeout):
                s.gather(resp)

    @pytest.mark.parametrize("targeted", (True, False))
    def test_gather_limited_redirect(self, targeted):
        seen = []

        def record(response, **kwargs):
            seen.append(response)

        with Session(multiplexed=True, **self.session_kwargs) as s:
            resp = s.get(f"{self.httpbin.https_url}/redirect/2", hooks={"response": [record]})
            if targeted:
                other = s.get(f"{self.httpbin.https_url}/status/204")
                s.gather(resp, other, max_fetch=1)
            else:
                s.gather(max_fetch=1)

            assert not resp.lazy
            assert resp.status_code == 200
            assert [r.status_code for r in seen] == [302, 302, 200]
            assert seen == [*resp.history, resp]
            assert resp.json()["url"].endswith("/get")
            if targeted:
                assert other.lazy
                s.gather(other)
                assert other.status_code == 204

    def test_multiplexed_redirect_hooks(self):
        seen = []

        def record(response, **kwargs):
            seen.append((response.status_code, response.url))

        with Session(multiplexed=True, **self.session_kwargs) as s:
            resp = s.get(f"{self.httpbin.https_url}/redirect/1", stream=True, hooks={"response": [record]})
            s.gather()
            assert seen == [(302, f"{self.httpbin.https_url}/redirect/1"), (200, f"{self.httpbin.https_url}/get")]
            assert not resp._content_consumed
            assert resp.json()

    def test_redirect_hook_can_stop_redirect(self):
        def stop_redirect(response, **kwargs):
            response.headers.pop("location")

        with Session(multiplexed=True, **self.session_kwargs) as s:
            resp = s.get(f"{self.httpbin.https_url}/redirect/1", hooks={"response": [stop_redirect]})
            s.gather()
            assert resp.status_code == 302
            assert not resp.is_redirect
            assert not resp.history

    def test_multiplexed_hook_redirect_cookies(self):
        with Session(**self.session_kwargs) as other:

            def follow_redirect(response, **kwargs):
                return other.get(response.headers["location"])

            with Session(multiplexed=True, **self.session_kwargs) as s:
                resp = s.get(
                    f"{self.httpbin.https_url}/redirect-to",
                    params={"url": f"{self.httpbin.https_url}/cookies/set?hello=world"},
                    hooks={"response": [follow_redirect]},
                )
                s.gather(resp)
                assert resp.status_code == 200
                assert len(resp.history) == 1
                assert s.cookies["hello"] == "world"
                assert resp.json()["cookies"]["hello"] == "world"

    def test_gather_redirect_disabled(self):
        with Session(multiplexed=True, **self.session_kwargs) as s:
            resp = s.get(f"{self.httpbin.https_url}/redirect/1", allow_redirects=False)
            s.gather(resp)
            assert resp.status_code == 302
            assert not resp.history
            assert resp.next.url == f"{self.httpbin.https_url}/get"

    def test_gather_redirect_limit(self):
        with Session(multiplexed=True, **self.session_kwargs) as s:
            s.max_redirects = 1
            resp = s.get(f"{self.httpbin.https_url}/redirect/3")
            assert resp.lazy
            with pytest.raises(TooManyRedirects):
                s.gather()

    def test_redirect_from_http1_to_http2(self):
        with Session(multiplexed=True, disable_http3=True, **self.session_kwargs) as s:
            target = f"{self.httpbin.https_url}/get"
            resp = s.get(f"{self.httpbin.http_url}/redirect-to", params={"url": target})
            assert not resp.lazy
            assert resp.status_code == 200
            assert resp.url == target
            assert resp.history[0].http_version == 11
            assert resp.http_version == 20

    def test_gather_redirect_to_http1(self):
        with Session(multiplexed=True, **self.session_kwargs) as s:
            resp = s.get(f"{self.httpbin.https_url}/redirect-to", params={"url": f"{self.httpbin.http_url}/get"})
            with pytest.raises(MultiplexingError, match="non-multiplexed"):
                s.gather(resp)

    def test_lazy_response_pickling(self):
        with Session(multiplexed=True, **self.session_kwargs) as s:
            resp = s.get(f"{self.httpbin.https_url}/get")
            assert resp.lazy
            restored = pickle.loads(pickle.dumps(resp))
            assert not resp.lazy
            assert restored.status_code == 200
            assert restored.json() == resp.json()

    def test_post_data_with_multiplexed(self):
        responses = []

        with Session(multiplexed=True, **self.session_kwargs) as s:
            for i in range(5):
                responses.append(
                    s.post(
                        f"{self.httpbin.https_url}/post",
                        data=b"foo" * 128,
                    )
                )

            s.gather()

        assert all(r.lazy is False for r in responses)
        assert all(r.status_code == 200 for r in responses)
        assert all(r.json()["data"] != "" for r in responses)

    def test_get_stream_with_multiplexed(self):
        with Session(multiplexed=True, **self.session_kwargs) as s:
            resp = s.get(f"{self.httpbin.https_url}/headers", stream=True)
            assert resp.lazy

            assert resp.status_code == 200
            assert resp._content_consumed is False

            payload = b""

            for chunk in resp.iter_content(32):
                payload += chunk

            assert resp._content_consumed is True

            import json

            assert isinstance(json.loads(payload), dict)

    def test_one_at_a_time(self):
        responses = []

        with Session(multiplexed=True, **self.session_kwargs) as s:
            for _ in [3, 1, 3, 5]:
                responses.append(s.get(f"{self.httpbin.https_url}/delay/{_}"))

            assert all(r.lazy for r in responses)
            promise_count = len(responses)

            while any(r.lazy for r in responses):
                s.gather(max_fetch=1)
                promise_count -= 1

                assert len(list(filter(lambda r: r.lazy, responses))) == promise_count

            assert len(list(filter(lambda r: r.lazy, responses))) == 0

    def test_early_close_no_error(self):
        responses = []

        with Session(multiplexed=True, **self.session_kwargs) as s:
            for _ in [2, 1, 1]:
                responses.append(s.get(f"{self.httpbin.https_url}/delay/{_}"))

            assert all(r.lazy for r in responses)

        # since urllib3.future 2.5, the scheduler ensure we kept track of ongoing request even if pool is
        # shutdown.
        assert all([r.json() for r in responses])


@pytest.mark.usefixtures("requires_wan")
def test_multiplexed_early_response() -> None:
    received_early_response: bool = False

    def callback_on_early(early_resp) -> None:
        nonlocal received_early_response
        if early_resp.status_code == 103:
            received_early_response = True

    with Session(multiplexed=True) as s:
        resp = s.get(
            "https://early-hints.fastlylabs.com/",
            hooks={"early_response": [callback_on_early]},
        )

        assert received_early_response is False

        assert resp.status_code == 200
        assert received_early_response is True
