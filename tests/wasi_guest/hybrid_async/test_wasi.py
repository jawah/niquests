from __future__ import annotations

import pickle

import niquests
from niquests.adapters import AsyncHTTPAdapter
from niquests.extensions.wasi import _capabilities as capabilities
from niquests.extensions.wasi._async._adapter import AsyncWASIAdapter


async def test_hybrid_selection_and_requests() -> None:
    async with niquests.AsyncSession() as session:
        assert capabilities.HAS_WASI_P3_SOCKETS
        assert capabilities.HAS_WASI_P3_HTTP
        assert not capabilities.HAS_WASI_TLS_SUPPORT
        assert isinstance(session.get_adapter("http://localhost:8888"), AsyncHTTPAdapter)
        assert isinstance(session.get_adapter("https://httpbingo.org"), AsyncWASIAdapter)
        assert (await session.get("http://localhost:8888/get")).status_code == 200
        assert (await session.get("https://httpbingo.org/get")).status_code == 200
        data = pickle.dumps(session)
    async with pickle.loads(data) as restored:
        assert isinstance(restored.get_adapter("http://localhost:8888"), AsyncHTTPAdapter)
        assert isinstance(restored.get_adapter("https://httpbingo.org"), AsyncWASIAdapter)
        assert (await restored.get("http://localhost:8888/get")).status_code == 200


CASES = {"hybrid-selection-and-requests": test_hybrid_selection_and_requests}
