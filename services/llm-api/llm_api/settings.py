import re
from collections.abc import Mapping
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network, ip_network
from typing import Final

MAX_HOSTS: Final[int] = 16
MAX_TRUSTED_PROXIES: Final[int] = 16
MAX_HOST_LENGTH: Final[int] = 253
MAX_PORT: Final[int] = 65535
DEFAULT_WEB_API_BASE_URL: Final[str] = "http://website-api:8080"
DEFAULT_ALLOWED_HOSTS: Final[str] = "llm-api,localhost,127.0.0.1"

REGION: Final[re.Pattern[str]] = re.compile(r"(?=.{1,32}\Z)[a-z]{2}(-[a-z0-9]+){1,4}")
MODEL_ID: Final[re.Pattern[str]] = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,2047}")
INTEGER: Final[re.Pattern[str]] = re.compile(r"[0-9]{1,6}")
HOST_LABEL: Final[re.Pattern[str]] = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")
CIDR: Final[re.Pattern[str]] = re.compile(r"[0-9A-Fa-f:.]{2,45}/[0-9]{1,3}")
BASE_URL: Final[re.Pattern[str]] = re.compile(
    r"https?://(?:\[(?P<ipv6>[0-9a-f:.]{2,45})\]|(?P<host>[a-z0-9.-]{1,253}))"
    r"(?::(?P<port>[0-9]{1,5}))?/?",
    re.ASCII | re.IGNORECASE,
)

type IPNetwork = IPv4Network | IPv6Network


class SettingsError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Settings:
    aws_region: str
    bedrock_model_id: str
    aws_endpoint_url_bedrock_runtime: str | None
    web_api_base_url: str
    allowed_hosts: frozenset[str]
    trusted_proxies: tuple[IPNetwork, ...]
    max_llm_calls: int
    max_searches: int
    max_terms_per_step: int
    max_candidates_per_step: int
    max_output_tokens: int
    max_results: int
    body_timeout_seconds: int
    request_timeout_seconds: int
    llm_read_timeout_seconds: int
    web_api_timeout_seconds: int
    max_open_requests: int
    max_concurrent_searches: int
    llm_workers: int
    web_api_connections: int
    client_rate_per_minute: int
    client_rate_burst: int
    global_rate_per_minute: int
    global_rate_burst: int
    breaker_failures: int
    breaker_seconds: int


def load_settings(environ: Mapping[str, str]) -> Settings:
    def integer(name: str, default: int, low: int, high: int) -> int:
        value: str = environ.get(name, "")
        if not value:
            return default
        if not INTEGER.fullmatch(value) or not low <= int(value) <= high:
            raise _invalid(name, f"must be an integer from {low} to {high}")
        return int(value)

    settings: Settings = Settings(
        aws_region=_required(
            environ, "AWS_REGION", REGION, "must be a region name of at most 32 characters"
        ),
        bedrock_model_id=_required(
            environ, "BEDROCK_MODEL_ID", MODEL_ID, "must be a model id or ARN"
        ),
        aws_endpoint_url_bedrock_runtime=_base_url(
            environ, "AWS_ENDPOINT_URL_BEDROCK_RUNTIME", ""
        )
        or None,
        web_api_base_url=_base_url(environ, "WEB_API_BASE_URL", DEFAULT_WEB_API_BASE_URL),
        allowed_hosts=_allowed_hosts(environ),
        trusted_proxies=_trusted_proxies(environ),
        max_llm_calls=integer("LLM_API_MAX_LLM_CALLS", 4, 2, 6),
        max_searches=integer("LLM_API_MAX_SEARCHES", 3, 1, 5),
        max_terms_per_step=integer("LLM_API_MAX_TERMS_PER_STEP", 3, 1, 5),
        max_candidates_per_step=integer("LLM_API_MAX_CANDIDATES_PER_STEP", 16, 1, 20),
        max_output_tokens=integer("LLM_API_MAX_OUTPUT_TOKENS", 1024, 256, 4096),
        max_results=integer("LLM_API_MAX_RESULTS", 24, 1, 50),
        body_timeout_seconds=integer("LLM_API_BODY_TIMEOUT_SECONDS", 5, 1, 10),
        request_timeout_seconds=integer("LLM_API_REQUEST_TIMEOUT_SECONDS", 25, 5, 60),
        llm_read_timeout_seconds=integer("LLM_API_LLM_READ_TIMEOUT_SECONDS", 10, 1, 30),
        web_api_timeout_seconds=integer("LLM_API_WEB_API_TIMEOUT_SECONDS", 4, 1, 10),
        max_open_requests=integer("LLM_API_MAX_OPEN_REQUESTS", 64, 1, 512),
        max_concurrent_searches=integer("LLM_API_MAX_CONCURRENT_SEARCHES", 8, 1, 32),
        llm_workers=integer("LLM_API_LLM_WORKERS", 16, 1, 64),
        web_api_connections=integer("LLM_API_WEB_API_CONNECTIONS", 6, 1, 32),
        client_rate_per_minute=integer("LLM_API_CLIENT_RATE_PER_MINUTE", 60, 1, 6000),
        client_rate_burst=integer("LLM_API_CLIENT_RATE_BURST", 20, 1, 1000),
        global_rate_per_minute=integer("LLM_API_GLOBAL_RATE_PER_MINUTE", 120, 1, 6000),
        global_rate_burst=integer("LLM_API_GLOBAL_RATE_BURST", 40, 1, 1000),
        breaker_failures=integer("LLM_API_BREAKER_FAILURES", 5, 1, 50),
        breaker_seconds=integer("LLM_API_BREAKER_SECONDS", 10, 1, 300),
    )
    if settings.request_timeout_seconds <= settings.body_timeout_seconds:
        raise _invalid(
            "LLM_API_REQUEST_TIMEOUT_SECONDS",
            "must be greater than LLM_API_BODY_TIMEOUT_SECONDS",
        )
    if settings.llm_workers < settings.max_concurrent_searches:
        raise _invalid(
            "LLM_API_LLM_WORKERS", "must be at least LLM_API_MAX_CONCURRENT_SEARCHES"
        )
    return settings


def _invalid(name: str, rule: str) -> SettingsError:
    return SettingsError(f"invalid setting {name}: {rule}")


def _required(
    environ: Mapping[str, str], name: str, pattern: re.Pattern[str], rule: str
) -> str:
    value: str = environ.get(name, "")
    if not value:
        raise SettingsError(f"missing required setting {name}")
    if not pattern.fullmatch(value):
        raise _invalid(name, rule)
    return value


def _base_url(environ: Mapping[str, str], name: str, default: str) -> str:
    value: str = environ.get(name, "") or default
    if not value:
        return ""
    match: re.Match[str] | None = BASE_URL.fullmatch(value)
    if match is None or not _is_authority(match["host"], match["ipv6"], match["port"]):
        raise _invalid(
            name, "must be an http or https URL with a host and optional port only"
        )
    return value.removesuffix("/")


def _is_authority(host: str | None, ipv6: str | None, port: str | None) -> bool:
    if port is not None and not 1 <= int(port) <= MAX_PORT:
        return False
    if ipv6 is not None:
        try:
            IPv6Address(ipv6)
        except ValueError:
            return False
        return True
    return host is not None and _is_host(host.lower())


def _is_host(host: str) -> bool:
    labels: list[str] = host.split(".")
    if len(host) > MAX_HOST_LENGTH or not all(map(HOST_LABEL.fullmatch, labels)):
        return False
    if not labels[-1].isdecimal():
        return True
    try:
        IPv4Address(host)
    except ValueError:
        return False
    return True


def _allowed_hosts(environ: Mapping[str, str]) -> frozenset[str]:
    name: str = "LLM_API_ALLOWED_HOSTS"
    value: str = environ.get(name, "") or DEFAULT_ALLOWED_HOSTS
    hosts: list[str] = value.lower().split(",")
    if len(hosts) > MAX_HOSTS or not value.isascii() or not all(map(_is_host, hosts)):
        raise _invalid(
            name,
            f"must be 1 to {MAX_HOSTS} host names or IPv4 addresses, comma separated, "
            "without port or wildcard",
        )
    return frozenset(hosts)


def _trusted_proxies(environ: Mapping[str, str]) -> tuple[IPNetwork, ...]:
    name: str = "LLM_API_TRUSTED_PROXIES"
    value: str = environ.get(name, "")
    if not value:
        return ()
    networks: list[IPNetwork] = []
    try:
        for entry in value.split(","):
            if not CIDR.fullmatch(entry):
                raise ValueError
            networks.append(ip_network(entry, strict=True))
    except ValueError:
        networks.clear()
    if not 1 <= len(networks) <= MAX_TRUSTED_PROXIES or any(
        network.prefixlen == 0 for network in networks
    ):
        raise _invalid(
            name,
            f"must be at most {MAX_TRUSTED_PROXIES} networks in CIDR notation, "
            "comma separated, without a /0 network",
        )
    return tuple(networks)
