from __future__ import annotations

import pytest

import niquests
from niquests import hooks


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
        ([hook, lambda x: None, hook], "ta"),
    ),
)
def test_hooks_with_kwargs(hooks_list, result):
    assert hooks.dispatch_hook("response", {"response": hooks_list}, "Data", should_not_crash=True) == result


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
