# Run as a WASI component

## Choose a transport { #running-as-a-wasi-component }

*Added in 3.21.0.*

WASI is an excellent fit for sandboxed applications, plug-ins, serverless functions,
and edge deployments. A component starts without ambient access to the network or
filesystem: its WIT world declares what it can use, and the host decides which of
those capabilities to grant when it runs the component. The same component can
therefore be deployed under different security policies without changing its Python
code.

!!! tip

    WASI can play a key role in deploying agents at scale. A library such
    as [padwan-llm](https://github.com/polarsen-io/padwan-llm) can help build
    agent loops in a constrained WASI runtime using Niquests.

For the most complete Niquests experience, prefer the WASI socket interfaces. Use
Preview 2 sockets for synchronous code and Preview 3 sockets for asynchronous code.
The matching `wasi:cli/command` world from the componentize-py source distribution
includes those interfaces.

Install Niquests with the Rustls backend so that HTTPS can run over WASI sockets, then
download the matching componentize-py source archive:

```sh
python -m pip install "niquests[rtls]" "componentize-py==0.25.0"
python -m pip download --no-deps --no-binary=:all: "componentize-py==0.25.0"
python -m tarfile -e componentize_py-0.25.0.tar.gz .
```

!!! note

    The PyPI wheel installs the `componentize-py` executable but does not include
    its WASI WIT definitions. The source archive provides the required `wit/`
    directory; keep both at the same pinned version.

Choose the execution model for your component:

=== "Sync"

    Use Preview 2 sockets for a synchronous component:

    ```{.python .snippet}
    import niquests
    from wit_world import exports


    class Run(exports.Run):
        def run(self) -> None:
            response = niquests.get("https://httpbingo.org/get", timeout=10)
            print(response.status_code)
    ```

    Build against the Preview 2 command world, then grant network and DNS access:

    ```console
    $ componentize-py -d componentize_py-0.25.0/wit -w wasi:cli/command@0.2.0 componentize app -o app.wasm
    $ wasmtime run -Sinherit-network -Sallow-ip-name-lookup=y app.wasm
    ```

=== "Async"

    Use Preview 3 sockets for an asynchronous component:

    ```{.python .snippet}
    import niquests
    from wit_world import exports


    class Run(exports.Run):
        async def run(self) -> None:
            response = await niquests.aget("https://httpbingo.org/get", timeout=10)
            print(response.status_code)
    ```

    Build against the Preview 3 command world, then enable Preview 3, network, and DNS access:

    ```console
    $ componentize-py -d componentize_py-0.25.0/wit -w wasi:cli/command@0.3.0 componentize app -o app.wasm
    $ wasmtime run -Sp3 -Sinherit-network -Sallow-ip-name-lookup=y app.wasm
    ```

!!! warning

    Request timeouts are currently not enforced when combining Preview 3 sockets with
    componentize-py. Async cancellation is not implemented by componentize-py, so a
    `timeout` value is accepted silently but does not interrupt the request or raise
    a timeout exception. This limitation does not apply to WASI HTTP 0.3: its host
    request options enforce connect, first-byte, and between-byte timeouts normally.

!!! important

    `-Sallow-ip-name-lookup=y` is the DNS permission for WASI sockets. Without it,
    `inherit-network` still exposes sockets, but URLs containing hostnames such as
    `httpbingo.org` cannot be resolved. It is not required by a WIT HTTP-only
    component: under `-Shttp`, the host HTTP service performs DNS on the component's
    behalf.

!!! tip

    You can omit `-Sallow-ip-name-lookup=y` when using a custom Niquests resolver.
    That permission specifically exposes name resolution through the host or parent
    environment; it is not required for DNS carried over the component's permitted
    network sockets. This distinction matters for sandboxed workloads: parent DNS may
    reveal private names and addresses from an internal namespace, such as Kubernetes
    cluster DNS, even when the application only needs public Internet destinations.

    In that situation, deny host name lookup and configure an explicit external
    resolver, such as DNS over HTTPS or TLS. Ensure that the resolver can be
    bootstrapped without host DNS, for example by addressing a trusted resolver by IP
    or supplying an otherwise pre-resolved endpoint. You may also use the in-memory
    resolver if that's simpler.

The example grants network access and permission to resolve names, but no host
directory is preopened. Do not add `--dir` unless the application genuinely needs
host files. Be aware that Wasmtime's `inherit-network` grant is intentionally broad:
it exposes the host network namespace rather than only the URL shown above. In
production, prefer a host-level destination allowlist over unrestricted inherited
network access when your runtime supports one.

Niquests selects the available WASI transport automatically; application code does
not mount an adapter. Socket WIT provides native connection pooling, protocol
negotiation, WebSocket, SSE, redirects, and the usual Session behavior. A host-managed
WASI HTTP interface is also supported as a constrained fallback. See
[wasi advanced](../guide/wasi.md) before choosing that contract or designing a least-authority
deployment.

!!! note

    Preview 3 and its componentize-py integration are still evolving. Pin your
    component toolchain and runtime together for reproducible deployments.

## WASI transports and capabilities

*Added in 3.21.0.*

WASI separates a component's *static contract* from the host's *runtime grant*.
Importing a socket or HTTP interface in a WIT world makes that operation representable;
it does not grant ambient authority. Conversely, a host network flag cannot help a
component whose world omitted the corresponding interface. A successful deployment
needs both halves.

Niquests performs capability discovery from the generated `wit_world` bindings and
selects a transport without exposing WASI-specific application APIs:

- A synchronous `Session` prefers Preview 2 sockets. Preview 1
  socket compatibility remains available as a legacy heuristic, but should not be
  selected for new components.
- An asynchronous `AsyncSession` prefers Preview 3 sockets.
- If matching sockets are absent, synchronous code can use `wasi:http@0.2.0` and
  asynchronous code can use `wasi:http@0.3.0`.
- When sockets are present without a usable Rustls backend, Niquests can use sockets
  for plaintext HTTP and the matching WIT HTTP interface for HTTPS. This hybrid
  arrangement lets the host retain TLS authority.

Native socket support requires urllib3.future 2.24.900 or newer. HTTPS over those
sockets additionally requires `niquests[rtls]`. If neither a usable socket contract
nor a matching WIT HTTP contract is present, requests fail with
`InvalidSchema` rather than silently escaping the sandbox.

### Socket WIT

For componentize-py applications, these command worlds are the recommended starting
point:

```text
package example:client;

world sync-client {
    include wasi:cli/command@0.2.0;
}

world async-client {
    include wasi:cli/command@0.3.0;
}
```

The command worlds provide the matching socket, polling, clock, random, CLI, and
filesystem interfaces expected by the Python runtime and urllib3.future. Interface
presence is not equivalent to host filesystem access: files remain inaccessible until
a directory is explicitly preopened.

With Wasmtime, a typical socket grant is:

```sh
wasmtime run -Sinherit-network -Sallow-ip-name-lookup=y component.wasm
```

Add `-Sp3` for a Preview 3 component. `inherit-network` is broad authority: it
allows the guest to use the host network namespace. Prefer runtime-specific address,
port, and DNS allowlists where available. `allow-ip-name-lookup` permits host name
resolution; omitting it is useful for components restricted to literal addresses, but
normal HTTPS URLs will generally require it.

The socket path preserves the native urllib3.future transport model. Its practical
properties include:

- DNS and connection establishment occur through WASI sockets.
- Sessions pool and reuse connections and can multiplex HTTP/2 streams.
- HTTP version controls, source addresses, custom resolvers, proxies, WebSockets, SSE,
  response trailers, and connection metadata remain available when their own
  dependencies and permissions are present.
- TLS executes inside the component through Rustls. Certificate bundles, client
  certificates, and verification policy therefore belong to the guest rather than
  the host HTTP service.
- Pool sizing and keep-alive settings consume component resources and can increase the
  number of simultaneously open host sockets.

### WIT HTTP

WIT HTTP is a higher-level capability. Instead of receiving TCP sockets, the component
submits an HTTP request resource to the host. A minimal HTTP-oriented world adds the
following imports to the CLI, clock, random, filesystem, and I/O interfaces required by
the Python runtime:

```text
// Synchronous Preview 2
import wasi:http/types@0.2.0;
import wasi:http/outgoing-handler@0.2.0;

// Asynchronous Preview 3
import wasi:http/types@0.3.0;
import wasi:http/client@0.3.0;
```

The corresponding Wasmtime grant is `-Shttp`; Preview 3 additionally needs
`-Sp3`. No inherited socket permission is required. This is a smaller and often more
appropriate authority surface for untrusted plug-ins and edge functions that only
need outbound HTTP. `-Sallow-ip-name-lookup=y` is also unnecessary on this path:
the component passes an authority to the host HTTP service, which performs DNS under
the host's own policy.

The reduction in authority intentionally moves transport policy to the host:

- The host owns DNS, TCP, TLS, certificate trust, and protocol negotiation.
  `verify=False`, custom CA bundles, and TLS client certificates are consequently
  rejected.
- Custom DNS resolvers, source-address binding, SOCKS/HTTP proxies, and raw WebSocket
  upgrades are unavailable because the component never receives a socket.
- The negotiated HTTP version and low-level connection information are not exposed by
  the WIT contract. `response.http_version` and
  `response.conn_info` should not be
  used for transport decisions on this path.
- Connection reuse, multiplexing, and maximum concurrency are host concerns. Pool
  sizing and HTTP-version toggles cannot compel the host to change its behavior.
- WASI HTTP has no intermediate-response channel, so the `early_response` hook does
  not observe informational 1xx responses.
- Request and response body streaming, SSE, retries, cookies, redirects, upload
  progress, trailers, and `allow_redirects=False` remain managed by Niquests where
  the WIT version exposes the necessary resources.
- Connect, first-byte, and between-byte timeout values are passed to WIT request
  options. Enforcement and error timing ultimately belong to the host implementation.

Host behavior is implementation-specific. For example, Wasmtime's stock WASI HTTP
service currently uses HTTP/1.1 and may establish a fresh DNS/TCP/TLS path per request;
another host may pool or route requests differently. Code using WIT HTTP should treat
those details as opaque.

### Permission design

Use the narrowest contract that still provides the semantics your application needs:

| Requirement | WIT contract | Typical Wasmtime grant | Security and behavior impact |
| --- | --- | --- | --- |
| Outbound HTTP only | `wasi:http` 0.2 or 0.3 | `-Shttp` | Host mediates DNS, TLS, protocols, and destinations. |
| Native synchronous networking | Preview 2 sockets | `-Sinherit-network -Sallow-ip-name-lookup=y` | Guest controls pooling and transport; receives broad socket authority. |
| Native asynchronous networking | Preview 3 sockets | `-Sp3 -Sinherit-network -Sallow-ip-name-lookup=y` | Same transport control with the evolving P3 async ABI. |
| Host files | Filesystem interfaces plus preopens | `--dir host::/guest` | Exposes the selected host subtree; unrelated to basic network access. |
| HTTPS over sockets | P2/P3 sockets plus Rustls | `-Sinherit-network -Sallow-ip-name-lookup=y` | TLS keys, trust, and verification execute inside the guest. |
| HTTPS through the host | Matching WIT HTTP | `-Shttp` | Host trust policy is mandatory; guest TLS customization is unavailable. |

Avoid importing both transports merely as a precaution. Socket capability takes
precedence, so adding socket WIT and broad network grants changes both the authority
surface and the selected implementation. Include both only for a deliberate hybrid or
portable world, and test each host policy independently.

## Next steps

- [Run Python in the browser](pyodide.md)
- [Compare runtimes](../tools/compatibility.md)
- [Session API](../api/sessions.md)
