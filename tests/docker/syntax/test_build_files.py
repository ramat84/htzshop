from __future__ import annotations

import json
import re
import shutil
import socket
import subprocess
import tempfile
import unittest
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

import support
from syntax import helpers

PHP_BASE: Final[str] = (
    "php:8.5.13-fpm-alpine3.24"
    "@sha256:51414d5291758fe27f58a64c7e8a078465d32cc7dcef7bda803f5b36019802e0"
)
MARIADB_BASE: Final[str] = (
    "mariadb:12.3.4@sha256:7a6c5d2070f93bb2b233ca818e46dc5ae2f25dd655f794e5216e36dba2d114a3"
)
PYTHON_BASE: Final[str] = (
    "python:3.14.10-slim-trixie"
    "@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604"
)
EMULATOR_BASE: Final[str] = (
    "ministackorg/ministack:1.5.45"
    "@sha256:fff1ea43e5cfd65726fc76ddcfa1c0cf8ca05048ee00ef6c91a927e22d882e34"
)
SANDBOX_TEMPLATE: Final[str] = (
    "docker.io/sbx/shell-docker-image"
    "@sha256:971ede1d6836965d8f852ab235e1b6cde766984e70a740c150dfce9d4bb91b38"
)
STAGE_BASES: Final[Mapping[str, str]] = {
    "php-extensions": PHP_BASE,
    "php-base": PHP_BASE,
    "web": "php-base",
    "website-api": "php-base",
    "llm-api-build": PYTHON_BASE,
    "llm-api": PYTHON_BASE,
    "db": MARIADB_BASE,
    "aws-emulator": EMULATOR_BASE,
}
REQUIREMENTS: Final[Mapping[str, str]] = {
    "boto3==1.44.15": "1d8db9d5c4cd9a5efa7cf72ebf7652413dc2a84d46164a4e1a516618ed6fab40",
    "botocore==1.44.15": "60fb3d91996cce855ef9c5ae9615151cd4c674f12fae33ccc7cfe72b36abcb3d",
    "jmespath==1.1.0": "a5663118de4908c91729bea0acadca56526eb2698e83de10cd116ae0f4e97c64",
    "python-dateutil==2.9.0.post0": (
        "a8b2bc7bffae282281c8140a97d3aa9c14da0b136dfe83f850eea9a5f7470427"
    ),
    "s3transfer==0.19.3": "24eb7535804306355e31c952a90022bf5b2f9d760f9a11062c7493a217c08553",
    "six==1.17.0": "4721f391ed90541fddacab5acf947aa0d3dc7d27b2e1e8eda2be8970586c3274",
    "urllib3==2.8.0": "0cf3cae568d36aa9576b28dfb35f11328f1cb974ca7647d9475ebb86c75ac6e3",
}
ENV_EXAMPLE: Final[tuple[str, ...]] = (
    "# CONTAINER_RUNTIME=runsc",
    "# SUBNET_PREFIX=10.213",
    "# WEB_BIND_ADDRESS=127.0.0.1",
    "# WEB_PORT=8080",
    "# SECRETS_DIR=./secrets",
    "# AWS_REGION=us-east-1",
    "# BEDROCK_MODEL_ID=amazon.nova-lite-v1:0",
    "# LLM_API_RESOLV_CONF=/run/systemd/resolve/resolv.conf",
    "# SANDBOX_NAME=htzshop",
    f"# SANDBOX_TEMPLATE={SANDBOX_TEMPLATE}",
)
DIGEST_PINNED: Final[re.Pattern[str]] = re.compile(r"^[\w./-]+(?::[\w.-]+)?@sha256:[0-9a-f]{64}$")


def example_settings() -> dict[str, str]:
    return dict(
        line.removeprefix("# ").split("=", 1)
        for line in helpers.read(".env.example").splitlines()
    )


class SingleBuildDefinitionTest(unittest.TestCase):
    def names_matching(self, pattern: str) -> list[str]:
        candidates: list[str] = [
            *[path.name for path in helpers.REPOSITORY.iterdir() if path.is_file()],
            *helpers.files_under("docker"),
            *helpers.files_under("scripts"),
            *helpers.files_under("docs/code"),
            *helpers.files_under("tests/docker"),
        ]
        return sorted(
            name for name in candidates if re.search(pattern, Path(name).name, re.IGNORECASE)
        )

    def test_repository_has_exactly_one_dockerfile(self) -> None:
        self.assertEqual(
            ["Dockerfile"], self.names_matching(r"^(?:.+\.)?(?:docker|container)file(?:\..+)?$")
        )

    def test_repository_has_exactly_one_compose_file(self) -> None:
        self.assertEqual(
            ["docker-compose.yml"],
            self.names_matching(r"^(?:docker-)?compose(?:[.-].+)?\.ya?ml$"),
        )

    def test_docker_directory_contains_exactly_the_designed_files(self) -> None:
        self.assertEqual(helpers.DOCKER_FILES, set(helpers.files_under("docker")))


class NoDatabaseSetupOrApiRouteTest(unittest.TestCase):
    def test_task_files_contain_no_database_script_or_dump(self) -> None:
        found: list[str] = [
            name
            for name in helpers.task_files()
            if re.search(r"\.(?:sql|sql\.(?:gz|xz|zst|bz2)|dump)$", name, re.IGNORECASE)
        ]
        self.assertEqual([], found)

    def test_build_and_compose_files_put_nothing_into_the_database_init_directory(self) -> None:
        name: str
        for name in ("Dockerfile", "docker-compose.yml"):
            with self.subTest(file=name):
                self.assertNotIn("initdb", helpers.read(name))

    def test_database_files_create_no_database_user_or_grant(self) -> None:
        statement: re.Pattern[str] = re.compile(
            r"\b(?:CREATE\s+(?:DATABASE|SCHEMA|TABLE|USER)|GRANT\s+\w+|INSERT\s+INTO)\b",
            re.IGNORECASE,
        )
        name: str
        for name in ["Dockerfile", "docker-compose.yml", *helpers.files_under("docker")]:
            with self.subTest(file=name):
                self.assertEqual([], statement.findall(helpers.read(name)))

    def test_nginx_configuration_defines_only_the_three_designed_locations(self) -> None:
        template: str = helpers.read("docker/web/nginx.conf.template")
        self.assertEqual(
            [r"~ /\.", "/", r"~ \.php$"],
            re.findall(r"^\s*location\s+(.+?)\s*\{", template, re.MULTILINE),
        )

    def test_nginx_configuration_has_no_route_that_answers_or_forwards_by_itself(self) -> None:
        template: str = helpers.read("docker/web/nginx.conf.template")
        self.assertEqual(
            [],
            re.findall(
                r"^\s*(proxy_pass|return|rewrite|alias|stub_status|autoindex|include\s+/tmp)\b",
                template,
                re.MULTILINE,
            ),
        )
        self.assertEqual(1, len(re.findall(r"\bfastcgi_pass\b", template)))


class DockerfileTest(unittest.TestCase):
    instructions: list[helpers.Instruction]

    def setUp(self) -> None:
        self.instructions = helpers.dockerfile_instructions()

    def of(self, keyword: str) -> list[helpers.Instruction]:
        return [entry for entry in self.instructions if entry.keyword == keyword]

    def test_dockerfile_has_no_syntax_directive(self) -> None:
        self.assertNotRegex(helpers.read("Dockerfile"), r"(?im)^#\s*syntax\s*=")

    def test_base_arguments_before_the_first_stage_are_the_designed_pins(self) -> None:
        self.assertEqual(
            sorted([PHP_BASE, MARIADB_BASE, PYTHON_BASE, EMULATOR_BASE]),
            sorted(helpers.pinned_bases().values()),
        )

    def test_each_base_is_pinned_by_tag_and_digest(self) -> None:
        name: str
        reference: str
        for name, reference in helpers.pinned_bases().items():
            with self.subTest(argument=name):
                self.assertRegex(reference, DIGEST_PINNED)
                self.assertRegex(reference.split("@")[0], r":\d+\.\d+\.\d+")

    def test_each_stage_starts_from_its_designed_base_and_no_other_stage_exists(self) -> None:
        bases: dict[str, str] = helpers.pinned_bases()
        actual: dict[str, str] = {}
        entry: helpers.Instruction
        for entry in self.of("FROM"):
            words: list[str] = entry.arguments.split()
            self.assertEqual(["AS"], words[1:-1], f"expected 'FROM x AS y', got {entry}")
            reference: str = words[0]
            variable: re.Match[str] | None = re.fullmatch(r"\$\{(\w+)\}", reference)
            if variable:
                reference = bases[variable.group(1)]
            else:
                self.assertIn(reference, actual, "expected a pinned ARG or an earlier stage")
            actual[entry.stage] = reference
        self.assertEqual(dict(STAGE_BASES), actual)

    def test_every_service_has_a_final_stage_of_its_own_name(self) -> None:
        stages: set[str] = {entry.stage for entry in self.of("FROM")}
        self.assertEqual(set(), set(support.DEV_SERVICES) - stages)

    def test_dockerfile_has_no_add_instruction_or_platform_specific_step(self) -> None:
        self.assertEqual([], self.of("ADD"))
        self.assertNotRegex(
            helpers.read("Dockerfile"), r"--platform|TARGETARCH|TARGETPLATFORM|BUILDPLATFORM"
        )

    def test_dockerfile_declares_no_secret_argument_or_variable(self) -> None:
        declared: list[str] = [
            name
            for entry in [*self.of("ARG"), *self.of("ENV")]
            for name in re.findall(r"(?:^|\s)([A-Za-z_]\w*)(?==|$)", entry.arguments)
        ]
        self.assertTrue(declared, "expected ARG and ENV names")
        self.assertEqual(
            [],
            [
                name
                for name in declared
                if re.search(r"PASSWORD|SECRET|TOKEN|ACCESS_KEY|AWS_|CREDENTIAL", name)
            ],
        )

    def test_each_context_copy_reads_only_from_docker_with_an_explicit_mode(self) -> None:
        copies: list[helpers.Instruction] = [
            entry for entry in self.of("COPY") if "--from=" not in entry.arguments
        ]
        self.assertTrue(copies, "expected COPY instructions from the build context")
        entry: helpers.Instruction
        for entry in copies:
            with self.subTest(copy=entry.arguments):
                words: list[str] = entry.arguments.split()
                flags: list[str] = [word for word in words if word.startswith("--")]
                sources: list[str] = [word for word in words if not word.startswith("--")][:-1]
                self.assertEqual(
                    [], [path for path in sources if path not in helpers.DOCKER_FILES]
                )
                scripts: set[bool] = {path in helpers.SHELL_SCRIPTS for path in sources}
                self.assertEqual(1, len(scripts), "expected scripts and configuration apart")
                self.assertEqual(["--chmod=0755" if True in scripts else "--chmod=0644"], flags)

    def test_user_is_set_after_all_directories_and_files_of_the_stage(self) -> None:
        service: str
        for service in support.DEV_SERVICES:
            with self.subTest(stage=service):
                keywords: list[str] = [
                    entry.keyword for entry in self.instructions if entry.stage == service
                ]
                self.assertEqual(1, keywords.count("USER"))
                after: list[str] = keywords[keywords.index("USER"):]
                self.assertEqual([], [word for word in after if word in ("RUN", "COPY")])

    def test_healthchecks_never_use_the_mariadb_health_script_or_a_request(self) -> None:
        checks: list[helpers.Instruction] = self.of("HEALTHCHECK")
        self.assertEqual(set(support.DEV_SERVICES), {entry.stage for entry in checks})
        entry: helpers.Instruction
        for entry in checks:
            with self.subTest(stage=entry.stage):
                self.assertNotRegex(
                    entry.arguments,
                    r"healthcheck\.sh|curl|wget|mariadb-admin|mysqladmin|http://|mysql\b",
                )

    def test_alpine_packages_are_exactly_the_designed_pinned_series(self) -> None:
        packages: list[str] = [
            package
            for entry in self.of("RUN")
            for match in re.finditer(r"apk add ([^&;|]+)", entry.arguments)
            for package in match.group(1).replace("'", "").split()
            if not package.startswith("--")
        ]
        self.assertEqual(["bash~=5.3", "mariadb-client~=11.8", "nginx~=1.30"], sorted(packages))

    def test_no_stage_installs_packages_with_another_package_manager(self) -> None:
        self.assertNotRegex(
            helpers.read("Dockerfile"),
            r"\bapt(?:-get)?\s+install|\bnpm\s+install|\bcurl\b|\bwget\b",
        )

    def test_python_packages_are_installed_only_with_hashes_and_wheels(self) -> None:
        installs: list[str] = [
            command
            for entry in self.of("RUN")
            for command in entry.arguments.split("&&")
            if re.search(r"pip\S* install", command)
        ]
        self.assertEqual(1, len(installs))
        flag: str
        for flag in ("--no-cache-dir", "--require-hashes", "--only-binary=:all:"):
            with self.subTest(flag=flag):
                self.assertIn(flag, installs[0])

    def test_every_exposed_port_is_unprivileged_and_designed(self) -> None:
        exposed: dict[str, str] = {entry.stage: entry.arguments for entry in self.of("EXPOSE")}
        self.assertEqual({"web": "8080", "website-api": "8080", "llm-api": "8000"}, exposed)


class DockerfileCheckTest(unittest.TestCase):
    def test_buildx_check_reports_no_warning_for_any_target(self) -> None:
        service: str
        for service in support.DEV_SERVICES:
            with self.subTest(target=service):
                result: subprocess.CompletedProcess[str] = support.run(
                    ["docker", "buildx", "build", "--check", "--target", service, "."],
                    environment=helpers.environment(),
                    timeout=300,
                )
                output: str = result.stdout + result.stderr
                self.assertEqual(0, result.returncode, output)
                self.assertIn("no warnings found", output)


class BasePlatformTest(unittest.TestCase):
    def platforms(self, reference: str) -> set[str]:
        result: subprocess.CompletedProcess[str] = support.run(
            ["docker", "buildx", "imagetools", "inspect", "--raw", reference], timeout=120
        )
        if result.returncode != 0:
            try:
                socket.create_connection(("registry-1.docker.io", 443), timeout=10).close()
            except OSError as error:
                self.skipTest(f"AC14 needs internet access, the registry is unreachable: {error}")
            self.fail(f"expected the index of {reference}:\n{result.stderr}")
        index: dict[str, Any] = json.loads(result.stdout)
        return {
            f"{entry['platform']['os']}/{entry['platform']['architecture']}"
            for entry in index.get("manifests", [])
        }

    def test_each_pinned_base_is_an_index_offering_both_architectures(self) -> None:
        reference: str
        for reference in helpers.pinned_bases().values():
            with self.subTest(base=reference):
                self.assertEqual(
                    set(), {"linux/amd64", "linux/arm64"} - self.platforms(reference)
                )


class RequirementsTest(unittest.TestCase):
    def test_requirements_are_exactly_the_designed_versions_with_their_hashes(self) -> None:
        expected: list[str] = [
            line
            for requirement, digest in REQUIREMENTS.items()
            for line in (f"{requirement} \\", f"    --hash=sha256:{digest}")
        ]
        self.assertEqual(
            expected, helpers.read("docker/llm-api/requirements.txt").splitlines()
        )


class DockerIgnoreTest(unittest.TestCase):
    def test_dockerignore_has_exactly_the_two_designed_rules(self) -> None:
        self.assertEqual(["*", "!docker/"], helpers.read(".dockerignore").splitlines())

    def test_build_context_holds_only_the_docker_directory(self) -> None:
        with tempfile.TemporaryDirectory(prefix=f"{helpers.PROJECT}-context-") as directory:
            context: Path = Path(directory) / "context"
            output: Path = Path(directory) / "output"
            name: str
            for name in (
                "secrets/db_root_password", ".env", ".git/config", "src/app.txt",
                "nested/docker/other.txt", "Dockerfile", "docker-compose.yml",
                "docker/kept/file.txt",
            ):
                path: Path = context / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("placeholder\n", encoding="ascii")
            shutil.copy(helpers.REPOSITORY / ".dockerignore", context / ".dockerignore")
            support.run(
                [
                    "docker", "buildx", "build", "--file", "-",
                    "--output", f"type=local,dest={output}", str(context),
                ],
                environment=helpers.environment(),
                input_text="FROM scratch\nCOPY . /\n",
                timeout=300,
                check=True,
            )
            transferred: list[str] = sorted(
                path.relative_to(output).as_posix()
                for path in output.rglob("*")
                if path.is_file()
            )
        self.assertEqual(["docker/kept/file.txt"], transferred)


class EnvExampleTest(unittest.TestCase):
    def test_env_example_has_exactly_the_designed_commented_assignments_in_order(self) -> None:
        self.assertEqual(list(ENV_EXAMPLE), helpers.read(".env.example").splitlines())

    def test_uncommented_example_defaults_render_the_same_dev_configuration(self) -> None:
        settings: dict[str, str] = example_settings()
        del settings["LLM_API_RESOLV_CONF"]
        default: dict[str, Any] = helpers.rendered(dev=True)
        example: dict[str, Any] = helpers.rendered(
            dev=True,
            env_file_lines=[f"{name}={value}" for name, value in settings.items()],
        )
        region_or_model: str
        for region_or_model in ("AWS_REGION", "BEDROCK_MODEL_ID"):
            default["x-settings"][region_or_model.lower()] = settings[region_or_model]
        self.assertEqual(default, example)

    def test_fully_uncommented_example_renders_the_configuration_without_dev(self) -> None:
        settings: dict[str, str] = example_settings()
        result: subprocess.CompletedProcess[str] = helpers.compose_config(
            dev=False,
            env_file_lines=[f"{name}={value}" for name, value in settings.items()],
        )
        self.assertEqual(0, result.returncode, result.stderr)
        llm_api: dict[str, Any] = json.loads(result.stdout)["services"]["llm-api"]
        self.assertEqual(
            (settings["AWS_REGION"], settings["LLM_API_RESOLV_CONF"]),
            (llm_api["environment"]["AWS_REGION"], llm_api["volumes"][0]["source"]),
        )

    def test_script_defaults_match_the_example(self) -> None:
        script: str = helpers.read("scripts/start-sandbox.sh")
        settings: dict[str, str] = example_settings()
        self.assertIn(f"default_template='{settings['SANDBOX_TEMPLATE']}'", script)
        name: str
        for name in ("SANDBOX_NAME", "WEB_PORT", "WEB_BIND_ADDRESS"):
            with self.subTest(setting=name):
                self.assertIn(f"${{{name}:-{settings[name]}}}", script)

    def test_sandbox_template_is_pinned_by_digest(self) -> None:
        self.assertRegex(example_settings()["SANDBOX_TEMPLATE"], DIGEST_PINNED)


class GitIgnoreTest(unittest.TestCase):
    def test_gitignore_lists_secrets_and_env_and_keeps_the_earlier_lines(self) -> None:
        lines: list[str] = helpers.read(".gitignore").splitlines()
        self.assertEqual(
            [],
            [
                entry
                for entry in ("secrets/", ".env", "migration", "docs/plans/cache")
                if entry not in lines
            ],
        )

    def test_git_ignores_secret_and_env_files_but_not_the_example(self) -> None:
        if not (helpers.REPOSITORY / ".git").exists():
            self.skipTest("not a Git checkout, so Git ignore rules cannot be queried")
        expected: dict[str, int] = {
            "secrets/db_root_password": 0,
            ".env": 0,
            ".env.example": 1,
            "docker/modes/dev.env": 1,
            "docker/llm-api/mode-default.env": 1,
        }
        path: str
        status: int
        for path, status in expected.items():
            with self.subTest(path=path):
                result: subprocess.CompletedProcess[str] = support.run(
                    ["git", "check-ignore", "--no-index", "--quiet", path]
                )
                self.assertEqual(status, result.returncode)

    def test_git_tracks_no_secret_or_env_file(self) -> None:
        if not (helpers.REPOSITORY / ".git").exists():
            self.skipTest("not a Git checkout, so there are no tracked files")
        listed: subprocess.CompletedProcess[str] = support.run(
            ["git", "ls-files", "--", "secrets", ".env"], check=True
        )
        self.assertEqual("", listed.stdout)
