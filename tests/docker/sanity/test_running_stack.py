from __future__ import annotations

import json
import secrets
import subprocess
import time
import unittest
from collections.abc import Mapping
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any, Final

import support
from sanity import harness

HEALTHY_START_BOUND: Final[float] = 600
RESTART_BOUND: Final[float] = 90
MEBIBYTE: Final[int] = 1024 * 1024
ZERO_CAPABILITIES: Final[str] = "0" * 16
SPARE_PORT: Final[int] = 18999
USERS: Final[dict[str, str]] = {
    "db": "999:999",
    "web": "82:82",
    "website-api": "82:82",
    "llm-api": "10001:10001",
    "aws-emulator": "10001:10001",
}
MEMORY_LIMITS: Final[dict[str, int]] = {
    "db": 768,
    "web": 256,
    "website-api": 256,
    "llm-api": 256,
    "aws-emulator": 256,
}
PROCESS_LIMITS: Final[dict[str, int]] = {
    "db": 1024,
    "web": 512,
    "website-api": 512,
    "llm-api": 512,
    "aws-emulator": 512,
}
TEMPORARY_MOUNTS: Final[dict[str, dict[str, str]]] = {
    "db": {
        "/tmp": "size=128m,mode=1777",
        "/run/mysqld": "size=1m,uid=999,gid=999,mode=0755",
    },
    "web": {"/tmp": "size=64m,mode=1777"},
    "website-api": {"/tmp": "size=64m,mode=1777"},
    "llm-api": {"/tmp": "size=64m,mode=1777"},
    "aws-emulator": {
        "/tmp": "size=64m,mode=1777",
        "/docker-entrypoint-initaws.d": "size=1m,mode=0755",
        "/etc/localstack/init": "size=1m,mode=0755",
    },
}
WRITABLE_PATHS: Final[dict[str, tuple[str, ...]]] = {
    "db": ("/tmp", "/run/mysqld", "/var/lib/mysql"),
    "web": ("/tmp",),
    "website-api": ("/tmp",),
    "llm-api": ("/tmp",),
    "aws-emulator": ("/tmp",),
}
TRY_WRITING: Final[str] = (
    'for path in "$@"; do [ -w "$path" ] || continue; '
    'if [ -d "$path" ]; then probe="$path/.htzt-sanity-probe"; '
    'if (: > "$probe"); then rm -f "$probe"; echo "$path"; fi; '
    'elif (: >> "$path"); then echo "$path"; fi; done 2>/dev/null'
)
LIST_WRITABLE: Final[str] = (
    "find / \\( -path /proc -o -path /sys -o -path /dev \\) -prune -o "
    f"\\( -type d -o -type f \\) -exec sh -c '{TRY_WRITING}' sh {{}} + "
    "2>/dev/null; echo listing-complete"
)
PROCESS_STATUS: Final[str] = (
    "for file in /proc/[0-9]*/status; do echo process; "
    'cat "$file" 2>/dev/null; done'
)
PROCESS_ARGUMENTS: Final[str] = (
    "for file in /proc/[0-9]*/cmdline; do "
    "cat \"$file\" 2>/dev/null | tr '\\000' ' '; echo; done"
)
LISTEN_AND_CHECK: Final[str] = (
    f'$server = stream_socket_server("tcp://127.0.0.1:{SPARE_PORT}"); '
    "if ($server === false) { exit(3); } "
    f'passthru("check-listening {SPARE_PORT}", $status); '
    "$client = @stream_socket_accept($server, 1.0); "
    'echo "status=$status accepted=", $client === false ? "no" : "yes";'
)

stack: harness.CheckoutStack
start: CompletedProcess[str]
start_seconds: float
storage_before_start: list[str]
snapshot: dict[str, dict[str, Any]]


def setUpModule() -> None:
    global stack, start, start_seconds, storage_before_start, snapshot
    stack = harness.CheckoutStack()
    unittest.addModuleCleanup(stack.destroy)
    stack.create_secret()
    stack.down()
    storage_before_start = support.run(
        [
            "docker",
            "volume",
            "ls",
            "--quiet",
            "--filter",
            f"label=com.docker.compose.project={stack.project}",
        ],
        check=True,
    ).stdout.split()
    began: float = time.monotonic()
    start = stack.script(
        "start.sh", "--dev", "--wait-timeout", "600", timeout=HEALTHY_START_BOUND + 60
    )
    start_seconds = time.monotonic() - began
    if start.returncode != 0:
        logs: str = stack.compose("logs", "--no-color", "--tail", "40").stdout
        message: str = (
            f"expected the documented start to exit 0, got {start.returncode}:\n"
            f"{start.stdout[-3000:]}\n{start.stderr[-3000:]}\n{logs[-3000:]}"
        )
        raise AssertionError(message.replace(stack.secret, "<secret>"))
    snapshot = {service: stack.inspect(service) for service in stack.services}


class StackTestCase(unittest.TestCase):
    def output_of(self, service: str, *command: str) -> str:
        result: CompletedProcess[str] = stack.execute(service, *command)
        self.assertEqual(
            result.returncode,
            0,
            f"expected {' '.join(command)} in {service} to exit 0, "
            f"got {result.returncode}: {result.stderr[-2000:]}",
        )
        return result.stdout + result.stderr

    def wait_healthy(self, service: str, timeout: float = RESTART_BOUND) -> None:
        healthy: bool = harness.wait_until(
            lambda: harness.is_healthy_since_start(stack.inspect(service)), timeout
        )
        self.assertTrue(
            healthy,
            f"expected {service} healthy within {timeout} s, "
            f"got state {stack.inspect(service)['State']}",
        )


class DocumentedStartTest(StackTestCase):
    def test_documented_start_from_empty_storage_exits_zero(self) -> None:
        self.assertEqual(storage_before_start, [], "expected no volume before start")
        self.assertEqual(start.returncode, 0)

    def test_documented_start_announces_the_selected_sandbox(self) -> None:
        expected: str = (
            "sandbox: gvisor (runtime runsc)"
            if stack.runtime == "runsc"
            else "sandbox: none (CONTAINER_RUNTIME=runc was set explicitly)"
        )
        self.assertIn(expected, start.stdout.splitlines())

    def test_documented_start_finishes_within_the_bound(self) -> None:
        self.assertLessEqual(start_seconds, HEALTHY_START_BOUND)

    def test_documented_dev_start_creates_exactly_the_five_containers(self) -> None:
        expected: list[str] = sorted(
            f"{stack.project}-{service}-1" for service in support.DEV_SERVICES
        )
        self.assertEqual(harness.project_containers(stack.project), expected)

    def test_every_container_is_healthy_when_the_start_returns(self) -> None:
        for service, details in snapshot.items():
            with self.subTest(service=service):
                self.assertEqual(details["State"]["Status"], "running")
                self.assertEqual(details["State"]["Health"]["Status"], "healthy")

    def test_no_container_restarted_during_the_first_start(self) -> None:
        for service, details in snapshot.items():
            with self.subTest(service=service):
                self.assertEqual(details["RestartCount"], 0)

    def test_first_start_creates_the_database_volume(self) -> None:
        mounted: list[str] = [
            mount["Name"]
            for mount in snapshot["db"]["Mounts"]
            if mount["Destination"] == "/var/lib/mysql"
        ]
        self.assertEqual(mounted, [f"{stack.project}_db-data"])

    def test_idle_containers_say_that_no_application_is_installed(self) -> None:
        for service in ("website-api", "llm-api"):
            with self.subTest(service=service):
                logs: str = stack.compose("logs", "--no-color", service).stdout
                self.assertIn("idle: no application is installed yet", logs)


class SandboxRuntimeTest(StackTestCase):
    def setUp(self) -> None:
        if "runsc" not in support.engine_runtimes():
            self.skipTest("the engine lists no runsc runtime")

    def test_every_container_is_configured_with_runsc(self) -> None:
        for service in stack.services:
            with self.subTest(service=service):
                runtime: str = stack.inspect(service)["HostConfig"]["Runtime"]
                self.assertEqual(runtime, "runsc")

    def test_every_container_runs_on_the_gvisor_kernel(self) -> None:
        for service in stack.services:
            with self.subTest(service=service):
                self.assertIn("gvisor", self.output_of(service, "uname", "-r"))


class WebSoftwareTest(StackTestCase):
    def setUp(self) -> None:
        self.wait_healthy("web")

    def test_nginx_and_php_fpm_master_processes_run(self) -> None:
        arguments: str = self.output_of("web", "sh", "-c", PROCESS_ARGUMENTS)
        self.assertIn("nginx: master process", arguments)
        self.assertIn("php-fpm: master process", arguments)

    def test_nginx_configuration_passes_php_requests_to_php_fpm(self) -> None:
        configuration: str = self.output_of(
            "web", "nginx", "-T", "-e", "/dev/stderr", "-c", "/tmp/nginx.conf"
        )
        block: str = configuration.partition("location ~ \\.php$ {")[2].partition("}")[0]
        directives: list[str] = [line.strip() for line in block.splitlines()]
        self.assertIn("fastcgi_pass unix:/tmp/php-fpm.sock;", directives)
        self.assertIn(
            "fastcgi_param SCRIPT_FILENAME $document_root$fastcgi_script_name;",
            directives,
        )
        self.assertIn("include /etc/nginx/fastcgi_params;", directives)

    def test_php_fpm_listens_on_the_socket_nginx_passes_to(self) -> None:
        configuration: str = self.output_of(
            "web", "php-fpm", "-tt", "--fpm-config", "/etc/web/php-fpm.conf"
        )
        self.assertIn("listen = /tmp/php-fpm.sock", configuration)
        self.output_of("web", "test", "-S", "/tmp/php-fpm.sock")

    def test_nginx_is_the_documented_series(self) -> None:
        self.assertIn("nginx/1.30.", self.output_of("web", "nginx", "-v"))

    def test_php_fpm_loads_mysqli(self) -> None:
        modules: list[str] = self.output_of("web", "php-fpm", "-m").splitlines()
        self.assertIn("mysqli", modules)

    def test_command_line_clients_run(self) -> None:
        for client in ("mariadb", "mysql"):
            with self.subTest(client=client):
                version: str = self.output_of("web", client, "--version")
                self.assertIn("11.8.", version)
                self.assertIn("MariaDB", version)


class ServiceSoftwareTest(StackTestCase):
    def test_php_containers_run_the_pinned_php_with_usable_mysqli(self) -> None:
        probe: str = (
            'echo PHP_VERSION, " ", extension_loaded("mysqli") '
            '&& class_exists("mysqli") ? "mysqli" : "no-mysqli";'
        )
        for service in ("web", "website-api"):
            with self.subTest(service=service):
                output: str = self.output_of(service, "php", "-r", probe)
                self.assertEqual(output, "8.5.13 mysqli")

    def test_llm_api_runs_the_pinned_python_and_aws_sdk(self) -> None:
        probe: str = (
            "import platform, boto3, botocore; "
            "print(platform.python_version(), boto3.__version__, botocore.__version__)"
        )
        output: str = self.output_of("llm-api", "python", "-c", probe)
        self.assertEqual(output.strip(), "3.14.10 1.44.15 1.44.15")

    def test_llm_api_sdk_builds_a_bedrock_runtime_client_without_calling(self) -> None:
        probe: str = (
            "import os, boto3; "
            "client = boto3.client("
            "'bedrock-runtime', region_name=os.environ['AWS_REGION']); "
            "names = client.meta.service_model.operation_names; "
            "print(client.meta.region_name, 'Converse' in names, 'InvokeModel' in names)"
        )
        output: str = self.output_of("llm-api", "python", "-c", probe)
        self.assertEqual(output.strip(), "us-east-1 True True")

    def test_db_main_process_is_the_pinned_mariadb_server(self) -> None:
        arguments: str = self.output_of(
            "db", "sh", "-c", "tr '\\000' ' ' < /proc/1/cmdline"
        )
        self.assertEqual(arguments.split()[0], "mariadbd")
        self.assertIn("12.3.4-MariaDB", self.output_of("db", "mariadbd", "--version"))

    def test_emulator_main_process_is_ministack(self) -> None:
        arguments: str = self.output_of(
            "aws-emulator", "sh", "-c", "tr '\\000' ' ' < /proc/1/cmdline"
        )
        self.assertIn("-m ministack", arguments)


class RunningStateTest(StackTestCase):
    def test_web_and_code_directories_stay_empty_after_the_start(self) -> None:
        for service in stack.services:
            expected: list[str] = ["/srv/app/public"] if service == "web" else []
            with self.subTest(service=service):
                listing: str = self.output_of(
                    service, "find", "/srv/app", "-mindepth", "1"
                )
                self.assertEqual(listing.split(), expected)

    def test_database_init_directory_is_empty(self) -> None:
        listing: str = self.output_of(
            "db", "find", "/docker-entrypoint-initdb.d", "-mindepth", "1"
        )
        self.assertEqual(listing.split(), [])

    def test_db_container_environment_restricts_root_to_local(self) -> None:
        environment: dict[str, str] = dict(
            entry.split("=", 1) for entry in stack.inspect("db")["Config"]["Env"]
        )
        self.assertEqual(environment.get("MARIADB_ROOT_HOST"), "localhost")
        self.assertEqual(
            environment.get("MARIADB_ROOT_PASSWORD_FILE"),
            "/run/secrets/db_root_password",
        )
        forbidden: list[str] = [
            f"{prefix}_{suffix}"
            for prefix in ("MARIADB", "MYSQL")
            for suffix in (
                "DATABASE",
                "USER",
                "PASSWORD",
                "ROOT_PASSWORD",
                "ALLOW_EMPTY_ROOT_PASSWORD",
                "ALLOW_EMPTY_PASSWORD",
                "RANDOM_ROOT_PASSWORD",
            )
        ]
        self.assertEqual(sorted(set(forbidden) & set(environment)), [])


class HealthCheckTest(StackTestCase):
    def test_containers_use_the_designed_process_and_listen_checks(self) -> None:
        for service in stack.services:
            command: str = harness.HEALTH_CHECKS[service][0]
            with self.subTest(service=service):
                check: dict[str, Any] = stack.inspect(service)["Config"]["Healthcheck"]
                self.assertEqual(check["Test"], ["CMD-SHELL", command])

    def test_check_listening_reports_a_listener_without_connecting(self) -> None:
        self.wait_healthy("web")
        output: str = self.output_of("web", "php", "-r", LISTEN_AND_CHECK)
        self.assertEqual(output, "status=0 accepted=no")

    def test_check_listening_fails_for_a_port_nobody_listens_on(self) -> None:
        for service in stack.services:
            with self.subTest(service=service):
                result: CompletedProcess[str] = stack.execute(
                    service, "check-listening", str(SPARE_PORT - 1)
                )
                self.assertEqual(result.returncode, 1, result.stderr)


class IsolationInspectTest(StackTestCase):
    details: dict[str, dict[str, Any]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.details = {service: stack.inspect(service) for service in stack.services}

    def test_container_runs_as_the_designed_non_root_user(self) -> None:
        for service, details in self.details.items():
            with self.subTest(service=service):
                self.assertEqual(details["Config"]["User"], USERS[service])

    def test_root_filesystem_is_read_only(self) -> None:
        for service, details in self.details.items():
            with self.subTest(service=service):
                self.assertIs(details["HostConfig"]["ReadonlyRootfs"], True)

    def test_all_capabilities_are_dropped_and_none_added(self) -> None:
        for service, details in self.details.items():
            with self.subTest(service=service):
                self.assertEqual(details["HostConfig"]["CapDrop"], ["ALL"])
                self.assertFalse(details["HostConfig"]["CapAdd"])

    def test_gaining_privileges_is_forbidden(self) -> None:
        for service, details in self.details.items():
            with self.subTest(service=service):
                self.assertEqual(
                    details["HostConfig"]["SecurityOpt"], ["no-new-privileges:true"]
                )

    def test_memory_cpu_and_process_limits_match_the_design(self) -> None:
        for service, details in self.details.items():
            with self.subTest(service=service):
                host: dict[str, Any] = details["HostConfig"]
                self.assertEqual(host["Memory"], MEMORY_LIMITS[service] * MEBIBYTE)
                self.assertEqual(host["NanoCpus"], 1_000_000_000)
                self.assertEqual(host["PidsLimit"], PROCESS_LIMITS[service])

    def test_container_is_unprivileged_and_shares_no_host_namespace(self) -> None:
        for service, details in self.details.items():
            with self.subTest(service=service):
                host: dict[str, Any] = details["HostConfig"]
                self.assertIs(host["Privileged"], False)
                for key in ("NetworkMode", "PidMode", "IpcMode", "UTSMode", "UsernsMode"):
                    self.assertNotEqual(host[key], "host", key)
                    self.assertFalse(str(host[key]).startswith("container:"), key)
                self.assertNotIn("host", details["NetworkSettings"]["Networks"])
                self.assertFalse(host["Devices"])
                self.assertFalse(host["DeviceCgroupRules"])

    def test_container_restarts_unless_stopped(self) -> None:
        for service, details in self.details.items():
            with self.subTest(service=service):
                policy: str = details["HostConfig"]["RestartPolicy"]["Name"]
                self.assertEqual(policy, "unless-stopped")

    def test_mounts_are_only_the_documented_ones(self) -> None:
        secret: str = str(stack.secrets_directory / "db_root_password")
        resolver: str = str(stack.checkout / "docker/llm-api/resolv.conf")
        expected: dict[str, set[tuple[str, str, str, bool]]] = {
            "db": {
                (
                    "volume",
                    f"{stack.project}_db-data",
                    "/var/lib/mysql",
                    True,
                ),
                ("bind", secret, "/run/secrets/db_root_password", False),
            },
            "web": set(),
            "website-api": set(),
            "llm-api": {("bind", resolver, "/etc/resolv.conf", False)},
            "aws-emulator": set(),
        }
        for service, details in self.details.items():
            with self.subTest(service=service):
                mounts: set[tuple[str, str, str, bool]] = {
                    (
                        mount["Type"],
                        mount["Name"]
                        if mount["Type"] == "volume"
                        else str(Path(mount["Source"]).resolve()),
                        mount["Destination"],
                        mount["RW"],
                    )
                    for mount in details["Mounts"]
                    if mount["Type"] != "tmpfs"
                }
                self.assertEqual(mounts, resolve_binds(expected[service]))

    def test_temporary_mounts_match_the_design(self) -> None:
        for service, details in self.details.items():
            with self.subTest(service=service):
                mounts: Mapping[str, str] = details["HostConfig"]["Tmpfs"]
                self.assertEqual(mounts, TEMPORARY_MOUNTS[service])

    def test_nothing_mounts_an_engine_socket(self) -> None:
        for service, details in self.details.items():
            with self.subTest(service=service):
                mounts: str = json.dumps(
                    [details["Mounts"], details["HostConfig"]["Binds"]]
                )
                self.assertNotRegex(mounts, r"docker\.sock|containerd|podman\.sock")


class EffectivePrivilegeTest(StackTestCase):
    def process_fields(self, service: str) -> list[dict[str, list[str]]]:
        output: str = self.output_of(service, "sh", "-c", PROCESS_STATUS)
        processes: list[dict[str, list[str]]] = []
        for line in output.splitlines():
            if line == "process":
                processes.append({})
                continue
            name, _, value = line.partition(":")
            processes[-1][name] = value.split()
        return [fields for fields in processes if fields]

    def test_no_process_holds_any_capability(self) -> None:
        for service in stack.services:
            with self.subTest(service=service):
                processes: list[dict[str, list[str]]] = self.process_fields(service)
                self.assertTrue(processes, "expected at least one process")
                for fields in processes:
                    for name in ("CapEff", "CapPrm", "CapBnd"):
                        self.assertEqual(
                            fields[name], [ZERO_CAPABILITIES], f"{name} {fields['Name']}"
                        )

    def test_every_process_runs_as_the_designed_user(self) -> None:
        for service in stack.services:
            user, group = USERS[service].split(":")
            with self.subTest(service=service):
                for fields in self.process_fields(service):
                    self.assertEqual(fields["Uid"], [user] * 4, fields["Name"])
                    self.assertEqual(fields["Gid"], [group] * 4, fields["Name"])

    def test_only_the_named_paths_are_writable(self) -> None:
        for service in stack.services:
            allowed: tuple[str, ...] = WRITABLE_PATHS[service]
            with self.subTest(service=service):
                result: CompletedProcess[str] = stack.execute(
                    service, "sh", "-c", LIST_WRITABLE, timeout=180
                )
                lines: list[str] = result.stdout.splitlines()
                self.assertEqual(lines[-1:], ["listing-complete"], result.stderr)
                writable: list[str] = lines[:-1]
                self.assertEqual(sorted(set(allowed) - set(writable)), [])
                unexpected: list[str] = [
                    path
                    for path in writable
                    if not any(
                        path == root or path.startswith(f"{root}/") for root in allowed
                    )
                ]
                self.assertEqual(unexpected[:20], [])

    def test_creating_a_file_on_the_root_filesystem_fails_as_read_only(self) -> None:
        for service in stack.services:
            with self.subTest(service=service):
                result: CompletedProcess[str] = stack.execute(
                    service, "sh", "-c", ": > /var/tmp/htzt-sanity-probe"
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Read-only file system", result.stderr)


class RuntimeSecretTest(StackTestCase):
    def assert_absent(self, sources: list[tuple[str, str]]) -> None:
        self.assertTrue(all(text for _, text in sources), "expected text to search")
        leaks: list[str] = harness.leaking_sources(stack.secret, sources)
        self.assertEqual(leaks, [], "the generated secret was found in these sources")

    def test_secret_is_mounted_into_db_so_the_search_value_is_live(self) -> None:
        mounted: CompletedProcess[str] = stack.execute(
            "db", "cat", "/run/secrets/db_root_password"
        )
        self.assertEqual(mounted.returncode, 0, mounted.stderr)
        self.assertTrue(mounted.stdout == stack.secret, "mounted secret differs")

    def test_start_output_does_not_contain_the_secret(self) -> None:
        self.assert_absent(
            [("start.sh output", start.stdout + start.stderr)],
        )

    def test_container_logs_do_not_contain_the_secret(self) -> None:
        sources: list[tuple[str, str]] = []
        for service in stack.services:
            result: CompletedProcess[str] = support.run(
                ["docker", "logs", stack.container_id(service)]
            )
            self.assertEqual(result.returncode, 0, f"expected logs of {service}")
            sources.append((f"logs of {service}", result.stdout + result.stderr))
        self.assert_absent(sources)

    def test_inspect_output_does_not_contain_the_secret(self) -> None:
        names: dict[str, str] = harness.image_names(stack)
        sources: list[tuple[str, str]] = []
        for service in stack.services:
            container: str = json.dumps(stack.inspect(service))
            sources.append((f"inspect of container {service}", container))
            image: str = support.run(
                ["docker", "image", "inspect", names[service]], check=True
            ).stdout
            sources.append((f"inspect of image {service}", image))
        for kind in ("network", "volume"):
            identifiers: list[str] = support.run(
                [
                    "docker",
                    kind,
                    "ls",
                    "--quiet",
                    "--filter",
                    f"label=com.docker.compose.project={stack.project}",
                ],
                check=True,
            ).stdout.split()
            details: str = support.run(
                ["docker", kind, "inspect", *identifiers], check=True
            ).stdout
            sources.append((f"inspect of {kind}s", details))
        rendered: str = stack.compose("config", check=True).stdout
        sources.append(("rendered Compose configuration", rendered))
        self.assert_absent(sources)

    def test_process_arguments_do_not_contain_the_secret(self) -> None:
        sources: list[tuple[str, str]] = [
            (
                f"process arguments in {service}",
                self.output_of(service, "sh", "-c", PROCESS_ARGUMENTS),
            )
            for service in stack.services
        ]
        self.assert_absent(sources)

    def test_checkout_holds_the_secret_only_in_the_secret_file(self) -> None:
        secret_file: Path = stack.secrets_directory / "db_root_password"
        sources: list[tuple[str, str]] = [
            (str(path.relative_to(stack.checkout)), path.read_text("latin-1"))
            for path in stack.checkout.rglob("*")
            if path.is_file() and path != secret_file
        ]
        self.assertEqual(harness.leaking_sources(stack.secret, sources), [])

    def test_repository_ignores_the_default_secret_file(self) -> None:
        result: CompletedProcess[str] = support.run(
            ["git", "check-ignore", "--quiet", "--no-index", "secrets/db_root_password"]
        )
        self.assertEqual(result.returncode, 0, "expected Git to ignore the secret")


class PersistenceTest(StackTestCase):
    marker: str = "/var/lib/mysql/htzt-sanity-marker"

    def setUp(self) -> None:
        self.wait_healthy("db")
        self.token: str = secrets.token_hex(16)
        self.output_of("db", "sh", "-c", f"printf %s {self.token} > {self.marker}")
        self.addCleanup(lambda: stack.execute("db", "rm", "-f", self.marker))
        self.previous: str = stack.container_id("db")

    def assert_recreated_with_marker(self) -> None:
        self.assertNotEqual(stack.container_id("db"), self.previous)
        self.assertEqual(self.output_of("db", "cat", self.marker), self.token)
        self.wait_healthy("db")

    def test_file_in_db_storage_survives_forced_recreation(self) -> None:
        result: CompletedProcess[str] = stack.compose(
            "up", "--detach", "--force-recreate", "--wait", "--wait-timeout", "180", "db",
            timeout=240,
        )
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])
        self.assert_recreated_with_marker()

    def test_file_in_db_storage_survives_a_second_documented_start(self) -> None:
        result: CompletedProcess[str] = stack.script(
            "start.sh", "--dev", "--wait-timeout", "600", timeout=660
        )
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])
        self.assert_recreated_with_marker()
        for service in stack.services:
            self.wait_healthy(service)


class CrashRestartTest(StackTestCase):
    def kill_and_await_recovery(self, service: str, command: str) -> list[str]:
        for dependency in stack.services:
            self.wait_healthy(dependency)
        identifier: str = stack.container_id(service)
        restarts: int = stack.inspect(service)["RestartCount"]
        watcher: subprocess.Popen[str] = subprocess.Popen(
            [
                "docker",
                "events",
                "--since",
                f"{time.time() - 1:.3f}",
                "--filter",
                f"container={identifier}",
                "--filter",
                "event=die",
                "--format",
                '{{index .Actor.Attributes "exitCode"}}',
            ],
            env=support.clean_environment(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        self.addCleanup(watcher.communicate)
        self.addCleanup(watcher.kill)
        began: float = time.monotonic()
        stack.execute(service, "sh", "-c", command)

        def recovered() -> bool:
            details: dict[str, Any] = stack.inspect(service)
            return details["RestartCount"] > restarts and (
                harness.is_healthy_since_start(details)
            )

        healthy: bool = harness.wait_until(recovered, RESTART_BOUND)
        elapsed: float = time.monotonic() - began
        details: dict[str, Any] = stack.inspect(service)
        self.assertTrue(
            healthy,
            f"expected {service} to restart and be healthy within {RESTART_BOUND} s, "
            f"restarts {restarts} -> {details['RestartCount']}, "
            f"state {details['State']}",
        )
        self.assertLessEqual(elapsed, RESTART_BOUND)
        self.assertEqual(stack.container_id(service), identifier)
        time.sleep(1)
        watcher.terminate()
        events: str = watcher.communicate(timeout=30)[0]
        return events.split()

    def test_db_recovers_after_its_main_process_is_terminated(self) -> None:
        exits: list[str] = self.kill_and_await_recovery("db", "kill -TERM 1")
        self.assertEqual(len(exits), 1, exits)

    def test_emulator_recovers_after_its_main_process_is_terminated(self) -> None:
        exits: list[str] = self.kill_and_await_recovery("aws-emulator", "kill -TERM 1")
        self.assertEqual(len(exits), 1, exits)

    def test_web_recovers_with_status_one_after_nginx_is_killed(self) -> None:
        exits: list[str] = self.kill_and_await_recovery(
            "web", 'kill -KILL "$(cat /tmp/nginx.pid)"'
        )
        self.assertEqual(exits, ["1"])
        self.assertIn(
            "web: a server process exited (status ",
            stack.compose("logs", "--no-color", "web").stdout,
        )

    def test_web_recovers_with_status_one_after_php_fpm_is_killed(self) -> None:
        exits: list[str] = self.kill_and_await_recovery(
            "web", 'kill -KILL "$(cat /tmp/php-fpm.pid)"'
        )
        self.assertEqual(exits, ["1"])

    def test_website_api_recovers_after_its_idle_process_is_killed(self) -> None:
        exits: list[str] = self.kill_and_await_recovery(
            "website-api", 'kill -KILL "$(cat /tmp/idle.pid)"'
        )
        self.assertEqual(exits, ["1"])

    def test_llm_api_recovers_after_its_idle_process_is_killed(self) -> None:
        exits: list[str] = self.kill_and_await_recovery(
            "llm-api", 'kill -KILL "$(cat /tmp/idle.pid)"'
        )
        self.assertEqual(exits, ["1"])


def resolve_binds(
    mounts: set[tuple[str, str, str, bool]],
) -> set[tuple[str, str, str, bool]]:
    return {
        (kind, str(Path(source).resolve()) if kind == "bind" else source, target, writable)
        for kind, source, target, writable in mounts
    }
