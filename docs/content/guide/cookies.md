# Cookies { #cookie-jar }

Inspect `response.cookies` to see the cookies a server returned. Use a session to keep cookies between requests.

## Read and send cookies { #cookies }

Read a cookie from the response that set it. Stop at the redirect so you can inspect that response directly.

```{.python .record-read-cookie}
import niquests

r = niquests.get("https://httpbingo.org/cookies/set?theme=dark", allow_redirects=False)
print(r.cookies["theme"])
```

Pass a dictionary to `cookies=` to send your own values.

```{.python .record-send-cookies}
import niquests

r = niquests.get("https://httpbingo.org/cookies", cookies={"flavor": "mint"})
print(r.json()["cookies"])
```

A `RequestsCookieJar` can scope cookies by domain and path. Only the first cookie matches this URL.

```{.python .record-cookie-paths}
import niquests

jar = niquests.cookies.RequestsCookieJar()
jar.set("theme", "dark", domain="httpbingo.org", path="/cookies")
jar.set("other", "value", domain="httpbingo.org", path="/elsewhere")
r = niquests.get("https://httpbingo.org/cookies", cookies=jar)
print(r.json()["cookies"])
```

The same response and request cookie APIs are available asynchronously:

```{.python .record-send-cookies_async}
import asyncio
import niquests


async def main():
    url = "https://httpbingo.org/cookies"
    cookies = {"flavor": "mint"}
    r = await niquests.aget(url, cookies=cookies)
    print(r.json()["cookies"])


asyncio.run(main())
```

!!! note

    `Response.cookies`,
    `Session.cookies` and
    `AsyncSession.cookies` are always typed as
    `RequestsCookieJar`. This means you can use them directly as a mapping
    (e.g. `session.cookies.set(...)` or `response.cookies['name']`) without first asserting or
    casting the type, which static type checkers like mypy used to require.

    This is **not** a runtime-breaking change. Any
    `CookieJar` (or plain mapping) you *pass in* is still
    accepted: a plain `CookieJar` is silently coerced to a
    `RequestsCookieJar`, while a custom subclass (such as
    `MozillaCookieJar` and
    other file-backed jars) is left untouched at the request level so it keeps its behavior.

    Assigning a different jar directly, such as `session.cookies = MozillaCookieJar("cookies.txt")`,
    still works at runtime. Type checkers may flag this assignment.

By default, sessions merge cookies received through `Set-Cookie` into their
cookie jar. Set `allow_incoming_cookies=False` to prevent that merge. Response
cookies remain available, and cookies you set explicitly are still sent:

=== "Sync"

    ```{.python .record-incoming-cookies}
    import niquests

    with niquests.Session(allow_incoming_cookies=False) as session:
        session.cookies.set('outgoing', 'yes')
        r = session.get('https://httpbingo.org/cookies/set?incoming=no')
        assert 'incoming' not in session.cookies
        print(r.json()["cookies"])
    ```

=== "Async"

    ```{.python .record-incoming-cookies_async}
    import asyncio
    import niquests


    async def main():
        async with niquests.AsyncSession(allow_incoming_cookies=False) as session:
            session.cookies.set('outgoing', 'yes')
            r = await session.get('https://httpbingo.org/cookies/set?incoming=no')
            assert 'incoming' not in session.cookies
            print(r.json()["cookies"])


    asyncio.run(main())
    ```

## Next steps

- [Stay signed in across requests](../cookbook/login.md)
- [Share settings in a session](../user/advanced.md)
- [Work with HTTP headers](headers.md)
- [Cookie API](../api/cookies.md)
