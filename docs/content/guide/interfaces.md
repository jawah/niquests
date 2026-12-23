# Network interfaces

Use a session to select an IP family or bind outgoing connections to a local address. These settings apply to the connections the session opens.

## Disable either IPv4 or IPv6

Set `disable_ipv6=True` to use only IPv4. Set `disable_ipv4=True` to use only IPv6.

```{.python .record-ipv4}
from niquests import Session

with Session(disable_ipv6=True) as session:
    response = session.get("https://httpbingo.org/get")
    print(response.conn_info.destination_address[0])
```

!!! warning

    Setting both `disable_ipv4` and `disable_ipv6` raises `RuntimeError`.

## Setting the source network adapter

Set `source_address` to a local address and port. Replace `0.0.0.0` with an IPv4 address assigned to the interface you want to use.

```{.python .record-bind-interface}
from niquests import Session

with Session(source_address=("0.0.0.0", 0), disable_ipv6=True) as session:
    print(session.source_address)
    print(session.get("https://httpbingo.org/get").status_code)
```

Port `0` lets the operating system choose an ephemeral port. The wildcard address lets it choose the interface too.

## Next steps

- [Race IPv4 and IPv6](happy-eyeballs.md)
- [Configure a proxy](proxies.md)
- [Session API](../api/sessions.md)
