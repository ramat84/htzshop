from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, ClassVar, Final

import support
from syntax import helpers

PREFIX: Final[str] = helpers.DEFAULT_PREFIX
HOSTS: Final[Mapping[str, int]] = {
    "web": 10, "llm-api": 11, "website-api": 12, "db": 13, "aws-emulator": 14,
}
NETWORKS: Final[Mapping[str, tuple[int, tuple[str, ...]]]] = {
    "edge": (1, ("web",)),
    "web_llm": (2, ("web", "llm-api")),
    "web_api": (3, ("web", "website-api")),
    "web_db": (4, ("web", "db")),
    "llm_api": (5, ("llm-api", "website-api")),
    "api_db": (6, ("website-api", "db")),
    "llm_upstream": (7, ("llm-api", "aws-emulator")),
}
ISOLATED: Final[tuple[str, ...]] = ("web_llm", "web_api", "web_db", "llm_api", "api_db")
GATEWAY_OPTION: Final[str] = "com.docker.network.bridge.gateway_mode_ipv4"
USERS: Final[Mapping[str, str]] = {
    "db": "999:999", "web": "82:82", "website-api": "82:82",
    "llm-api": "10001:10001", "aws-emulator": "10001:10001",
}
SMALL_TMP: Final[str] = "/tmp:size=64m,mode=1777"
TMPFS: Final[Mapping[str, tuple[str, ...]]] = {
    "db": ("/tmp:size=128m,mode=1777", "/run/mysqld:size=1m,uid=999,gid=999,mode=0755"),
    "web": (SMALL_TMP,),
    "website-api": (SMALL_TMP,),
    "llm-api": (SMALL_TMP,),
    "aws-emulator": (
        SMALL_TMP,
        "/docker-entrypoint-initaws.d:size=1m,mode=0755",
        "/etc/localstack/init:size=1m,mode=0755",
    ),
}
LIMITS: Final[Mapping[str, tuple[int, float, int]]] = {
    "db": (768, 1.0, 1024),
    "web": (256, 1.0, 512),
    "website-api": (256, 1.0, 512),
    "llm-api": (256, 1.0, 512),
    "aws-emulator": (256, 1.0, 512),
}
DEPENDENCIES: Final[Mapping[str, tuple[str, ...]]] = {
    "db": (),
    "website-api": ("db",),
    "llm-api": ("website-api",),
    "web": ("db", "llm-api", "website-api"),
    "aws-emulator": (),
}
FORBIDDEN_DATABASE_SETTINGS: Final[tuple[str, ...]] = (
    "MARIADB_DATABASE", "MARIADB_USER", "MARIADB_PASSWORD",
    "MARIADB_ALLOW_EMPTY_ROOT_PASSWORD", "MARIADB_RANDOM_ROOT_PASSWORD",
    "MARIADB_ROOT_PASSWORD",
)
FORBIDDEN_SERVICE_KEYS: Final[tuple[str, ...]] = (
    "privileged", "network_mode", "cap_add", "devices", "device_cgroup_rules", "pid", "ipc",
    "uts", "userns_mode", "cgroup", "cgroup_parent", "group_add", "volumes_from", "sysctls",
    "container_name", "healthcheck", "env_file",
)
HOST_CREDENTIALS: Final[Mapping[str, str]] = {
    "AWS_ACCESS_KEY_ID": "sentinel-access-key",
    "AWS_SECRET_ACCESS_KEY": "sentinel-secret-key",
    "AWS_SESSION_TOKEN": "sentinel-session-token",
    "AWS_PROFILE": "sentinel-profile",
    "AWS_ENDPOINT_URL": "http://sentinel-endpoint.invalid",
    "AWS_ENDPOINT_URL_BEDROCK_RUNTIME": "http://sentinel-bedrock.invalid",
}


def address(network: str, service: str, prefix: str = PREFIX) -> str:
    return f"{prefix}.{NETWORKS[network][0]}.{HOSTS[service]}"


def host_entries(dev: bool, prefix: str = PREFIX) -> dict[str, dict[str, str]]:
    llm_entries: dict[str, str] = {"website-api": address("llm_api", "website-api", prefix)}
    if dev:
        llm_entries["aws-emulator"] = address("llm_upstream", "aws-emulator", prefix)
    entries: dict[str, dict[str, str]] = {
        "web": {
            "llm-api": address("web_llm", "llm-api", prefix),
            "website-api": address("web_api", "website-api", prefix),
            "db": address("web_db", "db", prefix),
        },
        "llm-api": llm_entries,
        "website-api": {"db": address("api_db", "db", prefix)},
        "db": {},
    }
    if dev:
        entries["aws-emulator"] = {}
    return entries


def expected_services(dev: bool) -> tuple[str, ...]:
    return support.DEV_SERVICES if dev else support.SERVICES


class RenderedModes(unittest.TestCase):
    configurations: ClassVar[dict[bool, dict[str, Any]]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.configurations = {dev: helpers.rendered(dev=dev) for dev in (False, True)}

    def services(self, dev: bool) -> dict[str, dict[str, Any]]:
        services: dict[str, dict[str, Any]] = self.configurations[dev]["services"]
        return services

    def each_service(self) -> list[tuple[bool, str, dict[str, Any]]]:
        return [
            (dev, name, self.services(dev)[name])
            for dev in (False, True)
            for name in expected_services(dev)
        ]


class ServiceSetTest(RenderedModes):
    def test_without_dev_exactly_the_four_services_are_rendered(self) -> None:
        self.assertEqual(set(support.SERVICES), set(self.services(False)))

    def test_with_dev_exactly_the_five_services_are_rendered(self) -> None:
        self.assertEqual(set(support.DEV_SERVICES), set(self.services(True)))

    def test_project_name_is_htzshop_and_can_be_overridden(self) -> None:
        overridden: dict[str, Any] = helpers.rendered(
            dev=True, settings={"COMPOSE_PROJECT_NAME": helpers.PROJECT}
        )
        self.assertEqual("htzshop", self.configurations[True]["name"])
        self.assertEqual(helpers.PROJECT, overridden["name"])

    def test_each_service_builds_its_own_target_into_its_local_image(self) -> None:
        dev: bool
        name: str
        service: dict[str, Any]
        for dev, name, service in self.each_service():
            with self.subTest(dev=dev, service=name):
                build: dict[str, Any] = service["build"]
                self.assertEqual(f"htzshop/{name}:local", service["image"])
                self.assertEqual(name, build["target"])
                self.assertEqual(helpers.REPOSITORY, Path(build["context"]))
                self.assertEqual("Dockerfile", build["dockerfile"])
                self.assertNotIn("args", build)

    def test_no_service_overrides_the_image_command_or_entrypoint(self) -> None:
        dev: bool
        name: str
        service: dict[str, Any]
        for dev, name, service in self.each_service():
            with self.subTest(dev=dev, service=name):
                self.assertIsNone(service.get("command"))
                self.assertIsNone(service.get("entrypoint"))


class WithoutDevTest(RenderedModes):
    def assert_no_dev_trace(self, configuration: Mapping[str, Any]) -> None:
        text: str = json.dumps(configuration).replace(str(helpers.REPOSITORY), "<repository>")
        marker: str
        for marker in ("emulator", "ACCESS_KEY", "SECRET_ACCESS", "ENDPOINT", "SESSION_TOKEN"):
            with self.subTest(marker=marker):
                self.assertNotIn(
                    marker, text, f"expected no '{marker}' in the configuration without dev"
                )

    def test_without_dev_there_is_no_emulator_endpoint_or_static_credential(self) -> None:
        self.assert_no_dev_trace(self.configurations[False])

    def test_without_dev_host_aws_variables_are_not_passed_through(self) -> None:
        configuration: dict[str, Any] = helpers.rendered(dev=False, settings=HOST_CREDENTIALS)
        self.assert_no_dev_trace(configuration)
        self.assertNotIn("sentinel", json.dumps(configuration))

    def test_without_dev_env_file_aws_variables_are_not_passed_through(self) -> None:
        configuration: dict[str, Any] = helpers.rendered(
            dev=False,
            env_file_lines=[f"{name}={value}" for name, value in HOST_CREDENTIALS.items()],
        )
        self.assert_no_dev_trace(configuration)
        self.assertNotIn("sentinel", json.dumps(configuration))

    def test_without_dev_llm_api_receives_only_region_model_and_listen_address(self) -> None:
        self.assertEqual(
            {**helpers.NON_DEV_SETTINGS, "LISTEN_ADDRESSES": address("web_llm", "llm-api")},
            self.services(False)["llm-api"]["environment"],
        )

    def test_without_dev_region_and_model_can_come_from_an_env_file(self) -> None:
        result: subprocess.CompletedProcess[str] = helpers.compose_config(
            dev=False,
            env_file_lines=["AWS_REGION=ap-south-1", "BEDROCK_MODEL_ID=file.model-v2:0"],
        )
        self.assertEqual(0, result.returncode, result.stderr)
        settings: dict[str, str] = json.loads(result.stdout)["services"]["llm-api"]["environment"]
        self.assertEqual(
            ("ap-south-1", "file.model-v2:0"),
            (settings["AWS_REGION"], settings["BEDROCK_MODEL_ID"]),
        )

    def test_without_dev_llm_api_has_an_outbound_path(self) -> None:
        upstream: dict[str, Any] = self.configurations[False]["networks"]["llm_upstream"]
        endpoint: dict[str, Any] = self.services(False)["llm-api"]["networks"]["llm_upstream"]
        self.assertFalse(upstream.get("internal", False))
        self.assertEqual("nat", upstream["driver_opts"][GATEWAY_OPTION])
        self.assertEqual(1, endpoint["gw_priority"])

    def test_dev_profile_alone_does_not_pass_the_emulator_dev_check(self) -> None:
        variants: dict[str, dict[str, Any]] = {
            "--profile dev": helpers.rendered(dev=False, global_options=["--profile", "dev"]),
            "COMPOSE_PROFILES=dev": helpers.rendered(
                dev=False, settings={"COMPOSE_PROFILES": "dev"}
            ),
        }
        label: str
        configuration: dict[str, Any]
        for label, configuration in variants.items():
            with self.subTest(variant=label):
                check: str = configuration["services"]["aws-emulator"]["environment"][
                    "DEV_MODE_CHECK"
                ]
                self.assertNotEqual("dev/true", check)


class DevModeTest(RenderedModes):
    def expected_llm_environment(self, region: str, model: str) -> dict[str, str]:
        return {
            "AWS_REGION": region,
            "BEDROCK_MODEL_ID": model,
            "AWS_ENDPOINT_URL_BEDROCK_RUNTIME": "http://aws-emulator:4566",
            "AWS_ACCESS_KEY_ID": "test",
            "AWS_SECRET_ACCESS_KEY": "test",
            "AWS_EC2_METADATA_DISABLED": "true",
            "LISTEN_ADDRESSES": address("web_llm", "llm-api"),
        }

    def test_dev_llm_api_receives_defaults_endpoint_and_dummy_credentials(self) -> None:
        self.assertEqual(
            self.expected_llm_environment("us-east-1", "amazon.nova-lite-v1:0"),
            self.services(True)["llm-api"]["environment"],
        )

    def test_dev_region_and_model_can_be_overridden(self) -> None:
        configuration: dict[str, Any] = helpers.rendered(
            dev=True, settings=helpers.NON_DEV_SETTINGS
        )
        self.assertEqual(
            self.expected_llm_environment(
                helpers.NON_DEV_SETTINGS["AWS_REGION"],
                helpers.NON_DEV_SETTINGS["BEDROCK_MODEL_ID"],
            ),
            configuration["services"]["llm-api"]["environment"],
        )

    def test_dev_empty_region_and_model_fall_back_to_the_defaults(self) -> None:
        configuration: dict[str, Any] = helpers.rendered(
            dev=True, settings={"AWS_REGION": "", "BEDROCK_MODEL_ID": ""}
        )
        self.assertEqual(
            self.expected_llm_environment("us-east-1", "amazon.nova-lite-v1:0"),
            configuration["services"]["llm-api"]["environment"],
        )

    def test_dev_keeps_dummy_credentials_when_the_host_has_real_looking_ones(self) -> None:
        configuration: dict[str, Any] = helpers.rendered(dev=True, settings=HOST_CREDENTIALS)
        self.assertNotIn("sentinel", json.dumps(configuration))

    def test_dev_upstream_network_has_no_way_out(self) -> None:
        upstream: dict[str, Any] = self.configurations[True]["networks"]["llm_upstream"]
        self.assertIs(True, upstream["internal"])
        self.assertEqual("isolated", upstream["driver_opts"][GATEWAY_OPTION])

    def test_dev_emulator_receives_exactly_its_designed_environment(self) -> None:
        self.assertEqual(
            {
                "SERVICES": "bedrock-runtime",
                "IOT_MTLS_ENABLED": "0",
                "DEV_MODE_CHECK": "dev/true",
            },
            self.services(True)["aws-emulator"]["environment"],
        )

    def test_dev_emulator_has_no_secret_volume_or_published_port(self) -> None:
        emulator: dict[str, Any] = self.services(True)["aws-emulator"]
        key: str
        for key in ("secrets", "volumes", "ports"):
            with self.subTest(key=key):
                self.assertNotIn(key, emulator)


class RequiredSettingTest(unittest.TestCase):
    def test_without_dev_a_missing_or_empty_setting_fails_naming_it(self) -> None:
        name: str
        for name in helpers.NON_DEV_SETTINGS:
            others: dict[str, str] = {
                key: value for key, value in helpers.NON_DEV_SETTINGS.items() if key != name
            }
            case: str
            settings: dict[str, str]
            for case, settings in (("unset", others), ("empty", {**others, name: ""})):
                with self.subTest(setting=name, case=case):
                    result: subprocess.CompletedProcess[str] = helpers.compose_config(
                        dev=False, settings=settings
                    )
                    self.assertNotEqual(0, result.returncode, "expected the start to fail")
                    self.assertIn(name, result.stderr)

    def test_dev_renders_without_any_setting(self) -> None:
        result: subprocess.CompletedProcess[str] = helpers.compose_config(dev=True)
        self.assertEqual((0, ""), (result.returncode, result.stderr))

    def test_compose_file_uses_no_required_variable_syntax(self) -> None:
        self.assertEqual(
            [],
            re.findall(r"\$\{\w+:?\?[^}]*\}", helpers.read("docker-compose.yml")),
            "expected no ':?' in the Compose file, it would also break dev",
        )


class MissingBindSourceTest(unittest.TestCase):
    directory: Path

    def setUp(self) -> None:
        self.directory = Path(tempfile.mkdtemp(prefix=f"{helpers.PROJECT}-missing-"))
        self.addCleanup(shutil.rmtree, self.directory, True)
        self.addCleanup(self.compose, "down", "--volumes", "--remove-orphans")

    def compose(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        override: Path = self.directory / "override.yml"
        base: str = helpers.pinned_bases()["MARIADB_IMAGE"]
        override.write_text(
            "services:\n"
            + "".join(
                f"  {service}:\n    image: {base}\n    build: !reset null\n"
                for service in ("db", "llm-api")
            ),
            encoding="utf-8",
        )
        settings: dict[str, str] = {
            "COMPOSE_PROJECT_NAME": helpers.PROJECT,
            "SUBNET_PREFIX": helpers.SUBNET_PREFIX,
            "WEB_PORT": helpers.WEB_PORT,
            "SECRETS_DIR": str(self.directory / "secrets"),
            "CONTAINER_RUNTIME": support.default_test_runtime(),
            "LLM_API_RESOLV_CONF": str(self.directory / "absent-resolv.conf"),
        }
        return support.run(
            [
                "docker", "compose", "--file", "docker-compose.yml", "--file", str(override),
                "--env-file", support.DEV_ENV_FILE, *arguments,
            ],
            environment=helpers.environment(settings),
            timeout=300,
        )

    def assert_creation_refused(self, service: str, named: str) -> None:
        result: subprocess.CompletedProcess[str] = self.compose(
            "up", "--no-start", "--no-deps", service
        )
        self.assertNotEqual(0, result.returncode, "expected plain Compose to refuse")
        self.assertIn(named, result.stdout + result.stderr)
        listed: subprocess.CompletedProcess[str] = self.compose(
            "ps", "--all", "--quiet", service
        )
        self.assertEqual("", listed.stdout.strip(), "expected no container to be created")

    def test_missing_secret_file_with_plain_compose_fails_naming_it(self) -> None:
        self.assert_creation_refused("db", "db_root_password")
        self.assertFalse((self.directory / "secrets").exists())

    def test_wrong_resolver_path_fails_and_creates_no_directory(self) -> None:
        self.assert_creation_refused("llm-api", "absent-resolv.conf")
        self.assertFalse((self.directory / "absent-resolv.conf").exists())


class RuntimeTest(RenderedModes):
    def assert_runtimes(self, settings: Mapping[str, str], expected: str) -> None:
        dev: bool
        for dev in (False, True):
            configuration: dict[str, Any] = helpers.rendered(dev=dev, settings=settings)
            with self.subTest(dev=dev):
                self.assertEqual(
                    {name: expected for name in expected_services(dev)},
                    {
                        name: service.get("runtime")
                        for name, service in configuration["services"].items()
                    },
                )

    def test_default_runtime_of_every_service_is_runsc(self) -> None:
        self.assert_runtimes({}, "runsc")

    def test_empty_runtime_setting_still_renders_runsc(self) -> None:
        self.assert_runtimes({"CONTAINER_RUNTIME": ""}, "runsc")

    def test_explicit_runc_setting_applies_to_every_service(self) -> None:
        self.assert_runtimes({"CONTAINER_RUNTIME": "runc"}, "runc")


class HardeningTest(RenderedModes):
    def test_each_service_has_the_hardening_keys(self) -> None:
        dev: bool
        name: str
        service: dict[str, Any]
        for dev, name, service in self.each_service():
            with self.subTest(dev=dev, service=name):
                self.assertIs(True, service["read_only"])
                self.assertEqual(["ALL"], service["cap_drop"])
                self.assertEqual(["no-new-privileges:true"], service["security_opt"])
                self.assertEqual("unless-stopped", service["restart"])

    def test_no_service_uses_a_privileged_or_host_key(self) -> None:
        dev: bool
        name: str
        service: dict[str, Any]
        for dev, name, service in self.each_service():
            with self.subTest(dev=dev, service=name):
                self.assertEqual(
                    [], [key for key in FORBIDDEN_SERVICE_KEYS if service.get(key)]
                )

    def test_no_service_mounts_the_docker_socket(self) -> None:
        dev: bool
        for dev in (False, True):
            with self.subTest(dev=dev):
                self.assertNotIn("docker.sock", json.dumps(self.configurations[dev]))

    def test_each_service_runs_as_its_designed_non_root_user(self) -> None:
        dev: bool
        name: str
        service: dict[str, Any]
        for dev, name, service in self.each_service():
            with self.subTest(dev=dev, service=name):
                self.assertEqual(USERS[name], service["user"])

    def test_each_service_has_its_designed_limits(self) -> None:
        dev: bool
        name: str
        service: dict[str, Any]
        for dev, name, service in self.each_service():
            with self.subTest(dev=dev, service=name):
                memory: int
                cpus: float
                processes: int
                memory, cpus, processes = LIMITS[name]
                self.assertEqual(
                    (memory * 1024 * 1024, cpus, processes),
                    (int(service["mem_limit"]), float(service["cpus"]), service["pids_limit"]),
                )

    def test_each_service_has_exactly_its_designed_tmpfs_paths(self) -> None:
        dev: bool
        name: str
        service: dict[str, Any]
        for dev, name, service in self.each_service():
            with self.subTest(dev=dev, service=name):
                self.assertEqual(list(TMPFS[name]), service["tmpfs"])

    def test_only_db_has_a_writable_volume_and_only_llm_api_a_bind_mount(self) -> None:
        dev: bool
        name: str
        service: dict[str, Any]
        for dev, name, service in self.each_service():
            with self.subTest(dev=dev, service=name):
                mounts: list[tuple[str, str, bool]] = [
                    (mount["type"], mount["target"], mount.get("read_only", False))
                    for mount in service.get("volumes", [])
                ]
                expected: dict[str, list[tuple[str, str, bool]]] = {
                    "db": [("volume", "/var/lib/mysql", False)],
                    "llm-api": [("bind", "/etc/resolv.conf", True)],
                }
                self.assertEqual(expected.get(name, []), mounts)

    def test_db_data_volume_is_the_only_named_volume(self) -> None:
        dev: bool
        for dev in (False, True):
            with self.subTest(dev=dev):
                self.assertEqual(["db-data"], list(self.configurations[dev]["volumes"]))
                self.assertEqual(
                    "db-data", self.services(dev)["db"]["volumes"][0]["source"]
                )

    def test_each_service_waits_for_healthy_dependencies(self) -> None:
        dev: bool
        name: str
        service: dict[str, Any]
        for dev, name, service in self.each_service():
            with self.subTest(dev=dev, service=name):
                expected: set[str] = set(DEPENDENCIES[name])
                if dev and name == "llm-api":
                    expected.add("aws-emulator")
                actual: dict[str, Any] = service.get("depends_on", {})
                self.assertEqual(expected, set(actual))
                self.assertEqual(
                    {"service_healthy"} if expected else set(),
                    {entry["condition"] for entry in actual.values()},
                )


class DatabaseAndSecretTest(RenderedModes):
    def test_db_environment_keeps_root_local_and_sets_no_database_or_user(self) -> None:
        dev: bool
        for dev in (False, True):
            with self.subTest(dev=dev):
                settings: dict[str, str] = self.services(dev)["db"]["environment"]
                self.assertEqual(
                    {
                        "MARIADB_ROOT_PASSWORD_FILE": "/run/secrets/db_root_password",
                        "MARIADB_ROOT_HOST": "localhost",
                    },
                    settings,
                )
                self.assertEqual(
                    [], [name for name in FORBIDDEN_DATABASE_SETTINGS if name in settings]
                )

    def test_only_db_receives_the_root_secret(self) -> None:
        dev: bool
        name: str
        service: dict[str, Any]
        for dev, name, service in self.each_service():
            with self.subTest(dev=dev, service=name):
                sources: list[str] = [entry["source"] for entry in service.get("secrets", [])]
                self.assertEqual(["db_root_password"] if name == "db" else [], sources)

    def test_secret_comes_from_the_repository_secrets_directory_by_default(self) -> None:
        self.assertEqual(
            helpers.REPOSITORY / "secrets" / "db_root_password",
            Path(self.configurations[True]["secrets"]["db_root_password"]["file"]),
        )

    def test_secret_directory_setting_relocates_the_secret_file(self) -> None:
        with tempfile.TemporaryDirectory(prefix=f"{helpers.PROJECT}-secret-") as directory:
            configuration: dict[str, Any] = helpers.rendered(
                dev=True, settings={"SECRETS_DIR": directory}
            )
        self.assertEqual(
            f"{directory}/db_root_password",
            configuration["secrets"]["db_root_password"]["file"],
        )

    def test_nothing_is_mounted_into_the_database_init_directory(self) -> None:
        dev: bool
        for dev in (False, True):
            with self.subTest(dev=dev):
                self.assertNotIn("initdb", json.dumps(self.configurations[dev]))


class PublishedPortTest(RenderedModes):
    def test_compose_file_has_exactly_one_ports_key(self) -> None:
        self.assertEqual(
            1,
            len(re.findall(r"(?m)(?:^\s*|[{,]\s*)ports\s*:", helpers.read("docker-compose.yml"))),
        )

    def test_only_web_publishes_a_port_on_loopback_by_default(self) -> None:
        dev: bool
        for dev in (False, True):
            with self.subTest(dev=dev):
                published: dict[str, list[tuple[str, str, int, str]]] = {
                    name: [
                        (port["host_ip"], port["published"], port["target"], port["protocol"])
                        for port in service["ports"]
                    ]
                    for name, service in self.services(dev).items()
                    if "ports" in service
                }
                self.assertEqual({"web": [("127.0.0.1", "8080", 8080, "tcp")]}, published)

    def test_bind_address_and_port_settings_change_the_published_port(self) -> None:
        configuration: dict[str, Any] = helpers.rendered(
            dev=True,
            settings={"WEB_BIND_ADDRESS": "127.0.0.2", "WEB_PORT": helpers.WEB_PORT},
        )
        port: dict[str, Any] = configuration["services"]["web"]["ports"][0]
        self.assertEqual(
            ("127.0.0.2", helpers.WEB_PORT, 8080),
            (port["host_ip"], port["published"], port["target"]),
        )

    def test_empty_bind_address_and_port_keep_the_loopback_default(self) -> None:
        configuration: dict[str, Any] = helpers.rendered(
            dev=True, settings={"WEB_BIND_ADDRESS": "", "WEB_PORT": ""}
        )
        port: dict[str, Any] = configuration["services"]["web"]["ports"][0]
        self.assertEqual(("127.0.0.1", "8080"), (port["host_ip"], port["published"]))


class NetworkTest(RenderedModes):
    def assert_addresses(self, configuration: Mapping[str, Any], dev: bool, prefix: str) -> None:
        services: dict[str, dict[str, Any]] = configuration["services"]
        network: str
        octet: int
        members: tuple[str, ...]
        for network, (octet, members) in NETWORKS.items():
            subnets: list[str] = [
                entry["subnet"] for entry in configuration["networks"][network]["ipam"]["config"]
            ]
            with self.subTest(dev=dev, network=network):
                self.assertEqual([f"{prefix}.{octet}.0/24"], subnets)
                present: tuple[str, ...] = tuple(
                    member for member in members if member in expected_services(dev)
                )
                self.assertEqual(
                    {
                        member: (
                            address(network, member, prefix),
                            f"02:00:00:00:{octet:02d}:{HOSTS[member]:02d}",
                        )
                        for member in present
                    },
                    {
                        name: (
                            service["networks"][network].get("ipv4_address"),
                            service["networks"][network].get("mac_address"),
                        )
                        for name, service in services.items()
                        if network in service["networks"]
                    },
                )

    def test_each_mode_renders_exactly_the_designed_networks(self) -> None:
        dev: bool
        for dev in (False, True):
            with self.subTest(dev=dev):
                self.assertEqual(set(NETWORKS), set(self.configurations[dev]["networks"]))

    def test_each_endpoint_has_its_designed_fixed_address_and_mac(self) -> None:
        dev: bool
        for dev in (False, True):
            self.assert_addresses(self.configurations[dev], dev, PREFIX)

    def test_one_range_setting_moves_every_address_subnet_and_host_entry(self) -> None:
        dev: bool
        for dev in (False, True):
            configuration: dict[str, Any] = helpers.rendered(
                dev=dev, settings={"SUBNET_PREFIX": helpers.SUBNET_PREFIX}
            )
            self.assert_addresses(configuration, dev, helpers.SUBNET_PREFIX)
            with self.subTest(dev=dev, check="no default address left"):
                self.assertNotIn(f"{PREFIX}.", json.dumps(configuration))
            with self.subTest(dev=dev, check="host entries"):
                self.assertEqual(
                    host_entries(dev, helpers.SUBNET_PREFIX),
                    {
                        name: helpers.name_value_map(service.get("extra_hosts", []))
                        for name, service in configuration["services"].items()
                    },
                )

    def test_connection_networks_are_isolated(self) -> None:
        dev: bool
        for dev in (False, True):
            network: str
            for network in ISOLATED:
                with self.subTest(dev=dev, network=network):
                    definition: dict[str, Any] = self.configurations[dev]["networks"][network]
                    self.assertIs(True, definition["internal"])
                    self.assertEqual("isolated", definition["driver_opts"][GATEWAY_OPTION])

    def test_edge_network_is_a_normal_network(self) -> None:
        dev: bool
        for dev in (False, True):
            with self.subTest(dev=dev):
                edge: dict[str, Any] = self.configurations[dev]["networks"]["edge"]
                self.assertFalse(edge.get("internal", False))
                self.assertNotIn(GATEWAY_OPTION, edge.get("driver_opts", {}))

    def test_no_network_enables_ipv6(self) -> None:
        dev: bool
        for dev in (False, True):
            for name, definition in self.configurations[dev]["networks"].items():
                with self.subTest(dev=dev, network=name):
                    self.assertFalse(definition.get("enable_ipv6", False))

    def test_only_web_and_llm_api_set_a_gateway_priority_on_their_outbound_network(self) -> None:
        dev: bool
        for dev in (False, True):
            with self.subTest(dev=dev):
                priorities: dict[tuple[str, str], int] = {
                    (name, network): endpoint["gw_priority"]
                    for name, service in self.services(dev).items()
                    for network, endpoint in service["networks"].items()
                    if "gw_priority" in endpoint
                }
                self.assertEqual(
                    {("web", "edge"): 1, ("llm-api", "llm_upstream"): 1}, priorities
                )

    def test_each_service_has_exactly_its_designed_host_entries(self) -> None:
        dev: bool
        for dev in (False, True):
            with self.subTest(dev=dev):
                self.assertEqual(
                    host_entries(dev),
                    {
                        name: helpers.name_value_map(service.get("extra_hosts", []))
                        for name, service in self.services(dev).items()
                    },
                )

    def test_each_service_receives_its_designed_listen_addresses(self) -> None:
        expected: dict[str, str | None] = {
            "web": address("edge", "web"),
            "llm-api": address("web_llm", "llm-api"),
            "website-api": (
                f"{address('web_api', 'website-api')} {address('llm_api', 'website-api')}"
            ),
            "db": None,
            "aws-emulator": None,
        }
        dev: bool
        name: str
        service: dict[str, Any]
        for dev, name, service in self.each_service():
            with self.subTest(dev=dev, service=name):
                self.assertEqual(
                    expected[name], service.get("environment", {}).get("LISTEN_ADDRESSES")
                )


class ResolverMountTest(RenderedModes):
    def resolver(self, configuration: Mapping[str, Any]) -> dict[str, Any]:
        mounts: Sequence[dict[str, Any]] = configuration["services"]["llm-api"]["volumes"]
        return mounts[0]

    def test_default_resolver_mount_is_the_committed_read_only_file(self) -> None:
        dev: bool
        for dev in (False, True):
            with self.subTest(dev=dev):
                mount: dict[str, Any] = self.resolver(self.configurations[dev])
                self.assertEqual(
                    helpers.REPOSITORY / "docker/llm-api/resolv.conf", Path(mount["source"])
                )
                self.assertIs(True, mount["read_only"])
                self.assertIs(False, mount.get("bind", {}).get("create_host_path", False))

    def test_resolver_mount_uses_long_syntax_that_never_creates_a_host_path(self) -> None:
        self.assertRegex(
            helpers.read("docker-compose.yml"), r"create_host_path:\s*false\b"
        )

    def test_resolver_setting_changes_the_mounted_file(self) -> None:
        configuration: dict[str, Any] = helpers.rendered(
            dev=False, settings={"LLM_API_RESOLV_CONF": "/nonexistent/resolv.conf"}
        )
        self.assertEqual("/nonexistent/resolv.conf", self.resolver(configuration)["source"])


class ModeFileTest(unittest.TestCase):
    def test_dev_env_file_has_exactly_the_three_mode_variables(self) -> None:
        self.assertEqual(
            [
                "COMPOSE_PROFILES=dev",
                "LLM_UPSTREAM_INTERNAL=true",
                "LLM_UPSTREAM_GATEWAY_MODE=isolated",
            ],
            helpers.read("docker/modes/dev.env").splitlines(),
        )

    def test_default_mode_env_file_requires_region_and_model(self) -> None:
        self.assertEqual(
            [
                "AWS_REGION=${AWS_REGION:?set AWS_REGION, required outside dev}",
                "BEDROCK_MODEL_ID=${BEDROCK_MODEL_ID:?set BEDROCK_MODEL_ID, required outside dev}",
            ],
            helpers.read("docker/llm-api/mode-default.env").splitlines(),
        )

    def test_default_resolver_file_names_only_the_engine_resolver(self) -> None:
        self.assertEqual(
            ["nameserver 127.0.0.11", "options ndots:0"],
            helpers.read("docker/llm-api/resolv.conf").splitlines(),
        )
