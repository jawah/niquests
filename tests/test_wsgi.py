from __future__ import annotations

import json

import pytest
from flask import Flask, jsonify, request
from flask import Response as FlaskResponse
from niquests.packages.urllib3.contrib.webextensions.sse import ServerSentEvent
from niquests.packages.urllib3.exceptions import MaxRetryError

from niquests import RetryConfiguration, Session, TimeoutConfiguration

app = Flask(__name__)


@app.route("/hello")
def hello():
    return jsonify(
        {
            "method": request.method,
            "path": request.path,
            "query": request.query_string.decode("utf-8"),
            "message": "hello from wsgi",
        }
    )


@app.route("/retries")
def retries():
    # Use a simple counter stored in app config
    if not hasattr(app, "_retry_count"):
        app._retry_count = 0

    app._retry_count += 1

    if app._retry_count == 1:
        return jsonify({"error": "temporary failure"}), 503

    # Reset for next test
    count = app._retry_count
    app._retry_count = 0
    return jsonify({"message": "success", "attempts": count}), 200


@app.route("/sse-events")
def sse_events():
    def generate():
        for i in range(3):
            yield f"event: message\ndata: event {i}\nid: {i}\n\n"
        yield ": heartbeat\r\n\r\n"
        yield "retry: 1500\r\ndata: first\r\nda"
        yield "ta:\r\ndata:  last\r\n\r\n"
        yield "event: done\nid: bad\x00id\nretry: invalid\nunknown: ignored\ndata: finished\n\n"
        yield b"data: caf\xc3"
        yield b""
        yield b"\xa9\r\n\r\nid:\ndata: reset\n\ndata: last\r\r"

    return FlaskResponse(generate(), mimetype="text/event-stream")


@app.route("/echo", methods=["GET", "POST", "PUT", "DELETE"])
def echo():
    return jsonify(
        {
            "method": request.method,
            "path": request.path,
            "query": request.query_string.decode("utf-8"),
            "body": request.get_data(as_text=True),
            "headers": dict(request.headers),
        }
    )


@app.route("/cookies", methods=["GET", "POST"])
def cookies():
    if request.method == "GET":
        return jsonify(dict(request.cookies))
    resp = FlaskResponse(status=302, headers={"Location": "/cookies"})
    resp.set_cookie("flavor", "lime")
    resp.set_cookie("color", "green")
    return resp


@app.route("/redirect-me")
def redirect_me():
    return FlaskResponse(status=302, headers={"Location": "/path/to/home"})


@app.route("/path/to/home")
def home():
    return jsonify({"message": "home"})


@pytest.mark.parametrize("timeout", ((1, 2), (1, 2, 3), TimeoutConfiguration(total=3)))
def test_wsgi_basic(timeout):
    with Session(app=app) as s:
        assert "WSGIAdapter" in repr(s)
        resp = s.get("/hello?foo=bar", timeout=timeout)
        assert resp.status_code == 200
        assert resp.json()["path"] == "/hello"


@pytest.mark.parametrize("allow_incoming_cookies", (True, False))
def test_wsgi_cookies(allow_incoming_cookies):
    cookies = {"flavor": "lime", "color": "green"}
    expected = cookies if allow_incoming_cookies else {}
    with Session(app=app, allow_incoming_cookies=allow_incoming_cookies) as s:
        resp = s.post("/cookies")
        assert resp.history[0].cookies.get_dict() == cookies
        assert resp.json() == expected
        assert s.cookies.get_dict() == expected
        assert s.get("/cookies").json() == expected


def test_wsgi_retries():
    with Session(app=app, retries=RetryConfiguration(total=1, status_forcelist=(503,))) as s:
        resp = s.get("/retries")
        assert resp.status_code == 200

        resp = s.get("/retries")
        assert resp.status_code == 200

    with Session(app=app) as s:
        resp = s.get("/retries")
        assert resp.status_code == 503


@pytest.mark.parametrize("raise_on_status", (True, False))
def test_wsgi_retry_exhaustion(raise_on_status):
    attempts = 0

    def unavailable(environ, start_response):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("temporary failure")
        start_response("503 Service Unavailable", [])
        return [b"unavailable"]

    retries = RetryConfiguration(total=2, status_forcelist=(503,), raise_on_status=raise_on_status)
    with Session(app=unavailable, retries=retries) as s:
        if raise_on_status:
            with pytest.raises(MaxRetryError, match="503"):
                s.get("/")
        else:
            resp = s.get("/")
            assert resp.status_code == 503
            assert resp.content == b"unavailable"
        assert attempts == 3


def test_wsgi_text_upload():
    with Session(app=app) as s:
        payload = s.post("/echo", data="café").json()
        assert payload["body"] == "café"
        assert payload["headers"]["Content-Length"] == "5"


@pytest.mark.parametrize("chunks", [(b"foo", b"", b"bar"), ("foo", "", "bar")])
def test_wsgi_iterable_upload(chunks):
    with Session(app=app) as s:
        payload = s.post("/echo", data=iter(chunks)).json()
        assert payload["body"] == "foobar"
        assert payload["headers"]["Content-Length"] == "6"
        assert "Transfer-Encoding" not in payload["headers"]


def test_wsgi_iterable_input():
    def echo_input(environ, start_response):
        start_response("200 OK", [("Content-Type", environ["CONTENT_TYPE"])])
        return [environ["wsgi.input"].read(int(environ["CONTENT_LENGTH"]))]

    with Session(app=echo_input) as s:
        body = iter((b"foo", b"", b"bar"))
        resp = s.post("/", data=body, headers={"Content-Type": "application/octet-stream"})
        assert resp.headers["Content-Type"] == "application/octet-stream"
        assert resp.content == b"foobar"


def test_wsgi_stream_response():
    with Session(app=app) as s:
        resp = s.post(
            "/echo",
            data="foobar" * 32,
            stream=True,
        )
        assert resp.status_code == 200
        chunks = list(resp.iter_content(6))
        assert all(0 < len(chunk) <= 6 for chunk in chunks)
        payload = json.loads(b"".join(chunks))
        assert payload["path"] == "/echo"
        assert payload["body"] == "foobar" * 32


def test_wsgi_raw_stream():
    def generate(environ, start_response):
        start_response("200 OK", [])
        yield b"one"
        yield b""
        yield b"two"
        yield b"three"

    with Session(app=generate) as s:
        resp = s.get("/", stream=True)
        assert resp.raw.read(4) == b"onet"
        assert b"".join(resp.raw) == b"wothree"
        resp.close()
        assert resp.raw.read() == b""


def test_wsgi_interrupted_stream():
    def generate(environ, start_response):
        start_response("200 OK", [])
        yield b"first"
        raise RuntimeError("stream interrupted")

    with Session(app=generate) as s:
        resp = s.get("/", stream=True)
        chunks = resp.iter_content(5)
        assert next(chunks) == b"first"
        with pytest.raises(RuntimeError, match="stream interrupted"):
            next(chunks)


@pytest.mark.parametrize("stream", (True, False))
def test_wsgi_deferred_start_response(stream):
    def generate(environ, start_response):
        start_response("201 Created", [("Content-Type", "text/plain")])
        yield b"hello "
        yield b"world"

    with Session(app=generate) as s:
        resp = s.get("/hello", stream=stream)
        assert resp.status_code == 201
        assert resp.headers["Content-Type"] == "text/plain"
        assert resp.content == b"hello world"


def test_wsgi_close_deferred_response():
    closed = False

    def generate(environ, start_response):
        nonlocal closed
        start_response("200 OK", [])
        try:
            yield b"first"
            pytest.fail("The rest of the response should not be read")
        finally:
            closed = True

    with Session(app=generate) as s:
        resp = s.get("/", stream=True)
        assert not closed
        resp.close()
        assert closed


def test_wsgi_missing_start_response():
    def generate(environ, start_response):
        yield b"missing headers"

    with Session(app=generate, retries=0) as s:
        with pytest.raises(MaxRetryError, match="start_response"):
            s.get("/")


def test_wsgi_sse():
    with Session(app=app) as s:
        resp = s.get("sse://default/sse-events")
        assert resp.status_code == 200

        ext = resp.extension
        assert ext is not None
        assert ext.closed is False

        events = []
        while True:
            event = ext.next_payload()
            if event is None:
                break
            assert isinstance(event, ServerSentEvent)
            events.append(event)

        assert len(events) == 8
        assert events[0].data == "event 0"
        assert events[0].event == "message"
        assert events[0].id == "0"
        assert events[3].data == "first\n\n last"
        assert events[3].retry == 1500
        assert events[4].event == "done"
        assert events[4].data == "finished"
        assert events[4].id == "2"
        assert events[4].retry is None
        assert [(e.data, e.id) for e in events[5:]] == [("café", "2"), ("reset", ""), ("last", "")]
        assert ext.closed is True


@pytest.mark.parametrize("ending", (b"\r\n", b"\n", b"\r"))
def test_wsgi_sse_line_endings(ending):
    def events(environ, start_response):
        start_response("200 OK", [("Content-Type", "text/event-stream")])
        yield b"\xef"
        yield b"\xbb\xbfdata: a\xe2\x80\xa8b" + ending + b"data: c" + ending * 2

    with Session(app=events) as s:
        resp = s.get("sse://default/events")
        assert resp.extension.next_payload().data == "a\u2028b\nc"
        assert resp.extension.next_payload() is None


def test_wsgi_sse_deferred_start_response():
    def events(environ, start_response):
        start_response("200 OK", [("Content-Type", "text/event-stream")])
        yield b"data: " + environ["wsgi.url_scheme"].encode() + b"\r"
        yield b"\n\r"
        yield b"\ndata: second\n\rdata: incomplete\n"

    with Session(app=events) as s:
        resp = s.get("psse://default/events")
        assert resp.status_code == 200
        assert resp.headers["Content-Type"] == "text/event-stream"
        assert resp.extension.next_payload().data == "http"
        assert resp.extension.next_payload().data == "second"
        assert resp.extension.next_payload() is None


def test_wsgi_sse_send_forbidden():
    with Session(app=app) as s:
        resp = s.get("sse://default/sse-events")
        ext = resp.extension

        with pytest.raises(NotImplementedError):
            ext.send_payload("nope")

        ext.close()


def test_wsgi_sse_close():
    with Session(app=app) as s:
        resp = s.get("sse://default/sse-events")
        ext = resp.extension

        assert ext.next_payload(raw=True) == "event: message\ndata: event 0\nid: 0\n\n"
        ext.close()
        assert ext.closed is True
        ext.close()
        with pytest.raises(OSError, match="closed"):
            ext.next_payload()


def test_wsgi_websocket_not_supported():
    with Session(app=app) as s:
        with pytest.raises(MaxRetryError) as exc_info:
            s.get("ws://default/ws-echo")
        assert isinstance(exc_info.value.reason, NotImplementedError)
        assert "WebSocket is not supported over WSGI" in str(exc_info.value.reason)


def test_wsgi_relative_redirect_not_followed():
    # Regression for jawah/niquests#406: a relative Location with a wsgi://
    # base url used to raise MissingSchema even when allow_redirects=False.
    with Session(app=app) as s:
        resp = s.get("/redirect-me", allow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers.get("location") == "/path/to/home"


def test_wsgi_relative_redirect_followed():
    with Session(app=app) as s:
        resp = s.get("/redirect-me", allow_redirects=True)
        assert resp.status_code == 200
        assert resp.json()["message"] == "home"
        assert len(resp.history) == 1
        assert resp.url == "wsgi://default/path/to/home"
