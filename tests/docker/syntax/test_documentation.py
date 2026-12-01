from __future__ import annotations

import re
import subprocess
import unittest
from collections.abc import Mapping
from pathlib import Path
from typing import Any, ClassVar, Final

import support
from syntax import helpers

LOCAL: Final[str] = "docs/code/docker-local.md"
SANDBOX: Final[str] = "docs/code/docker-sandbox.md"
AWS: Final[str] = "docs/code/docker-aws.md"
PREFIX: Final[str] = helpers.DEFAULT_PREFIX
MODE_VARIABLES: Final[tuple[str, ...]] = (
    "COMPOSE_PROFILES", "LLM_UPSTREAM_INTERNAL", "LLM_UPSTREAM_GATEWAY_MODE",
)
CODE_LOCATIONS: Final[Mapping[str, tuple[tuple[str, ...], tuple[str, ...]]]] = {
    "web": (("/srv/app/public", "/srv/app"), ("public/", "src/")),
    "llm-api": (("/srv/app",), ("services/llm-api/",)),
    "website-api": (("/srv/app",), ("src/",)),
    "db": (("/docker-entrypoint-initdb.d", "/srv/app"), ("docker/db/", "migration/")),
    "aws-emulator": (("/srv/app",), ()),
}


def prose(relative_path: str) -> str:
    return helpers.plain(helpers.read(relative_path))


def service_environment_names(configurations: Mapping[bool, Mapping[str, Any]]) -> set[str]:
    return {
        name
        for configuration in configurations.values()
        for service in configuration["services"].values()
        for name in service.get("environment", {})
    }


def example_names() -> list[str]:
    return re.findall(r"^# (\w+)=", helpers.read(".env.example"), re.MULTILINE)


def dockerfile_healthchecks() -> dict[str, str]:
    return {
        entry.stage: entry.arguments.split(" CMD ", 1)[1]
        for entry in helpers.dockerfile_instructions()
        if entry.keyword == "HEALTHCHECK"
    }


class DocumentationTest(unittest.TestCase):
    configurations: ClassVar[dict[bool, dict[str, Any]]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.configurations = {dev: helpers.rendered(dev=dev) for dev in (False, True)}

    def services(self, dev: bool) -> dict[str, dict[str, Any]]:
        services: dict[str, dict[str, Any]] = self.configurations[dev]["services"]
        return services


class DocumentPresenceTest(unittest.TestCase):
    def test_each_designed_document_exists(self) -> None:
        document: str
        for document in helpers.DOCUMENTS:
            with self.subTest(document=document):
                self.assertTrue((helpers.REPOSITORY / document).is_file())

    def test_each_relative_link_resolves(self) -> None:
        document: str
        for document in helpers.DOCUMENTS:
            target: str
            for target in re.findall(r"\]\((?!https?:)([^)#]+)", helpers.read(document)):
                with self.subTest(document=document, link=target):
                    linked: Path = (helpers.REPOSITORY / document).parent / target
                    self.assertTrue(linked.is_file(), f"expected {linked} to exist")

    def test_each_repository_path_named_in_the_documents_exists(self) -> None:
        pattern: re.Pattern[str] = re.compile(
            r"(?<![\w/])((?:scripts|docker)/[\w.-]+(?:/[\w.-]+)*\.(?:sh|env|conf|txt))"
        )
        document: str
        for document in helpers.DOCUMENTS:
            path: str
            for path in sorted(set(pattern.findall(helpers.read(document)))):
                with self.subTest(document=document, path=path):
                    self.assertTrue((helpers.REPOSITORY / path).is_file())


class ContainerDocumentationTest(DocumentationTest):
    def test_container_table_matches_the_services_of_each_mode(self) -> None:
        rows: dict[str, tuple[str, ...]] = helpers.table(
            LOCAL, "Container", "Content"
        ).by_first_column()
        self.assertEqual(set(self.services(True)), set(rows))
        name: str
        row: tuple[str, ...]
        for name, row in rows.items():
            with self.subTest(container=name):
                self.assertEqual(
                    tuple("yes" if name in self.services(dev) else "no" for dev in (True, False)),
                    row[1:],
                )

    def test_aws_mapping_names_every_container_and_the_sandbox(self) -> None:
        rows: list[str] = [row[0] for row in helpers.table(AWS, "Local", "AWS").rows]
        expected: list[str] = [
            "web image", "llm-api image", "website-api image", "db", "aws-emulator",
            "gVisor or Docker Sandbox",
        ]
        self.assertEqual(sorted(expected), sorted(rows))

    def test_aws_container_mapping_states_the_designed_equivalents(self) -> None:
        rows: dict[str, tuple[str, ...]] = helpers.table(AWS, "Local", "AWS").by_first_column()
        expected: dict[str, tuple[str, ...]] = {
            "web image": ("ECS Fargate", "ECR"),
            "llm-api image": ("ECS Fargate", "ECR"),
            "website-api image": ("ECS Fargate", "ECR"),
            "db": ("RDS for MariaDB", "TLS"),
            "aws-emulator": ("Amazon Bedrock Runtime",),
            "gVisor or Docker Sandbox": ("Fargate", "microVM"),
        }
        name: str
        terms: tuple[str, ...]
        for name, terms in expected.items():
            with self.subTest(local=name):
                self.assertEqual([], [term for term in terms if term not in rows[name][0]])


class NetworkDocumentationTest(DocumentationTest):
    def test_network_table_matches_every_subnet_type_and_member_address(self) -> None:
        rows: dict[str, tuple[str, ...]] = helpers.table(
            LOCAL, "Network", "Subnet"
        ).by_first_column()
        self.assertEqual(set(self.configurations[True]["networks"]), set(rows))
        network: str
        subnet: str
        kind: str
        members: str
        for network, (subnet, kind, members) in rows.items():
            with self.subTest(network=network):
                self.assertEqual(
                    self.configurations[True]["networks"][network]["ipam"]["config"][0]["subnet"],
                    subnet.replace("P.", f"{PREFIX}."),
                )
                internal: tuple[bool, ...] = tuple(
                    self.configurations[dev]["networks"][network].get("internal", False)
                    for dev in (True, False)
                )
                labels: dict[tuple[bool, ...], str] = {
                    (True, True): "isolated",
                    (False, False): "normal",
                    (True, False): "dev: isolated, otherwise normal",
                }
                self.assertEqual(labels[internal], kind)
                documented: dict[str, str] = {
                    name: address.replace("P.", f"{PREFIX}.")
                    for name, address in re.findall(r"([a-z][a-z-]+) (P\.\d+\.\d+)", members)
                }
                self.assertEqual(
                    {
                        name: service["networks"][network]["ipv4_address"]
                        for name, service in self.services(True).items()
                        if network in service["networks"]
                    },
                    documented,
                )

    def test_listen_table_matches_ports_and_listen_addresses(self) -> None:
        rows: dict[str, tuple[str, ...]] = helpers.table(
            LOCAL, "Service", "Service port"
        ).by_first_column()
        self.assertEqual(set(self.services(True)), set(rows))
        health: dict[str, str] = dockerfile_healthchecks()
        exposed: dict[str, str] = {
            entry.stage: entry.arguments
            for entry in helpers.dockerfile_instructions()
            if entry.keyword == "EXPOSE"
        }
        name: str
        port: str
        listens: str
        for name, (port, listens, _) in rows.items():
            with self.subTest(service=name):
                configured: str | None = self.services(True)[name].get("environment", {}).get(
                    "LISTEN_ADDRESSES"
                )
                documented: list[str] = [
                    address.replace("P.", f"{PREFIX}.")
                    for address in re.findall(r"P\.\d+\.\d+", listens)
                ]
                if configured is None:
                    self.assertIn("all its addresses", listens)
                    self.assertIn(f"check-listening {port}", health[name])
                else:
                    self.assertEqual(configured.split(), documented)
                    self.assertEqual(exposed[name], port)

    def test_host_name_table_matches_the_host_entries_of_both_modes(self) -> None:
        rows: dict[str, tuple[str, ...]] = helpers.table(
            LOCAL, "Service", "Names it can use"
        ).by_first_column()
        name: str
        names: str
        for name, (names,) in rows.items():
            for dev in (False, True):
                with self.subTest(service=name, dev=dev):
                    usable: str = names if dev else re.sub(r",? and [\w-]+ in dev", "", names)
                    documented: set[str] = {
                        host
                        for host in re.findall(r"[a-z][a-z-]+", usable)
                        if host in support.DEV_SERVICES
                    }
                    actual: dict[str, str] = helpers.name_value_map(
                        self.services(dev)[name].get("extra_hosts", [])
                    )
                    self.assertEqual(set(actual), documented)
        self.assertEqual(
            {
                name
                for name, service in self.services(True).items()
                if service.get("extra_hosts")
            },
            set(rows),
        )

    def test_connection_table_follows_from_the_networks_and_listen_addresses(self) -> None:
        matrix: helpers.Table = helpers.table(LOCAL, "From \\ To")
        columns: dict[str, str] = {
            "WEB": "web", "LLM API": "llm-api", "WEBSITE API": "website-api", "DB": "db",
            "Emulator": "aws-emulator",
        }
        services: dict[str, dict[str, Any]] = self.services(True)

        def reachable(source: str, destination: str) -> bool:
            listen: str | None = services[destination].get("environment", {}).get(
                "LISTEN_ADDRESSES"
            )
            return any(
                listen is None
                or services[destination]["networks"][network]["ipv4_address"] in listen.split()
                for network in services[source]["networks"]
                if network in services[destination]["networks"]
            )

        self.assertEqual(["Host", *columns], [row[0] for row in matrix.rows])
        row: tuple[str, ...]
        for row in matrix.rows[1:]:
            column: str
            cell: str
            for column, cell in zip(matrix.header[1:], row[1:], strict=True):
                source: str = columns[row[0]]
                destination: str = columns[column]
                if source == destination:
                    continue
                with self.subTest(source=source, destination=destination):
                    self.assertEqual(reachable(source, destination), cell.startswith("yes"), cell)

    def test_connection_table_matches_the_allowed_connections_of_the_plan(self) -> None:
        matrix: helpers.Table = helpers.table(LOCAL, "From \\ To")
        allowed: dict[str, set[str]] = {
            row[0]: {
                column
                for column, cell in zip(matrix.header[1:], row[1:], strict=True)
                if cell.startswith(("yes", "published"))
            }
            for row in matrix.rows
        }
        self.assertEqual(
            {
                "Host": {"WEB"},
                "WEB": {"LLM API", "WEBSITE API", "DB"},
                "LLM API": {"WEBSITE API", "Emulator"},
                "WEBSITE API": {"DB"},
                "DB": set(),
                "Emulator": set(),
            },
            allowed,
        )

    def test_local_document_states_exceptions_and_the_limit_on_direction(self) -> None:
        text: str = prose(LOCAL)
        term: str
        for term in (
            "P.1.10", "P.7.11", "Accepted limit", "DB to WEB", "emulator to LLM API",
            "LISTEN_ADDRESSES", "security groups",
        ):
            with self.subTest(term=term):
                self.assertIn(term, text)

    def test_documented_mac_example_matches_the_configuration(self) -> None:
        self.assertIn("02:00:00:00:NN:HH", prose(LOCAL))
        self.assertIn(
            self.services(True)["web"]["networks"]["edge"]["mac_address"], prose(LOCAL)
        )


class SettingsDocumentationTest(DocumentationTest):
    def rows(self) -> dict[str, tuple[str, ...]]:
        return helpers.table(LOCAL, "Setting", "Default").by_first_column()

    def test_settings_table_lists_exactly_the_settings_of_the_example_in_order(self) -> None:
        self.assertEqual(example_names(), list(self.rows()))

    def test_documented_defaults_match_the_rendered_configuration(self) -> None:
        rows: dict[str, tuple[str, ...]] = self.rows()
        web: dict[str, Any] = self.services(True)["web"]
        llm: dict[str, Any] = self.services(True)["llm-api"]
        port: dict[str, Any] = web["ports"][0]
        resolver: str = (
            Path(llm["volumes"][0]["source"]).relative_to(helpers.REPOSITORY).as_posix()
        )
        actual: dict[str, str] = {
            "CONTAINER_RUNTIME": web["runtime"],
            "SUBNET_PREFIX": web["networks"]["edge"]["ipv4_address"].rsplit(".", 2)[0],
            "WEB_BIND_ADDRESS": port["host_ip"],
            "WEB_PORT": port["published"],
            "AWS_REGION": f"dev: {llm['environment']['AWS_REGION']}",
            "BEDROCK_MODEL_ID": f"dev: {llm['environment']['BEDROCK_MODEL_ID']}",
            "LLM_API_RESOLV_CONF": resolver,
        }
        name: str
        value: str
        for name, value in actual.items():
            with self.subTest(setting=name):
                self.assertEqual(value, rows[name][0])

    def test_documented_required_column_matches_the_design(self) -> None:
        required: dict[str, str] = {
            name: row[1] for name, row in self.rows().items() if row[1] != "no"
        }
        self.assertEqual(
            {
                "AWS_REGION": "outside dev",
                "BEDROCK_MODEL_ID": "outside dev",
                "LLM_API_RESOLV_CONF": "under gVisor outside dev",
            },
            required,
        )

    def test_every_variable_read_by_compose_and_scripts_is_documented(self) -> None:
        used: set[str] = set(
            re.findall(
                r"\$\{([A-Z][A-Z0-9_]*)",
                "".join(
                    helpers.read(name)
                    for name in (
                        "docker-compose.yml", "docker/llm-api/mode-default.env",
                        "scripts/create-secrets.sh", "scripts/start.sh",
                        "scripts/start-sandbox.sh",
                    )
                ),
            )
        )
        shell_internal: set[str] = {"BASH_REMATCH", "BASH_SOURCE", "HOME", "SECONDS"}
        text: str = prose(LOCAL)
        self.assertEqual(
            [], sorted(name for name in used - shell_internal if name not in text)
        )

    def test_mode_variables_and_project_override_are_explained(self) -> None:
        name: str
        for name in (*MODE_VARIABLES, "COMPOSE_PROJECT_NAME"):
            with self.subTest(variable=name):
                self.assertIn(name, prose(LOCAL))

    def test_aws_settings_table_covers_every_setting_and_container_variable(self) -> None:
        documented: set[str] = {
            name
            for row in helpers.table(AWS, "Local setting").rows
            for name in re.findall(r"\b[A-Z][A-Z0-9_]{3,}\b", row[0])
        }
        expected: set[str] = {
            *example_names(), *MODE_VARIABLES, *service_environment_names(self.configurations)
        }
        self.assertEqual(set(), expected - documented)

    def test_aws_settings_table_names_no_setting_unknown_to_the_files(self) -> None:
        documented: set[str] = {
            name
            for row in helpers.table(AWS, "Local setting").rows
            for name in re.findall(r"\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b", row[0])
        }
        files: str = "".join(
            helpers.read(name)
            for name in (".env.example", "docker-compose.yml", "docker/modes/dev.env")
        )
        self.assertEqual([], sorted(name for name in documented if name not in files))

    def test_aws_settings_table_states_the_designed_equivalents(self) -> None:
        rows: list[tuple[str, ...]] = list(helpers.table(AWS, "Local setting").rows)
        expected: dict[str, tuple[str, ...]] = {
            "AWS_REGION": ("Task definition environment",),
            "BEDROCK_MODEL_ID": ("Task definition environment",),
            "AWS_ACCESS_KEY_ID": ("task role", "bedrock:InvokeModel"),
            "MARIADB_ROOT_PASSWORD_FILE": (
                "Secrets Manager", "Task definition secrets", "MARIADB_ROOT_PASSWORD",
            ),
            "LISTEN_ADDRESSES": ("Leave unset",),
            "SUBNET_PREFIX": ("None",),
            "LLM_API_RESOLV_CONF": ("None",),
            "AWS_ENDPOINT_URL_BEDROCK_RUNTIME": ("Leave unset",),
        }
        name: str
        terms: tuple[str, ...]
        for name, terms in expected.items():
            with self.subTest(setting=name):
                cells: str = " ".join(
                    row[1] for row in rows if re.search(rf"\b{name}\b", row[0])
                )
                self.assertEqual(
                    [], [term for term in terms if term.lower() not in cells.lower()]
                )


class HardeningDocumentationTest(DocumentationTest):
    def test_hardening_table_matches_users_paths_and_limits(self) -> None:
        rows: dict[str, tuple[str, ...]] = helpers.table(
            LOCAL, "Service", "User"
        ).by_first_column()
        self.assertEqual(set(self.services(True)), set(rows))
        name: str
        service: dict[str, Any]
        for name, service in self.services(True).items():
            with self.subTest(service=name):
                user: str
                paths: str
                memory: str
                cpus: str
                processes: str
                user, paths, memory, cpus, processes = rows[name]
                self.assertEqual(
                    (
                        service["user"].split(":")[0],
                        f"{int(service['mem_limit']) // 1024 // 1024} MB",
                        float(service["cpus"]),
                        str(service["pids_limit"]),
                    ),
                    (user, memory, float(cpus), processes),
                )
                writable: set[str] = {
                    entry.split(":")[0]
                    for entry in service["tmpfs"]
                    if "mode=0755" not in entry or "uid=" in entry
                }
                writable.update(
                    mount["target"]
                    for mount in service.get("volumes", [])
                    if not mount.get("read_only", False)
                )
                self.assertEqual(writable, set(re.findall(r"(?<!\w)/[\w./-]+", paths)))

    def test_hardening_exceptions_are_documented_with_reasons(self) -> None:
        rows: tuple[tuple[str, ...], ...] = helpers.table(LOCAL, "Exception", "Reason").rows
        subjects: tuple[str, ...] = (
            "/dev/shm", "/dev/mqueue", "process", "seccomp", "runc", "default builder",
        )
        subject: str
        for subject in subjects:
            with self.subTest(exception=subject):
                self.assertTrue(any(subject in row[0] and row[1] for row in rows))

    def test_aws_configuration_table_maps_every_service_setting(self) -> None:
        rows: str = " ".join(
            row[0]
            for candidate in helpers.markdown_tables(helpers.read(AWS))
            if candidate.heading == "Container configuration"
            for row in candidate.rows
        )
        keys: set[str] = {
            key
            for configuration in self.configurations.values()
            for service in configuration["services"].values()
            for key, value in service.items()
            if value is not None
        } - {"build", "image", "environment", "extra_hosts", "networks", "ports", "runtime",
             "secrets", "volumes", "security_opt", "profiles"}
        keys.add("no-new-privileges")
        keys.add("HEALTHCHECK")
        self.assertEqual([], sorted(key for key in keys if not re.search(rf"\b{key}\b", rows)))

    def test_aws_health_commands_equal_those_of_the_images(self) -> None:
        documented: dict[str, str] = {
            name.strip(): row[1].removesuffix(" (local only)")
            for row in helpers.table(AWS, "Image", "Command (CMD-SHELL)").rows
            for name in row[0].split(",")
        }
        self.assertEqual(dockerfile_healthchecks(), documented)


class AwsNetworkDocumentationTest(DocumentationTest):
    def rows(self) -> tuple[tuple[str, ...], ...]:
        return helpers.table(AWS, "Allowed connection", "Local networks").rows

    def test_aws_network_table_covers_every_local_network(self) -> None:
        documented: set[str] = {
            name for row in self.rows() for name in re.findall(r"\b(?:edge|\w+_\w+)\b", row[1])
        }
        self.assertEqual(set(self.configurations[False]["networks"]), documented)

    def test_aws_security_group_rules_use_the_documented_service_ports(self) -> None:
        ports: dict[str, str] = {
            name: row[0]
            for name, row in helpers.table(LOCAL, "Service", "Service port")
            .by_first_column()
            .items()
        }
        rules: dict[str, str] = {row[0]: row[2] for row in self.rows()}
        connections: tuple[tuple[str, str], ...] = (
            ("web", "llm-api"), ("web", "website-api"), ("web", "db"),
            ("llm-api", "website-api"), ("website-api", "db"),
        )
        source: str
        destination: str
        for source, destination in connections:
            with self.subTest(source=source, destination=destination):
                self.assertEqual(
                    f"{source} to {destination} {ports[destination]}",
                    rules[f"{source} to {destination}"],
                )
        self.assertIn(f"web {ports['web']}", rules["Users to web"])

    def test_aws_document_states_the_local_address_range_of_the_configuration(self) -> None:
        addresses: list[tuple[int, int]] = sorted(
            (int(parts[2]), int(parts[3]))
            for service in self.services(True).values()
            for endpoint in service["networks"].values()
            for parts in [endpoint["ipv4_address"].split(".")]
        )
        first: str = f"P.{addresses[0][0]}.{addresses[0][1]}"
        last: str = f"P.{addresses[-1][0]}.{addresses[-1][1]}"
        self.assertIn(f"{first} to {last}", prose(AWS))

    def test_aws_document_states_platforms_isolation_and_bedrock_access(self) -> None:
        text: str = prose(AWS)
        term: str
        for term in (
            "linux/amd64,linux/arm64", "docker buildx build", "microVM", "Fargate",
            "AgentCore is not used", "task role", "bedrock:InvokeModel", "VPC endpoint",
            "Service Connect", "Cloud Map", "awslogs", "load balancer with TLS",
            "awsvpc", "readonlyRootFilesystem", "above 1023", "nothing here has been deployed",
        ):
            with self.subTest(term=term):
                self.assertIn(term, text)


class LocalGuideTest(DocumentationTest):
    def test_local_document_contains_every_required_topic(self) -> None:
        text: str = prose(LOCAL)
        term: str
        for term in (
            "## Prerequisites", "./scripts/create-secrets.sh", "./scripts/start.sh --dev",
            "docker compose --env-file docker/modes/dev.env up --build --wait",
            "docker compose up --build --wait",
            "docker compose --env-file docker/modes/dev.env down",
            "requires down before up", "Healthy does not mean working",
            "No request has been made to the emulator", "real Amazon Bedrock before release",
            "Pool overlaps", "half initialised", "LLM_API_RESOLV_CONF",
        ):
            with self.subTest(term=term):
                self.assertIn(term, text)

    def test_no_documented_command_connects_to_the_database(self) -> None:
        document: str
        for document in helpers.DOCUMENTS:
            block: str
            for block in helpers.code_blocks(document):
                with self.subTest(document=document, block=block.strip()[:60]):
                    self.assertNotRegex(
                        block, r"\b(?:mysql|mariadb|mariadb-admin|mysqladmin)\b|3306"
                    )

    def test_documented_compose_commands_are_accepted_by_compose(self) -> None:
        commands: list[str] = [
            line.strip()
            for document in helpers.DOCUMENTS
            for block in helpers.code_blocks(document)
            for line in block.splitlines()
            if line.startswith("docker compose ")
        ]
        self.assertGreaterEqual(len(commands), 4)
        command: str
        for command in commands:
            with self.subTest(command=command):
                words: list[str] = command.split()
                action: int = next(
                    index for index, word in enumerate(words) if word in ("up", "down", "logs")
                )
                dev: bool = support.DEV_ENV_FILE in words
                result: subprocess.CompletedProcess[str] = support.run(
                    [*words[:action], "config", "--quiet"],
                    environment=helpers.environment(None if dev else helpers.NON_DEV_SETTINGS),
                )
                self.assertEqual(0, result.returncode, result.stderr)
                options: list[str] = [word for word in words[action + 1:] if word.startswith("-")]
                help_text: str = support.run(
                    ["docker", "compose", words[action], "--help"], check=True
                ).stdout
                self.assertEqual([], [flag for flag in options if flag not in help_text])

    def test_code_location_table_matches_the_design(self) -> None:
        rows: dict[str, tuple[str, ...]] = helpers.table(
            LOCAL, "Service", "Code location in the image"
        ).by_first_column()
        self.assertEqual(set(CODE_LOCATIONS), set(rows))
        name: str
        locations: tuple[str, ...]
        sources: tuple[str, ...]
        for name, (locations, sources) in CODE_LOCATIONS.items():
            with self.subTest(service=name):
                self.assertEqual(
                    set(locations), set(re.findall(r"(?<!\w)/[\w./-]*\w", rows[name][0]))
                )
                self.assertEqual([], [path for path in sources if path not in rows[name][1]])

    def test_documented_exit_statuses_cover_those_of_the_start_scripts(self) -> None:
        documented: set[int] = {
            int(row[0]) for row in helpers.table(LOCAL, "Exit status").rows
        }
        used: set[int] = {
            int(status)
            for script in ("scripts/start.sh", "scripts/start-sandbox.sh")
            for status in re.findall(r"\b(?:fail|exit) (\d)\b", helpers.read(script))
        }
        self.assertEqual({0, 1, 2, 3}, documented)
        self.assertEqual({1, 2, 3}, used - {0})

    def test_documented_error_messages_are_printed_by_the_files(self) -> None:
        sources: str = "".join(
            helpers.read(name) for name in helpers.SHELL_SCRIPTS
        )
        messages: list[str] = re.findall(r"`(error: [^`]+)`", helpers.read(LOCAL))
        self.assertTrue(messages, "expected troubleshooting to quote error messages")
        message: str
        for message in messages:
            with self.subTest(message=message):
                printed: str = re.sub(
                    r"(missing required setting) [A-Z_]+$", r"\1 $1", message
                )
                self.assertTrue(message in sources or printed in sources)


class SandboxGuideTest(unittest.TestCase):
    def test_selection_lines_are_those_printed_by_the_start_script(self) -> None:
        script: str = helpers.read("scripts/start.sh")
        lines: list[str] = [row[2] for row in helpers.table(SANDBOX, "Condition", "Action").rows]
        self.assertEqual(3, len(lines))
        self.assertEqual(
            sorted(lines), sorted(re.findall(r"echo '(sandbox: [^']+)'", script))
        )

    def test_sandbox_document_contains_every_required_topic(self) -> None:
        text: str = prose(SANDBOX)
        term: str
        for term in (
            "## Selection", "## gVisor mode", "## Docker Sandbox mode", "### Network policy",
            "### Stop, resume and removal", "sbx stop <name>", "sbx rm <name>",
            "### Unverified", "## Unsandboxed", "CONTAINER_RUNTIME=runc", "Risk:",
            "registry-1.docker.io", "dl-cdn.alpinelinux.org", "pypi.org",
            "files.pythonhosted.org",
        ):
            with self.subTest(term=term):
                self.assertIn(term, text)

    def test_names_limits_and_commands_match_the_sandbox_script(self) -> None:
        text: str = prose(SANDBOX)
        script: str = helpers.read("scripts/start-sandbox.sh")
        pairs: tuple[tuple[str, str], ...] = (
            ("--no-input", "--no-input"),
            ("$HOME/.htzshop-sandbox", "$HOME/.htzshop-sandbox"),
            ("$HOME/.htzshop-published", "$HOME/.htzshop-published"),
            ("$HOME/htzshop", "$HOME/htzshop"),
            ("120 seconds", "SECONDS + 120"),
            ("28.0 or later", "28000000"),
            ("2.33.1 or later", "2033001"),
            ("exit 3", "exit 3"),
            ("CONTAINER_RUNTIME=runc", "CONTAINER_RUNTIME=runc"),
            ("WEB_BIND_ADDRESS=0.0.0.0", "WEB_BIND_ADDRESS=0.0.0.0"),
            ("SECRETS_DIR=./secrets", "SECRETS_DIR=./secrets"),
            (
                "sbx policy allow network --sandbox <name> "
                "bedrock-runtime.<region>.amazonaws.com:443",
                "sbx policy allow network --sandbox ${sandbox_name} "
                "bedrock-runtime.${AWS_REGION:-}.amazonaws.com:443",
            ),
        )
        documented: str
        implemented: str
        for documented, implemented in pairs:
            with self.subTest(term=documented):
                self.assertIn(documented, text)
                self.assertIn(implemented, script)

    def test_documented_copied_files_match_the_archive_of_the_script(self) -> None:
        archived: re.Match[str] | None = re.search(
            r"tar -cf - ([^\n|]+?)\s*\\?\n", helpers.read("scripts/start-sandbox.sh")
        )
        step: str = next(
            line for line in prose(SANDBOX).splitlines() if "Replace $HOME/htzshop" in line
        )
        self.assertIsNotNone(archived)
        files: list[str] = archived.group(1).split() if archived else []
        self.assertEqual(["Dockerfile", "docker-compose.yml", ".dockerignore", "docker"], files)
        self.assertEqual([], [name for name in files if name not in step])

    def test_documented_forwarded_settings_match_the_script(self) -> None:
        script: str = helpers.read("scripts/start-sandbox.sh")
        checked: re.Match[str] | None = re.search(r"for name in (WEB_PORT [A-Z_ ]+); do", script)
        step: str = next(
            line for line in prose(SANDBOX).splitlines() if "contain only letters" in line
        )
        self.assertIsNotNone(checked)
        names: list[str] = checked.group(1).split() if checked else []
        self.assertEqual(sorted(names), sorted(re.findall(r"\b[A-Z]+_[A-Z_]+\b", step)))
