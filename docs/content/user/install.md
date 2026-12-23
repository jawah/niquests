# Installation

## Install Niquests { #install }

Choose the tool you already use. Pip installs into the active environment. The other commands add Niquests to your project's dependencies.

=== "pip"

    ```sh
    python -m pip install niquests
    ```

=== "uv"

    ```sh
    uv add niquests
    ```

=== "PDM"

    ```sh
    pdm add niquests
    ```

=== "Poetry"

    ```sh
    poetry add niquests
    ```

Check the installed version, TLS backend and available protocols.

```sh
python -m niquests.help
```

Send your [first request](quickstart.md), [check runtime support](../tools/compatibility.md) or [read the release notes](../community/updates.md).

### Dependencies

Your package manager installs four required packages. It also installs `wassima` and `qh3` when your environment meets their requirements.

<div id="dependency-tree" role="group" aria-label="Default installation dependencies" markdown="1">

[**Niquests**](https://pypi.org/project/niquests/){ data-icon="package" }

- [**charset-normalizer** Detects the encoding of response text when the server omits it.](https://pypi.org/project/charset-normalizer/){ data-icon="languages" }
- [**urllib3-future** Low-level HTTP library](https://pypi.org/project/urllib3-future/){ data-icon="network" }
    - [**h11** HTTP/1.1 State Machine](https://pypi.org/project/h11/){ data-icon="arrow-right-left" }
    - [**jh2** HTTP/2 State Machine](https://pypi.org/project/jh2/){ data-icon="layers" }
    - [**qh3** QUIC and HTTP/3 State Machines *On supported platforms*](https://pypi.org/project/qh3/){ data-icon="zap" }
- [**wassima** Loads trusted root certificates from your operating system. *Except on Emscripten*](https://pypi.org/project/wassima/){ data-icon="shield-check" }

</div>

!!! note "When does HTTP/3 come with Niquests?"

    `urllib3-future` requests `qh3` when your Python version, operating system and
    CPU architecture match its installation rules for prebuilt wheels. For example,
    these rules include Linux on x86_64, AArch64, i686 and RISC-V, but skip Linux
    on LoongArch64, FreeBSD and NetBSD. You can request the [`http3` extra](#extras)
    explicitly on other platforms. Your package manager may then build `qh3` from source.

!!! warning

    Installing Niquests also installs `urllib3-future`. Its default wheel
    intentionally makes `import urllib3` resolve to urllib3.future. This selection
    applies to the Python environment, so other packages there that import
    `urllib3` receive urllib3.future too.

    This default preserves compatibility with Requests integrations that import
    urllib3 directly or exchange its objects. See
    [urllib3 future namespace](../community/faq.md#why-urllib3future-provides-the-urllib3-namespace) for the complete rationale, compatibility controls,
    alternatives considered, and audit links.

!!! note

    Namespace replacement is the default, not a requirement. You can keep upstream
    `urllib3` and urllib3.future under separate namespaces. See
    [urllib3 future cohabitation](../community/faq.md#cohabitation) for pip, Poetry, PDM, and uv instructions.

### Extras

Extras enable features that ship with Niquests. For third-party packages, see [Extensions](../community/extensions.md).

Choose the features you need. To combine extras, separate their names with commas, as in `"niquests[socks,ws]"`.

**WebSockets** use `wsproto` with the `ws` extra. For the `websockets` backend, choose `ws-fast`.

```sh
python -m pip install "niquests[ws]"
```

**SOCKS proxies** require the `socks` extra.

```sh
python -m pip install "niquests[socks]"
```

**Rustls** is available through the `rtls` extra.

```sh
python -m pip install "niquests[rtls]"
```

**BoringSSL** is available through the `utls` extra. Its [Chrome profile](../guide/fingerprints.md)
provides a browser-like TLS handshake and default HTTP headers.

```sh
python -m pip install "niquests[utls]"
```

**Compression and JSON** support includes Brotli, Zstandard and the `meteorjson` decoder with `speedups`.

```sh
python -m pip install "niquests[speedups]"
```

For **Zstandard** alone, install `zstd`.

```sh
python -m pip install "niquests[zstd]"
```

**HTTP/3 and OCSP** both use `qh3`. If your platform skipped it during installation, request `http3` or its alias `ocsp`.

```sh
python -m pip install "niquests[http3]"
```

**The `full` extra** includes Brotli, Zstandard, `meteorjson`, WebSockets, SOCKS and Rustls. Install `utls` separately for BoringSSL.

```sh
python -m pip install "niquests[full]"
```

## Get the source code

Niquests is actively developed on GitHub, where the code is
[always available](https://github.com/jawah/niquests).

Clone the repository.

```sh
git clone https://github.com/jawah/niquests.git
```

You can also download the [tarball](https://github.com/jawah/niquests/tarball/main) or the [ZIP archive](https://github.com/jawah/niquests/archive/refs/heads/main.zip).

```sh
curl -OL https://github.com/jawah/niquests/tarball/main
```

To install from the cloned repository, run these commands.

```sh
cd niquests
python -m pip install .
```

## Next steps

- [Send your first request](quickstart.md)
- [Compare runtimes](../tools/compatibility.md)
- [Request functions](../api/functions.md)
