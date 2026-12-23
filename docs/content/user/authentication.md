# Authentication

Pass credentials with `auth` on a single request or assign them to `session.auth` for subsequent requests. Choose the authentication method your service requires.

## Basic authentication

For HTTP Basic authentication, pass the username and password as a pair. This example uses HTTPBingo’s public test credentials.

```{.python .record-basic-auth}
import niquests

url = "https://httpbingo.org/basic-auth/user/pass"
response = niquests.get(url, auth=("user", "pass"))
print(response.status_code)  # 200
```

The pair is shorthand for `HTTPBasicAuth("user", "pass")` from `niquests.auth`.

### For DNS

If your DNS over HTTPS provider requires Basic authentication, include the username and password in the resolver URL.

```{.python .download .local-setup}
from niquests import Session

with Session(resolver="doh://user:pass@my-resolver.tld") as s:
    resp = s.get("https://httpbingo.org/get")
```

## Passing a bearer token

Pass `auth=my_token` to send `Authorization: Bearer <token>`.

!!! note

    If the value includes an authentication scheme, Niquests keeps that scheme. For example, `auth="Token abc"` sends `Authorization: Token abc`.

### For DNS

For a DNS over HTTPS provider that accepts a token, put the token before `@` in the resolver URL.

```{.python .download .local-setup}
from niquests import Session

with Session(resolver="doh://token@my-resolver.tld") as s:
    resp = s.get("https://httpbingo.org/get")
```

### netrc authentication

With `trust_env=True`, Niquests checks the host’s `.netrc` entry when preparing an initial request without authentication or an `Authorization` header. Matching credentials use HTTP Basic authentication. Set `NETRC` to specify a custom file.

## Digest authentication

Use `HTTPDigestAuth` to handle the server’s Digest challenge.

=== "Sync"

    ```{.python .record-digest-auth}
    from niquests import Session
    from niquests.auth import HTTPDigestAuth

    auth = HTTPDigestAuth("user", "pass")
    with Session(auth=auth) as session:
        r = session.get("https://httpbingo.org/digest-auth/auth/user/pass")
        print(r.status_code, [step.status_code for step in r.history])
    ```

=== "Async"

    ```{.python .record-digest-auth_async}
    import asyncio
    from niquests import AsyncSession
    from niquests.auth import AsyncHTTPDigestAuth


    async def main():
        auth = AsyncHTTPDigestAuth("user", "pass")
        async with AsyncSession(auth=auth) as session:
            r = await session.get("https://httpbingo.org/digest-auth/auth/user/pass")
            print(r.status_code, [step.status_code for step in r.history])


    asyncio.run(main())
    ```

## OAuth 1 authentication

Pass the `OAuth1` handler from [Requests-OAuthlib](../extensions/requests.md#requests-oauthlib) to `auth=`.

Create `OAuth1` with your application's key, secret and user tokens from your credential store. Pass the resulting handler only to the intended service.

See [OAuth](https://oauth.net/) and the [Requests-OAuthlib examples](https://github.com/requests/requests-oauthlib) for setup instructions.

## OAuth 2 and OpenID Connect authentication

The `requests-oauthlib` library also handles OAuth 2, the authentication mechanism
underpinning OpenID Connect. See the [requests-oauthlib OAuth2 documentation](https://requests-oauthlib.readthedocs.io/en/latest/oauth2_workflow.html) for
details of the various OAuth 2 credential management flows:

* [Web Application Flow](https://requests-oauthlib.readthedocs.io/en/latest/oauth2_workflow.html#web-application-flow)
* [Mobile Application Flow](https://requests-oauthlib.readthedocs.io/en/latest/oauth2_workflow.html#mobile-application-flow)
* [Legacy Application Flow](https://requests-oauthlib.readthedocs.io/en/latest/oauth2_workflow.html#legacy-application-flow)
* [Backend Application Flow](https://requests-oauthlib.readthedocs.io/en/latest/oauth2_workflow.html#backend-application-flow)

## Other authentication

The [extension directory](../community/extensions.md) lists authentication handlers for [Kerberos](../extensions/requests.md#requests-kerberos), [NTLM](../extensions/requests.md#requests-ntlm), [GSSAPI](../extensions/requests.md#requests-gssapi) and [AWS Signature Version 4](../extensions/requests.md#requests-aws4auth).

## New forms of authentication

[Write a custom authentication handler](../guide/custom-auth.md) to modify a request before it is sent. The guide covers `AuthBase` and `AsyncAuthBase`.

## Next steps

- [Build a GitHub API client](../cookbook/api-client.md)
- [Write an authentication handler](../guide/custom-auth.md)
- [Manage session cookies](../guide/cookies.md)
- [Authentication API](../api/auth.md)
