from __future__ import annotations

import ipaddress
import json
import socket
import stat
import struct
import subprocess
import time
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, Final

import support

PROJECT: Final[str] = "htzt-regression"
SUBNET_PREFIX: Final[str] = "10.243"
CHANGED_SUBNET_PREFIX: Final[str] = "10.246"
WEB_PORT: Final[int] = 18243
BOUND_PORT: Final[int] = 39511
ANY_PORT: Final[int] = 39512
RECREATION_PORT: Final[int] = 39513
ANY_ADDRESS: Final[str] = "0.0.0.0"
LOOPBACK: Final[str] = "127.0.0.1"
HOST_SOURCE: Final[str] = "host"
LISTENER_LIFETIME: Final[int] = 1800
CONNECT_TIMEOUT: Final[float] = 3.0
PROBE_TIMEOUT: Final[float] = 300.0
PUBLIC_NAMES: Final[tuple[str, ...]] = ("example.com", "example.org", "www.iana.org")
RESOLVER_CANDIDATES: Final[tuple[Path, ...]] = (
    Path("/run/systemd/resolve/resolv.conf"),
    Path("/etc/resolv.conf"),
)

ENDPOINTS: Final[dict[str, dict[str, str]]] = {
    "web": {"edge": "1.10", "web_llm": "2.10", "web_api": "3.10", "web_db": "4.10"},
    "llm-api": {"web_llm": "2.11", "llm_api": "5.11", "llm_upstream": "7.11"},
    "website-api": {"web_api": "3.12", "llm_api": "5.12", "api_db": "6.12"},
    "db": {"web_db": "4.13", "api_db": "6.13"},
    "aws-emulator": {"llm_upstream": "7.14"},
}
NETWORK_OCTETS: Final[dict[str, int]] = {
    "edge": 1,
    "web_llm": 2,
    "web_api": 3,
    "web_db": 4,
    "llm_api": 5,
    "api_db": 6,
    "llm_upstream": 7,
}
LISTEN_SUFFIXES: Final[dict[str, tuple[str, ...]]] = {
    "web": ("1.10",),
    "llm-api": ("2.11",),
    "website-api": ("3.12", "5.12"),
}
SERVICE_PORTS: Final[dict[str, int]] = {"web": 8080, "llm-api": 8000, "website-api": 8080}
ALLOWED_PATHS: Final[dict[tuple[str, str], str]] = {
    ("web", "llm-api"): "2.11",
    ("web", "website-api"): "3.12",
    ("web", "db"): "4.13",
    ("llm-api", "website-api"): "5.12",
    ("llm-api", "aws-emulator"): "7.14",
    ("website-api", "db"): "6.13",
}
DOCUMENTED_REVERSE_PATHS: Final[dict[tuple[str, str], str]] = {
    ("llm-api", "web"): "2.10",
    ("website-api", "web"): "3.10",
    ("website-api", "llm-api"): "5.11",
    ("db", "web"): "4.10",
    ("db", "website-api"): "6.12",
    ("aws-emulator", "llm-api"): "7.11",
}

PHP_LISTENER: Final[str] = r"""
$port = $argv[1];
$tcp = [];
$udp = [];
foreach (array_slice($argv, 3) as $address) {
    $server = stream_socket_server("tcp://$address:$port", $code, $message);
    $datagram = stream_socket_server("udp://$address:$port", $code, $message, STREAM_SERVER_BIND);
    if (!$server || !$datagram) {
        fwrite(STDERR, "cannot bind $address: $message\n");
        exit(1);
    }
    $tcp[] = $server;
    $udp[] = $datagram;
}
file_put_contents("/tmp/htzt-$port.pid", getmypid());
$end = time() + (int) $argv[2];
while (time() < $end) {
    $ready = array_merge($tcp, $udp);
    $write = null;
    $except = null;
    if (!stream_select($ready, $write, $except, 1)) {
        continue;
    }
    foreach ($ready as $stream) {
        if (in_array($stream, $udp, true)) {
            $data = stream_socket_recvfrom($stream, 512);
            file_put_contents("/tmp/htzt-$port.udp", $data, FILE_APPEND);
        } elseif ($client = @stream_socket_accept($stream, 1)) {
            fclose($client);
        }
    }
}
"""

PYTHON_LISTENER: Final[str] = r"""
import os, select, socket, sys, time
port = int(sys.argv[1])
tcp, udp = [], []
for address in sys.argv[3:]:
    server = socket.create_server((address, port), backlog=64)
    datagram = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    datagram.bind((address, port))
    tcp.append(server)
    udp.append(datagram)
with open(f"/tmp/htzt-{port}.pid", "w") as marker:
    marker.write(str(os.getpid()))
end = time.monotonic() + int(sys.argv[2])
while time.monotonic() < end:
    for ready in select.select(tcp + udp, [], [], 1)[0]:
        if ready in udp:
            with open(f"/tmp/htzt-{port}.udp", "ab") as log:
                log.write(ready.recvfrom(512)[0])
        else:
            ready.accept()[0].close()
"""

PERL_LISTENER: Final[str] = r"""
use strict;
use warnings;
use IO::Select;
use IO::Socket::INET;
my ($port, $life, @addresses) = @ARGV;
my $select = IO::Select->new;
my %datagrams;
for my $address (@addresses) {
    my $server = IO::Socket::INET->new(LocalAddr => $address, LocalPort => $port,
        Proto => "tcp", Listen => 64, ReuseAddr => 1) or die "cannot bind $address: $!";
    my $datagram = IO::Socket::INET->new(LocalAddr => $address, LocalPort => $port,
        Proto => "udp") or die "cannot bind $address: $!";
    $select->add($server, $datagram);
    $datagrams{fileno($datagram)} = 1;
}
open(my $marker, ">", "/tmp/htzt-$port.pid") or die $!;
print {$marker} $$;
close($marker);
my $end = time() + $life;
while (time() < $end) {
    for my $ready ($select->can_read(1)) {
        if ($datagrams{fileno($ready)}) {
            $ready->recv(my $data, 512);
            open(my $log, ">>", "/tmp/htzt-$port.udp") or die $!;
            print {$log} $data;
            close($log);
        } else {
            my $client = $ready->accept;
            close($client) if $client;
        }
    }
}
"""

PYTHON_CLIENT: Final[str] = r"""
import socket, sys
from concurrent.futures import ThreadPoolExecutor
port, source, hosts = int(sys.argv[1]), sys.argv[2], sys.argv[3:]
def probe(host):
    connected = 0
    try:
        socket.create_connection((host, port), 3).close()
        connected = 1
    except OSError:
        pass
    for attempt in range(3):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as datagram:
                datagram.sendto(f"{source}>{host}\n".encode(), (host, port))
        except OSError:
            pass
    return f"{host} {connected}"
with ThreadPoolExecutor(len(hosts)) as pool:
    print("\n".join(pool.map(probe, hosts)))
"""

PHP_CLIENT: Final[str] = r"""
$port = $argv[1];
$source = $argv[2];
foreach (array_slice($argv, 3) as $host) {
    $connection = @stream_socket_client("tcp://$host:$port", $code, $message, 3);
    echo $host, " ", $connection ? 1 : 0, "\n";
    if ($connection) {
        fclose($connection);
    }
    $datagram = @stream_socket_client("udp://$host:$port", $code, $message, 3);
    if (!$datagram) {
        continue;
    }
    for ($attempt = 0; $attempt < 3; $attempt++) {
        @fwrite($datagram, "$source>$host\n");
        usleep(50000);
    }
    fclose($datagram);
}
"""

BASH_CLIENT: Final[str] = r"""
port="$1"
source="$2"
shift 2
for host in "$@"; do
    (
        connected=0
        timeout 3 bash -c 'exec 3<>"/dev/tcp/$0/$1"' "$host" "$port" 2>/dev/null && connected=1
        for attempt in 1 2 3; do
            timeout 3 bash -c 'printf "%s\n" "$2" >"/dev/udp/$0/$1"' \
                "$host" "$port" "$source>$host" 2>/dev/null
        done
        echo "$host $connected"
    ) &
done
wait
"""

PYTHON_RESOLVER: Final[str] = r"""
import socket, sys
try:
    print(socket.getaddrinfo(sys.argv[1], None, socket.AF_INET)[0][4][0])
except OSError:
    print("unresolved")
"""

PHP_RESOLVER: Final[str] = r"""
$addresses = @gethostbynamel($argv[1]);
echo $addresses ? $addresses[0] : "unresolved", "\n";
"""

BASH_RESOLVER: Final[str] = r"""
result="$(timeout 40 getent ahostsv4 "$1" | head -n 1)"
if [ -n "$result" ]; then echo "${result%% *}"; else echo unresolved; fi
"""

LANGUAGES: Final[dict[str, str]] = {
    "web": "php",
    "website-api": "php",
    "llm-api": "python",
    "aws-emulator": "python",
    "db": "perl",
}


@dataclass(frozen=True)
class Reach:
    tcp: frozenset[tuple[str, str]]
    udp: frozenset[tuple[str, str]]


@dataclass(frozen=True)
class PublicTarget:
    name: str
    address: str


def address_of(prefix: str, suffix: str) -> str:
    return f"{prefix}.{suffix}"


def addresses_of(prefix: str, service: str) -> tuple[str, ...]:
    return tuple(address_of(prefix, suffix) for suffix in ENDPOINTS[service].values())


def listen_addresses(prefix: str, service: str) -> tuple[str, ...]:
    if service not in LISTEN_SUFFIXES:
        return (ANY_ADDRESS,)
    return tuple(address_of(prefix, suffix) for suffix in LISTEN_SUFFIXES[service])


def mac_of(network: str, suffix: str) -> str:
    return f"02:00:00:00:{NETWORK_OCTETS[network]:02d}:{suffix.split('.')[1]}"


def paths_for(
    paths: dict[tuple[str, str], str], services: Sequence[str]
) -> dict[tuple[str, str], str]:
    return {
        (source, destination): suffix
        for (source, destination), suffix in paths.items()
        if source in services and destination in services
    }


def container_command(service: str, *command: str) -> list[str]:
    if service == "db":
        return ["bash", "-c", command[0], "bash", *command[1:]]
    if LANGUAGES[service] == "php":
        return ["php", "-r", command[0], "--", *command[1:]]
    return ["python", "-c", command[0], *command[1:]]


def execute_checked(
    stack: support.Stack, service: str, command: Sequence[str], timeout: float = 60
) -> str:
    result: subprocess.CompletedProcess[str] = stack.execute(service, *command, timeout=timeout)
    if result.returncode != 0:
        raise AssertionError(
            f"expected probe command in {service} to succeed, got {result.returncode}:\n"
            f"{result.stdout[-2000:]}\n{result.stderr[-2000:]}"
        )
    return result.stdout


def start_listener(
    stack: support.Stack, service: str, port: int, addresses: Sequence[str]
) -> None:
    arguments: list[str] = [str(port), str(LISTENER_LIFETIME), *addresses]
    command: list[str] = (
        ["perl", "-e", PERL_LISTENER, *arguments]
        if service == "db"
        else container_command(
            service,
            PHP_LISTENER if LANGUAGES[service] == "php" else PYTHON_LISTENER,
            *arguments,
        )
    )
    support.run(["docker", "exec", "--detach", stack.container_id(service), *command], check=True)
    deadline: float = time.monotonic() + 30
    while time.monotonic() < deadline:
        if stack.execute(service, "test", "-s", f"/tmp/htzt-{port}.pid").returncode == 0:
            return
        time.sleep(0.2)
    raise AssertionError(
        f"expected a temporary listener in {service} on {addresses} port {port}, none started"
    )


def start_listeners(stack: support.Stack, prefix: str, services: Sequence[str]) -> None:
    for service in services:
        start_listener(stack, service, BOUND_PORT, listen_addresses(prefix, service))
        start_listener(stack, service, ANY_PORT, (ANY_ADDRESS,))


def probe_from(
    stack: support.Stack, source: str, hosts: Sequence[str], port: int
) -> frozenset[str]:
    script: str = (
        BASH_CLIENT
        if source == "db"
        else PHP_CLIENT if LANGUAGES[source] == "php" else PYTHON_CLIENT
    )
    output: str = execute_checked(
        stack,
        source,
        container_command(source, script, str(port), source, *hosts),
        timeout=PROBE_TIMEOUT,
    )
    results: dict[str, bool] = {}
    for line in output.splitlines():
        host, _, connected = line.partition(" ")
        results[host] = connected == "1"
    if set(results) != set(hosts):
        raise AssertionError(f"expected a probe result for {hosts} from {source}, got:\n{output}")
    return frozenset(host for host, connected in results.items() if connected)


def datagrams_received(
    stack: support.Stack, services: Sequence[str], port: int
) -> frozenset[tuple[str, str]]:
    time.sleep(1)
    received: set[tuple[str, str]] = set()
    for service in services:
        output: str = execute_checked(
            stack,
            service,
            ["sh", "-c", f"cat /tmp/htzt-{port}.udp 2>/dev/null || true"],
        )
        for line in output.splitlines():
            source, separator, host = line.partition(">")
            if separator:
                received.add((source, host))
    return frozenset(received)


def probe_matrix(
    stack: support.Stack, prefix: str, services: Sequence[str], port: int
) -> Reach:
    def probe_source(source: str) -> list[tuple[str, str]]:
        hosts: list[str] = [
            host
            for destination in services
            if destination != source
            for host in (destination, *addresses_of(prefix, destination))
        ]
        return [(source, host) for host in probe_from(stack, source, hosts, port)]

    with ThreadPoolExecutor(len(services)) as pool:
        tcp: frozenset[tuple[str, str]] = frozenset(
            pair for pairs in pool.map(probe_source, services) for pair in pairs
        )
    udp: frozenset[tuple[str, str]] = frozenset(
        (source, host)
        for source, host in datagrams_received(stack, services, port)
        if source in services and host not in (source, *addresses_of(prefix, source))
    )
    return Reach(tcp, udp)


def host_connects(address: str, port: int) -> bool:
    try:
        socket.create_connection((address, port), CONNECT_TIMEOUT).close()
    except OSError:
        return False
    return True


def probe_from_host(
    stack: support.Stack, prefix: str, services: Sequence[str], port: int
) -> Reach:
    addresses: list[str] = [
        address for service in services for address in addresses_of(prefix, service)
    ]
    with ThreadPoolExecutor(len(addresses)) as pool:
        connected: list[bool] = list(
            pool.map(lambda address: host_connects(address, port), addresses)
        )
    for address in addresses:
        for _ in range(3):
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as datagram:
                try:
                    datagram.sendto(f"{HOST_SOURCE}>{address}\n".encode(), (address, port))
                except OSError:
                    pass
    tcp: frozenset[tuple[str, str]] = frozenset(
        (HOST_SOURCE, address) for address, success in zip(addresses, connected) if success
    )
    udp: frozenset[tuple[str, str]] = frozenset(
        pair for pair in datagrams_received(stack, services, port) if pair[0] == HOST_SOURCE
    )
    return Reach(tcp, udp)


def resolve_in(stack: support.Stack, service: str, name: str) -> str | None:
    script: str = (
        BASH_RESOLVER
        if service == "db"
        else PHP_RESOLVER if LANGUAGES[service] == "php" else PYTHON_RESOLVER
    )
    output: str = execute_checked(
        stack, service, container_command(service, script, name), timeout=90
    ).strip()
    if output == "unresolved":
        return None
    return str(ipaddress.IPv4Address(output))


def listening_addresses(table: str, port: int) -> frozenset[str]:
    addresses: set[str] = set()
    for line in table.splitlines():
        fields: list[str] = line.split()
        if len(fields) < 4 or fields[3] != "0A":
            continue
        encoded, _, encoded_port = fields[1].partition(":")
        if int(encoded_port, 16) != port:
            continue
        raw: bytes = b"".join(
            struct.pack("=I", int(encoded[start : start + 8], 16))
            for start in range(0, len(encoded), 8)
        )
        family: int = socket.AF_INET if len(raw) == 4 else socket.AF_INET6
        addresses.add(socket.inet_ntop(family, raw))
    return frozenset(addresses)


def endpoint_snapshot(
    stack: support.Stack, services: Sequence[str]
) -> dict[str, dict[str, tuple[str, str]]]:
    snapshot: dict[str, dict[str, tuple[str, str]]] = {}
    for service in services:
        networks: dict[str, Any] = stack.inspect(service)["NetworkSettings"]["Networks"]
        snapshot[service] = {
            name.removeprefix(f"{stack.project}_"): (
                str(details["IPAddress"]),
                str(details["MacAddress"]).lower(),
            )
            for name, details in networks.items()
        }
    return snapshot


def documented_endpoints(
    prefix: str, services: Sequence[str]
) -> dict[str, dict[str, tuple[str, str]]]:
    return {
        service: {
            network: (address_of(prefix, suffix), mac_of(network, suffix))
            for network, suffix in ENDPOINTS[service].items()
        }
        for service in services
    }


def inspect_network(stack: support.Stack, network: str) -> dict[str, Any]:
    result: subprocess.CompletedProcess[str] = support.run(
        ["docker", "network", "inspect", f"{stack.project}_{network}"], check=True
    )
    details: dict[str, Any] = json.loads(result.stdout)[0]
    return details


def project_services() -> frozenset[str]:
    result: subprocess.CompletedProcess[str] = support.run(
        [
            "docker",
            "ps",
            "--all",
            "--filter",
            f"label=com.docker.compose.project={PROJECT}",
            "--format",
            '{{.Label "com.docker.compose.service"}}',
        ],
        check=True,
    )
    return frozenset(result.stdout.split())


@cache
def public_target() -> PublicTarget | None:
    for name in PUBLIC_NAMES:
        try:
            candidates: Iterable[str] = {
                str(entry[4][0])
                for entry in socket.getaddrinfo(name, 443, socket.AF_INET, socket.SOCK_STREAM)
            }
        except OSError:
            continue
        for address in sorted(candidates):
            if host_connects(address, 443):
                return PublicTarget(name, address)
    return None


def host_address(destination: str) -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as datagram:
        datagram.connect((destination, 443))
        return str(datagram.getsockname()[0])


def usable_resolver() -> Path | None:
    for candidate in RESOLVER_CANDIDATES:
        try:
            if not candidate.stat().st_mode & stat.S_IROTH:
                continue
            lines: list[str] = candidate.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            fields: list[str] = line.split()
            if len(fields) < 2 or fields[0] != "nameserver":
                continue
            try:
                server: ipaddress.IPv4Address = ipaddress.IPv4Address(fields[1])
            except ValueError:
                continue
            if not server.is_loopback:
                return candidate
    return None
