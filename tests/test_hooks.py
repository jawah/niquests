from __future__ import annotations

import asyncio
from functools import wraps
from operator import itemgetter

import pytest

import niquests
from niquests import hooks

from .testserver.server import Server


def hook(value):
    return value[1:]


async def ahook(value):
    return value[1:]


@pytest.mark.parametrize(
    "hooks_list, result",
    (
        (hook, "ata"),
        ([hook, lambda x: None, hook], "ta"),
    ),
)
def test_hooks(hooks_list, result):
    assert hooks.dispatch_hook("response", {"response": hooks_list}, "Data") == result


@pytest.mark.parametrize(
    "hooks_list, result",
    (
        (hook, "ata"),
        (itemgetter(0), "D"),
        (str, "Data"),
        ([hook, lambda x: None, hook], "ta"),
    ),
)
def test_hooks_with_kwargs(hooks_list, result):
    assert hooks.dispatch_hook("response", {"response": hooks_list}, "Data", should_not_crash=True) == result


def test_decorated_one_argument_hook(httpbin):
    calls = []

    def legacy(response):
        return response

    @wraps(legacy)
    def wrapper(*args, **kwargs):
        calls.append(args[0])
        return legacy(*args, **kwargs)

    response = niquests.get(httpbin("get"), hooks={"response": wrapper})
    assert calls == [response]


def test_builtin_hook_type_error():
    recorded = {}
    entries = iter([("first", 1), None, ("last", 2)])
    with pytest.raises(TypeError):
        hooks.dispatch_hook("response", {"response": recorded.update}, entries, extra=True)
    assert recorded == {"first": 1}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "hooks_list, result",
    (
        (ahook, "ata"),
        ([ahook, lambda x: None, hook], "ta"),
    ),
)
async def test_ahooks(hooks_list, result):
    assert (await hooks.async_dispatch_hook("response", {"response": hooks_list}, "Data")) == result


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "hooks_list, result",
    (
        (hook, "ata"),
        ([hook, lambda x: None, ahook], "ta"),
    ),
)
async def test_ahooks_with_kwargs(hooks_list, result):
    assert (await hooks.async_dispatch_hook("response", {"response": hooks_list}, "Data", should_not_crash=True)) == result


@pytest.mark.asyncio
async def test_dispatch_without_hooks():
    response = niquests.Response()
    assert hooks.dispatch_hook("response", None, response) is response
    assert await hooks.async_dispatch_hook("response", None, response) is response


@pytest.mark.parametrize("hook_cls", [hooks.LifeCycleHook, hooks.AsyncLifeCycleHook])
def test_lifecycle_hook_get(hook_cls):
    lifecycle = hook_cls()
    fallback = []
    assert lifecycle.get("response", fallback) is lifecycle["response"]
    assert lifecycle.get("unknown") is None
    assert lifecycle.get("unknown", fallback) is fallback
    with pytest.raises(KeyError):
        lifecycle["unknown"]


@pytest.mark.asyncio
@pytest.mark.parametrize("client", ["sync", "async", "async_with_sync_hook"])
@pytest.mark.parametrize("stream", [False, True])
async def test_response_hook_type_error(httpbin, client, stream):
    calls = []
    # Even a keyword error raised inside the callback must propagate unchanged.
    error = TypeError("nested() takes no keyword arguments")

    def record(response, **kwargs):
        calls.append(response)
        if len(calls) == 1:
            raise error

    async def async_record(response, **kwargs):
        record(response, **kwargs)

    # A failing response hook interrupts the request before the body is read.
    if client == "sync":
        with niquests.Session(pool_maxsize=1) as session:
            with pytest.raises(TypeError) as exc:
                session.get(httpbin("get"), hooks={"response": record}, stream=stream)
            assert calls[0].raw.closed
            assert session.get(httpbin("get")).status_code == 200
    else:
        callback = async_record if client == "async" else record
        async with niquests.AsyncSession(pool_maxsize=1) as session:
            with pytest.raises(TypeError) as exc:
                await session.get(httpbin("get"), hooks={"response": callback}, stream=stream)
            assert calls[0].raw.closed
            assert (await session.get(httpbin("get"))).status_code == 200

    assert exc.value is error
    assert [r.status_code for r in calls] == [200]


@pytest.mark.parametrize("event", ["pre_send", "on_upload", "early_response"])
def test_send_hook_type_error(event):
    error = TypeError("nested() got an unexpected keyword argument 'multiplexed'")

    def fail(value):
        raise error

    server = Server.text_response_server(
        "HTTP/1.1 103 Early Hints\r\n\r\nHTTP/1.1 200 OK\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
        host="127.0.0.1",
        request_timeout=0.1,
        requests_to_handle=2,
    )
    with server as (host, port), niquests.Session(retries=0, timeout=5) as s:
        s.trust_env = False
        url = f"http://{host}:{port}/"
        with pytest.raises(TypeError) as exc:
            s.post(url, data=b"payload", hooks={event: fail})
        assert exc.value is error
        assert s.get(url).status_code == 200
    assert sum(request.startswith(b"POST ") for request in server.handler_results) == (0 if event == "pre_send" else 1)


def test_response_hook_error_during_close():
    closed = False
    error = ValueError("hook failed")

    def app(environ, start_response):
        nonlocal closed
        start_response("200 OK", [])
        try:
            yield b"first"
            pytest.fail("The rest of the response should not be read")
        finally:
            closed = True
            raise OSError("close failed")

    def fail(response):
        raise error

    with niquests.Session(app=app) as session:
        with pytest.raises(ValueError) as exc:
            session.get("/", stream=True, hooks={"response": fail})
        assert exc.value is error
        assert closed


@pytest.mark.asyncio
async def test_cancel_response_hook(httpbin):
    started = asyncio.get_running_loop().create_future()

    async def wait(response):
        started.set_result(response)
        await asyncio.Event().wait()

    async with niquests.AsyncSession(pool_maxsize=1) as session:
        task = asyncio.create_task(session.get(httpbin("get"), hooks={"response": wait}))
        response = await asyncio.wait_for(started, 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert response.raw.closed
        assert (await session.get(httpbin("get"))).status_code == 200


@pytest.mark.asyncio
async def test_default_lifecycle_hooks_with_early_response():
    early = []

    class EarlyHints(hooks.AsyncLifeCycleHook):
        async def early_response(self, response, **kwargs):
            early.append(response.status_code)
            return await super().early_response(response, **kwargs)

    sync = hooks.LifeCycleHook()
    async_hooks = EarlyHints()
    combined = sync + async_hooks
    assert len(combined) == len(hooks.default_hooks())
    assert combined.get("early_response") == [sync.early_response, async_hooks.early_response]

    server = Server.text_response_server("HTTP/1.1 103 Early Hints\r\n\r\nHTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
    with server as (host, port):
        response = await niquests.aget(f"http://{host}:{port}/", hooks=combined)
        assert early == [103]
        assert response.status_code == 200
        assert response.content == b"ok"


def test_add_invalid_lifecycle_hook():
    with pytest.raises(TypeError):
        hooks.LifeCycleHook() + hooks.default_hooks()


@pytest.mark.asyncio
async def test_combined_lifecycle_hooks(httpbin):
    class First(hooks.LifeCycleHook):
        def pre_request(self, request, **kwargs):
            request.headers["X-Order"] = "first"

    class Second(hooks.AsyncLifeCycleHook):
        async def pre_request(self, request, **kwargs):
            request.headers["X-Order"] += ", second"

    first = First()
    async with niquests.AsyncSession() as session:
        r = await session.post(httpbin("post"), data=b"hello", hooks=first + Second())
        original = await session.get(httpbin("headers"), hooks=first)

    body = r.json()
    assert body["headers"]["X-Order"] == "first, second"
    assert body["data"] == "hello"
    assert original.json()["headers"]["X-Order"] == "first"


def test_default_hooks():
    assert hooks.default_hooks() == {
        "pre_request": [],
        "pre_send": [],
        "on_upload": [],
        "early_response": [],
        "response": [],
    }
