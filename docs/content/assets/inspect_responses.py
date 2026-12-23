"""Build bounded, read-only previews for the playground worker."""

from __future__ import annotations

import json
from itertools import islice
from weakref import WeakSet

from niquests import Response

seen = WeakSet()


def preview(body):
    if body is False:
        return None  # Reading .content here would consume a live stream.
    if body is None:
        return ""
    if not isinstance(body, (bytes, str)):
        return "Streaming request body"
    text = body[:32768]
    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="replace")
    return text if len(body) <= 32768 else text + "\n… preview truncated"


def headers(values):
    return [(key, str(value)[:2048]) for key, value in islice(values.items(), 64)]


def inspect_responses(namespace, result):
    responses = []
    for value in [*namespace.values(), result]:
        values = value if type(value) in (list, tuple) else (value,)
        for item in islice(values, 100):
            if not isinstance(item, Response) or item in seen:
                continue
            if item.lazy or item.request is None:
                continue
            seen.add(item)
            if len(responses) >= 12:
                continue
            responses.append(
                {
                    "status": item.status_code,
                    "url": item.url,
                    "elapsed": round(item.elapsed.total_seconds() * 1000),
                    "headers": headers(item.headers),
                    "cookies": [(c.name, c.value) for c in islice(item.cookies, 64)],
                    "body": preview(item._content),
                    "method": item.request.method,
                    "sent": headers(item.request.headers),
                    "payload": preview(item.request.body),
                }
            )
    return json.dumps(responses)
