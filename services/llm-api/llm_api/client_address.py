import re
from collections.abc import Sequence
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network, ip_address
from typing import Final

type RawHeaders = Sequence[tuple[bytes, bytes]]
type IPAddress = IPv4Address | IPv6Address

MAX_HOST_BYTES: Final[int] = 255
MAX_FORWARDED_BYTES: Final[int] = 1024
MAX_FORWARDED_ENTRIES: Final[int] = 20
HOST: Final[re.Pattern[bytes]] = re.compile(rb"([A-Za-z0-9.-]+)(?::[0-9]{1,5})?")


def header_values(headers: RawHeaders, name: bytes) -> list[bytes]:
    return [value for key, value in headers if key.lower() == name]


def is_allowed_host(headers: RawHeaders, allowed: frozenset[str]) -> bool:
    match header_values(headers, b"host"):
        case [value] if len(value) <= MAX_HOST_BYTES:
            host: re.Match[bytes] | None = HOST.fullmatch(value)
            return host is not None and host[1].decode("ascii").lower() in allowed
        case _:
            return False


def client_address(
    peer: str | None,
    headers: RawHeaders,
    trusted: Sequence[IPv4Network | IPv6Network],
) -> IPv4Address | IPv6Address | None:
    peer_address: IPAddress | None = _parse(peer or "")
    if peer_address is None or not _is_trusted(peer_address, trusted):
        return peer_address
    return _forwarded_client(headers, trusted) or peer_address


def _forwarded_client(
    headers: RawHeaders, trusted: Sequence[IPv4Network | IPv6Network]
) -> IPAddress | None:
    joined: bytes = b",".join(header_values(headers, b"x-forwarded-for"))
    entries: list[str] = joined.decode("latin-1").split(",")
    if len(joined) > MAX_FORWARDED_BYTES or len(entries) > MAX_FORWARDED_ENTRIES:
        return None
    for entry in reversed(entries):
        address: IPAddress | None = _parse(entry.strip(" \t"))
        if address is None or not _is_trusted(address, trusted):
            return address
    return None


def _parse(text: str) -> IPAddress | None:
    if "%" in text:
        return None
    try:
        address: IPAddress = ip_address(text)
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


def _is_trusted(
    address: IPAddress, trusted: Sequence[IPv4Network | IPv6Network]
) -> bool:
    return any(address in network for network in trusted)
