"""Domain control: a DNS TXT record proves the user controls the domain.

The user publishes  _vanishtrace.<domain>  TXT  "vanishtrace-verify=<token>".
It is checked when the user verifies AND again before every scan, so removing the record
stops scanning. Reserved test domains (RFC 2606 / RFC 6761: example.com/net/org, *.example,
*.test, *.invalid, *.localhost) need no record, but they only ever get mock data: nothing
about them is fetched from the network.
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable

Resolver = Callable[[str, str], list[str]]  # (name, rdtype) -> record texts; [] if none

TXT_LABEL = "_vanishtrace"
TXT_PREFIX = "vanishtrace-verify="
TEST_DOMAINS = {"example.com", "example.net", "example.org"}
TEST_SUFFIXES = (".example", ".test", ".invalid", ".localhost")
LABEL_RE = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")


class DomainError(ValueError):
    pass


def normalize(raw: str) -> str:
    name = str(raw or "").strip().lower().rstrip(".")
    name = re.sub(r"^https?://", "", name).split("/", 1)[0].split(":", 1)[0]
    try:
        name = name.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise DomainError("That is not a valid domain name.") from exc
    labels = name.split(".")
    if len(labels) < 2 or len(name) > 253 or not all(LABEL_RE.match(x) for x in labels):
        raise DomainError("That is not a valid domain name.")
    if labels[-1].isdigit():
        raise DomainError("Use a domain name, not an IP address.")
    return name


def is_test_domain(name: str) -> bool:
    """Reserved for testing by RFC 2606 / RFC 6761; never scanned over the network."""
    if name in TEST_DOMAINS or any(name.endswith("." + d) for d in TEST_DOMAINS):
        return True
    return name.endswith(TEST_SUFFIXES)


def new_token() -> str:
    return secrets.token_hex(16)


def expected_record(token: str) -> str:
    return TXT_PREFIX + token


def txt_present(resolver: Resolver, name: str, token: str) -> bool:
    want = expected_record(token)
    records = resolver(f"{TXT_LABEL}.{name}", "TXT")
    return any(r.strip().strip('"') == want for r in records)


def dns_resolver(timeout: float = 5.0) -> Resolver:
    """The real resolver (dnspython). Returns [] for missing names or records."""
    import dns.exception
    import dns.resolver

    res = dns.resolver.Resolver()
    res.lifetime = timeout

    def resolve(name: str, rdtype: str) -> list[str]:
        try:
            answer = res.resolve(name, rdtype)
        except (
            dns.resolver.NXDOMAIN,
            dns.resolver.NoAnswer,
            dns.resolver.NoNameservers,
            dns.exception.Timeout,
        ):
            return []
        out = []
        for r in answer:
            if rdtype == "TXT":
                out.append(b"".join(r.strings).decode("utf-8", "replace"))
            else:
                out.append(r.to_text())
        return out

    return resolve
