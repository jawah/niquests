from __future__ import annotations

import pytest

import niquests
from niquests._compat import HAS_LEGACY_URLLIB3
from niquests.structures import AsyncQuicSharedCache, CaseInsensitiveDict, LookupDict, QuicSharedCache, SharableLimitedDict

if not HAS_LEGACY_URLLIB3:
    from urllib3 import HTTPHeaderDict
else:
    from urllib3_future import HTTPHeaderDict


class TestCaseInsensitiveDict:
    @pytest.fixture(autouse=True)
    def setup(self):
        """CaseInsensitiveDict instance with "Accept" header."""
        self.case_insensitive_dict = CaseInsensitiveDict()
        self.case_insensitive_dict["Accept"] = "application/json"

    def test_list(self):
        assert list(self.case_insensitive_dict) == ["Accept"]

    possible_keys = pytest.mark.parametrize("key", ("accept", "ACCEPT", "aCcEpT", "Accept"))

    @possible_keys
    def test_getitem(self, key):
        assert self.case_insensitive_dict[key] == "application/json"

    @possible_keys
    def test_delitem(self, key):
        del self.case_insensitive_dict[key]
        assert key not in self.case_insensitive_dict

    def test_lower_items(self):
        assert list(self.case_insensitive_dict.lower_items()) == [("accept", "application/json")]

    def test_repr(self):
        assert repr(self.case_insensitive_dict) == "{'Accept': 'application/json'}"

    def test_copy(self):
        copy = self.case_insensitive_dict.copy()
        assert copy is not self.case_insensitive_dict
        assert copy == self.case_insensitive_dict

    @pytest.mark.parametrize(
        "other, result",
        (
            ({"AccePT": "application/json"}, True),
            ({}, False),
            (None, False),
        ),
    )
    def test_instance_equality(self, other, result):
        assert (self.case_insensitive_dict == other) is result

    def test_lossless_convert_into_mono_entry(self):
        o = HTTPHeaderDict()
        o.add("Hello", "1")
        o.add("Hello", "2")
        o.add("Hello", "3")
        o.add("FooBar", "Baz")

        u = CaseInsensitiveDict(o)

        assert u["Hello"] == "1, 2, 3"
        assert "1, 2, 3" in repr(u)

        for item in u.items():
            assert isinstance(item, tuple)

    def test_numeric_headers(self, httpbin):
        response = niquests.get(httpbin("headers"), headers={"X-Count": 0, "X-Rate": 1.5})
        headers = response.json()["headers"]
        assert headers["X-Count"] == "0"
        assert headers["X-Rate"] == "1.5"

    @pytest.mark.parametrize("first, second", [(b"one", "two"), ("one", b"two")])
    def test_mixed_header_values(self, first, second):
        raw = HTTPHeaderDict()
        raw.add("X-Note", first)
        raw.add("x-note", second)
        headers = CaseInsensitiveDict(raw)
        assert headers["X-NOTE"] == "one, two"
        assert list(headers.items()) == [("X-Note", "one, two")]
        assert headers == {"x-note": "one, two"}

    def test_repeated_byte_values(self):
        raw = HTTPHeaderDict()
        raw.add("X-Note", b"one")
        raw.add("X-Note", b"two")
        headers = CaseInsensitiveDict(raw)
        assert headers["X-Note"] == b"one, two"
        assert dict(headers.lower_items()) == {"x-note": b"one, two"}


def test_sharable_limited_dict():
    cache = SharableLimitedDict(max_size=1)
    cache["first"] = 1
    assert dict(cache) == {"first": 1}
    cache["second"] = 2
    assert dict(cache) == {"second": 2}


@pytest.mark.parametrize("cache_cls", [SharableLimitedDict, QuicSharedCache, AsyncQuicSharedCache])
def test_update_full_cache(cache_cls):
    cache = cache_cls(max_size=2)
    first = ("first.example", 443)
    second = ("second.example", 443)
    cache[first] = first
    cache[second] = second
    cache[first] = ("first.example", 8443)
    assert dict(cache) == {first: ("first.example", 8443), second: second}


@pytest.mark.parametrize("cache_cls", [QuicSharedCache, AsyncQuicSharedCache])
def test_quic_cache_eviction(cache_cls):
    cache = cache_cls(max_size=1)
    cache.add_domain("first.example")
    cache.add_domain("second.example", alt_port=8443)
    assert dict(cache) == {("second.example", 443): ("second.example", 8443)}
    cache.add_domain("first.example")
    assert dict(cache) == {("first.example", 443): ("first.example", 443)}


@pytest.mark.parametrize("cache_cls", [SharableLimitedDict, QuicSharedCache, AsyncQuicSharedCache])
def test_cache_evicts_oldest_entry(cache_cls):
    cache = cache_cls(max_size=3)
    for name in ("first", "second", "third", "fourth", "fifth"):
        cache[name] = name
    assert list(cache) == ["third", "fourth", "fifth"]


@pytest.mark.parametrize("cache_cls", [SharableLimitedDict, QuicSharedCache, AsyncQuicSharedCache])
def test_cache_update_refreshes_entry(cache_cls):
    cache = cache_cls(max_size=3)
    cache["first"] = 1
    cache["second"] = 2
    cache["third"] = 3
    cache["first"] = 4
    cache["fourth"] = 5
    assert dict(cache) == {"third": 3, "first": 4, "fourth": 5}


class TestLookupDict:
    @pytest.fixture(autouse=True)
    def setup(self):
        """LookupDict instance with "bad_gateway" attribute."""
        self.lookup_dict = LookupDict("test")
        self.lookup_dict.bad_gateway = 502

    def test_repr(self):
        assert repr(self.lookup_dict) == "<lookup 'test'>"

    get_item_parameters = pytest.mark.parametrize(
        "key, value",
        (
            ("bad_gateway", 502),
            ("not_a_key", None),
        ),
    )

    @get_item_parameters
    def test_getitem(self, key, value):
        assert self.lookup_dict[key] == value

    @get_item_parameters
    def test_get(self, key, value):
        assert self.lookup_dict.get(key) == value
