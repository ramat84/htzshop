from __future__ import annotations

import json
import re
import subprocess
import time
import unittest
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar, Final

import support
from syntax import helpers

HEALTHCHECKS: Final[Mapping[str, tuple[int, str]]] = {
    "web": (
        20,
        'kill -0 "$(cat /tmp/nginx.pid)" && kill -0 "$(cat /tmp/php-fpm.pid)" '
        "&& test -S /tmp/php-fpm.sock && check-listening 8080",
    ),
    "website-api": (20, 'kill -0 "$(cat /tmp/idle.pid)"'),
    "llm-api": (20, 'kill -0 "$(cat /tmp/idle.pid)"'),
    "db": (120, "check-listening 3306"),
    "aws-emulator": (30, "check-listening 4566"),
}
IMAGE_SETTINGS: Final[Mapping[str, Mapping[str, Any]]] = {
    "web": {
        "User": "82:82", "WorkingDir": "/srv/app", "Entrypoint": None,
        "Cmd": ["web-entrypoint"], "StopSignal": "SIGTERM",
    },
    "website-api": {
        "User": "82:82", "WorkingDir": "/srv/app", "Entrypoint": None,
        "Cmd": ["idle"], "StopSignal": "SIGTERM",
    },
    "llm-api": {
        "User": "10001:10001", "WorkingDir": "/srv/app",
        "Entrypoint": ["llm-api-entrypoint"], "Cmd": ["idle"], "StopSignal": "SIGTERM",
    },
    "db": {"User": "999:999", "Entrypoint": ["db-entrypoint"], "Cmd": ["mariadbd"]},
    "aws-emulator": {
        "User": "10001:10001", "Entrypoint": ["aws-emulator-entrypoint"],
        "Cmd": ["python", "-m", "ministack"],
    },
}
VOLUMES: Final[Mapping[str, frozenset[str]]] = {
    "web": frozenset({"/tmp"}),
    "website-api": frozenset({"/tmp"}),
    "llm-api": frozenset({"/tmp"}),
    "db": frozenset({"/tmp", "/run/mysqld", "/var/lib/mysql"}),
}
PORTS: Final[Mapping[str, int]] = {
    "web": 8080, "website-api": 8080, "llm-api": 8000, "db": 3306, "aws-emulator": 4566,
}
IMAGE_ENVIRONMENT: Final[Mapping[str, Mapping[str, str]]] = {
    "llm-api": {"PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1"},
    "db": {"MARIADB_ROOT_HOST": "localhost"},
    "aws-emulator": {"SERVICES": "bedrock-runtime", "IOT_MTLS_ENABLED": "0"},
}
BUILD_TOOLS: Final[tuple[str, ...]] = (
    "gcc", "g++", "cc", "c++", "clang", "tcc", "make", "gmake", "cmake", "ninja", "autoconf",
    "automake", "ld", "as", "rustc", "cargo", "go", "pkgconf", "pkg-config", "re2c",
    "dpkg-buildpackage", "phpize", "php-config", "pecl", "pear", "peardev",
    "docker-php-ext-install", "docker-php-ext-configure", "docker-php-ext-enable",
    "docker-php-source", "pip", "pip3", "pip3.14", "easy_install",
)
STAGE_IMAGES: Final[Mapping[str, str]] = {
    "php-extensions": "web",
    "php-base": "web",
    "llm-api-build": "llm-api",
}
PHP_INI_VALUES: Final[Mapping[str, str]] = {
    "display_errors": "Off",
    "log_errors": "On",
    "error_log": "/proc/self/fd/2",
    "expose_php": "Off",
    "allow_url_include": "Off",
    "zend.exception_ignore_args": "On",
}


def tearDownModule() -> None:
    helpers.remove_built_images()


def image_configuration(service: str) -> dict[str, Any]:
    result: subprocess.CompletedProcess[str] = support.run(
        ["docker", "image", "inspect", helpers.build_image(service)], check=True
    )
    configuration: dict[str, Any] = json.loads(result.stdout)[0]["Config"]
    return configuration


class ImageConfigurationTest(unittest.TestCase):
    configurations: ClassVar[dict[str, dict[str, Any]]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.configurations = {
            service: image_configuration(service) for service in support.DEV_SERVICES
        }

    def environment_of(self, service: str) -> dict[str, str]:
        return dict(entry.split("=", 1) for entry in self.configurations[service]["Env"])

    def test_each_image_has_its_designed_user_command_and_stop_signal(self) -> None:
        service: str
        expected: Mapping[str, Any]
        for service, expected in IMAGE_SETTINGS.items():
            with self.subTest(image=service):
                actual: dict[str, Any] = {
                    key: self.configurations[service].get(key) or None for key in expected
                }
                self.assertEqual(dict(expected), actual)

    def test_each_built_image_declares_its_designed_volumes(self) -> None:
        service: str
        volumes: frozenset[str]
        for service, volumes in VOLUMES.items():
            with self.subTest(image=service):
                self.assertEqual(volumes, set(self.configurations[service]["Volumes"]))

    def test_each_image_exposes_its_service_port_and_only_unprivileged_ports(self) -> None:
        service: str
        port: int
        for service, port in PORTS.items():
            with self.subTest(image=service):
                exposed: set[int] = {
                    int(entry.split("/")[0])
                    for entry in self.configurations[service]["ExposedPorts"]
                }
                self.assertIn(port, exposed)
                self.assertEqual(set(), {number for number in exposed if number < 1024})

    def test_each_image_carries_its_designed_healthcheck(self) -> None:
        service: str
        start_period: int
        command: str
        for service, (start_period, command) in HEALTHCHECKS.items():
            with self.subTest(image=service):
                self.assertEqual(
                    {
                        "Test": ["CMD-SHELL", command],
                        "Interval": 5_000_000_000,
                        "Timeout": 3_000_000_000,
                        "StartPeriod": start_period * 1_000_000_000,
                        "Retries": 12,
                    },
                    self.configurations[service]["Healthcheck"],
                )

    def test_each_image_sets_its_designed_environment_variables(self) -> None:
        service: str
        expected: Mapping[str, str]
        for service, expected in IMAGE_ENVIRONMENT.items():
            with self.subTest(image=service):
                actual: dict[str, str] = self.environment_of(service)
                self.assertEqual(dict(expected), {name: actual.get(name) for name in expected})

    def test_llm_api_image_searches_the_virtual_environment_first(self) -> None:
        self.assertTrue(
            self.environment_of("llm-api")["PATH"].startswith("/opt/venv/bin:")
        )

    def test_no_image_contains_a_local_address_region_endpoint_or_credential(self) -> None:
        service: str
        for service in support.DEV_SERVICES:
            with self.subTest(image=service):
                variables: dict[str, str] = self.environment_of(service)
                self.assertEqual(
                    [],
                    [
                        name
                        for name, value in variables.items()
                        if name.startswith("AWS_")
                        or name in ("BEDROCK_MODEL_ID", "LISTEN_ADDRESSES")
                        or helpers.DEFAULT_PREFIX in value
                    ],
                )

    def test_db_image_sets_no_database_user_or_password(self) -> None:
        self.assertEqual(
            [],
            [
                name
                for name in self.environment_of("db")
                if re.fullmatch(r"MARIADB_(?:DATABASE|USER|.*PASSWORD.*)", name)
            ],
        )


class ImageContentTest(unittest.TestCase):
    containers: ClassVar[dict[str, helpers.Container]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.containers = {}
        service: str
        for service in support.DEV_SERVICES:
            container: helpers.Container = helpers.Container(service, "600", entrypoint="sleep")
            cls.containers[service] = container
            cls.addClassCleanup(container.remove)

    def output(self, service: str, *command: str) -> str:
        result: subprocess.CompletedProcess[str] = self.containers[service].execute(*command)
        self.assertEqual(
            0, result.returncode, f"{service}: {' '.join(command)}\n{result.stderr}"
        )
        return result.stdout

    def assert_installed(self, service: str, source: str, target: str, mode: str) -> None:
        self.assertEqual(f"{mode}\n", self.output(service, "stat", "-c", "%a", target))
        self.assertEqual(helpers.read(source), self.output(service, "cat", target))

    def test_each_installed_script_is_the_repository_file_and_executable(self) -> None:
        service: str
        scripts: Mapping[str, str]
        for service, scripts in helpers.SERVICE_SCRIPTS.items():
            name: str
            source: str
            for name, source in scripts.items():
                with self.subTest(image=service, script=name):
                    self.assert_installed(service, source, f"/usr/local/bin/{name}", "755")

    def test_each_installed_script_parses_with_the_interpreter_of_its_image(self) -> None:
        service: str
        scripts: Mapping[str, str]
        for service, scripts in helpers.SERVICE_SCRIPTS.items():
            name: str
            source: str
            for name, source in scripts.items():
                with self.subTest(image=service, script=name):
                    result: subprocess.CompletedProcess[str] = self.containers[service].execute(
                        helpers.SHELL_SCRIPTS[source], "-n", f"/usr/local/bin/{name}"
                    )
                    self.assertEqual((0, ""), (result.returncode, result.stderr))

    def test_each_configuration_file_is_the_repository_file_with_mode_0644(self) -> None:
        installed: tuple[tuple[str, str, str], ...] = (
            ("web", "docker/web/nginx.conf.template", "/etc/web/nginx.conf.template"),
            ("web", "docker/web/php-fpm.conf", "/etc/web/php-fpm.conf"),
            ("web", "docker/php/php.ini", "/usr/local/etc/php/conf.d/zz-htzshop.ini"),
            ("website-api", "docker/php/php.ini", "/usr/local/etc/php/conf.d/zz-htzshop.ini"),
        )
        service: str
        source: str
        target: str
        for service, source, target in installed:
            with self.subTest(image=service, file=target):
                self.assert_installed(service, source, target, "644")

    def test_each_healthcheck_command_parses_with_the_shell_of_its_image(self) -> None:
        service: str
        for service in support.DEV_SERVICES:
            with self.subTest(image=service):
                command: str = image_configuration(service)["Healthcheck"]["Test"][1]
                result: subprocess.CompletedProcess[str] = self.containers[service].execute(
                    "sh", "-n", "-c", command
                )
                self.assertEqual((0, ""), (result.returncode, result.stderr))

    def test_each_dockerfile_run_command_parses_with_the_shell_of_its_stage(self) -> None:
        commands: list[helpers.Instruction] = [
            entry for entry in helpers.dockerfile_instructions() if entry.keyword == "RUN"
        ]
        self.assertTrue(commands, "expected RUN instructions")
        entry: helpers.Instruction
        for entry in commands:
            with self.subTest(stage=entry.stage):
                service: str = STAGE_IMAGES.get(entry.stage, entry.stage)
                result: subprocess.CompletedProcess[str] = self.containers[service].execute(
                    "sh", "-n", "-c", entry.arguments
                )
                self.assertEqual((0, ""), (result.returncode, result.stderr))

    def test_every_inline_sandbox_snippet_shell_accepts_posix_dash_syntax(self) -> None:
        snippets: list[str] = re.findall(
            r"\bsh -c(?:\s|\\\n)+'([^']*)'", helpers.read("scripts/start-sandbox.sh")
        )
        self.assertTrue(snippets, "expected inline snippets")
        service: str
        for service in ("db", "web"):
            snippet: str
            for snippet in snippets:
                with self.subTest(shell_of=service, snippet=snippet.strip()[:60]):
                    result: subprocess.CompletedProcess[str] = self.containers[service].execute(
                        "sh", "-n", "-c", snippet
                    )
                    self.assertEqual((0, ""), (result.returncode, result.stderr))

    def test_check_listening_awk_program_runs_without_error_in_each_image(self) -> None:
        service: str
        for service in support.DEV_SERVICES:
            with self.subTest(image=service):
                result: subprocess.CompletedProcess[str] = self.containers[service].execute(
                    "check-listening", "65000"
                )
                self.assertEqual((1, ""), (result.returncode, result.stderr))

    def test_web_directories_hold_only_the_empty_public_directory(self) -> None:
        self.assertEqual(
            "/srv/app/public\n", self.output("web", "find", "/srv/app", "-mindepth", "1")
        )

    def test_each_other_code_location_exists_and_is_empty(self) -> None:
        locations: tuple[tuple[str, str], ...] = (
            ("website-api", "/srv/app"),
            ("llm-api", "/srv/app"),
            ("db", "/srv/app"),
            ("db", "/docker-entrypoint-initdb.d"),
            ("aws-emulator", "/srv/app"),
        )
        service: str
        path: str
        for service, path in locations:
            with self.subTest(image=service, path=path):
                self.output(service, "test", "-d", path)
                self.assertEqual("", self.output(service, "find", path, "-mindepth", "1"))

    def test_no_image_contains_a_build_tool_on_its_path(self) -> None:
        probe: str = 'for tool in "$@"; do command -v "$tool" || true; done'
        service: str
        for service in support.DEV_SERVICES:
            with self.subTest(image=service):
                self.assertEqual(
                    "", self.output(service, "sh", "-c", probe, "sh", *BUILD_TOOLS)
                )

    def test_php_images_keep_no_source_archive_headers_or_installer_library(self) -> None:
        probe: str = (
            "ls -d /usr/src/php.tar.xz* /usr/local/include/php 2> /dev/null; "
            "find /usr/local/lib/php -mindepth 1 -maxdepth 1 ! -name extensions"
        )
        service: str
        for service in ("web", "website-api"):
            with self.subTest(image=service):
                result: subprocess.CompletedProcess[str] = self.containers[service].execute(
                    "sh", "-c", probe
                )
                self.assertEqual("", result.stdout)

    def test_llm_api_image_has_neither_pip_nor_ensurepip_in_any_interpreter(self) -> None:
        probe: str = (
            "import importlib.util as util; "
            "print(util.find_spec('pip'), util.find_spec('ensurepip'))"
        )
        interpreter: str
        for interpreter in ("/opt/venv/bin/python", "/usr/local/bin/python"):
            with self.subTest(interpreter=interpreter):
                self.assertEqual(
                    "None None\n", self.output("llm-api", interpreter, "-c", probe)
                )

    def test_llm_api_virtual_environment_holds_exactly_the_pinned_packages(self) -> None:
        probe: str = (
            "import importlib.metadata as metadata; "
            "print('\\n'.join(sorted(f'{entry.name}=={entry.version}' "
            "for entry in metadata.distributions())))"
        )
        pinned: list[str] = re.findall(
            r"^([\w.-]+==[\w.]+)", helpers.read("docker/llm-api/requirements.txt"), re.MULTILINE
        )
        self.assertEqual(
            sorted(pinned),
            self.output("llm-api", "/opt/venv/bin/python", "-c", probe).split(),
        )


class PhpConfigurationTest(unittest.TestCase):
    containers: ClassVar[dict[str, helpers.Container]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.containers = {}
        service: str
        for service in ("web", "website-api"):
            container: helpers.Container = helpers.Container(service, "600", entrypoint="sleep")
            cls.containers[service] = container
            cls.addClassCleanup(container.remove)

    def php(self, service: str, *arguments: str) -> subprocess.CompletedProcess[str]:
        return self.containers[service].execute("php", *arguments)

    def test_php_ini_parses_into_exactly_the_designed_settings(self) -> None:
        script: str = (
            "echo json_encode(parse_ini_file("
            "'/usr/local/etc/php/conf.d/zz-htzshop.ini', false, INI_SCANNER_RAW));"
        )
        service: str
        for service in self.containers:
            with self.subTest(image=service):
                result: subprocess.CompletedProcess[str] = self.php(service, "-r", script)
                self.assertEqual((0, ""), (result.returncode, result.stderr))
                self.assertEqual(dict(PHP_INI_VALUES), json.loads(result.stdout))

    def test_php_starts_without_any_configuration_or_extension_message(self) -> None:
        service: str
        for service in self.containers:
            with self.subTest(image=service):
                result: subprocess.CompletedProcess[str] = self.php(
                    service, "-d", "display_startup_errors=1", "-d", "error_reporting=-1",
                    "-r", "",
                )
                self.assertEqual(
                    (0, "", ""), (result.returncode, result.stdout, result.stderr)
                )

    def test_php_reads_the_project_ini_and_the_mysqli_ini(self) -> None:
        service: str
        for service in self.containers:
            with self.subTest(image=service):
                listing: str = self.php(service, "--ini").stdout
                self.assertIn("zz-htzshop.ini", listing)
                self.assertIn("docker-php-ext-mysqli.ini", listing)

    def test_designed_values_are_effective_in_php(self) -> None:
        script: str = (
            "foreach (array_slice($argv, 1) as $name) "
            "{ echo $name, '=', ini_get($name), PHP_EOL; }"
        )
        effective: dict[str, str] = {
            name: {"On": "1", "Off": ""}.get(value, value)
            for name, value in PHP_INI_VALUES.items()
        }
        service: str
        for service in self.containers:
            with self.subTest(image=service):
                output: str = self.php(service, "-r", script, "--", *effective).stdout
                actual: dict[str, str] = dict(
                    line.split("=", 1) for line in output.splitlines()
                )
                self.assertEqual(
                    effective,
                    {name: "" if value == "0" else value for name, value in actual.items()},
                )

    def test_designed_values_are_effective_in_php_fpm(self) -> None:
        result: subprocess.CompletedProcess[str] = self.containers["web"].execute(
            "php-fpm", "-i"
        )
        self.assertEqual(0, result.returncode, result.stderr)
        name: str
        value: str
        for name, value in PHP_INI_VALUES.items():
            with self.subTest(setting=name):
                self.assertIn(f"\n{name} => {value} => {value}\n", result.stdout)


class WebServerConfigurationTest(unittest.TestCase):
    default: ClassVar[helpers.Container]
    listed: ClassVar[helpers.Container]

    @classmethod
    def setUpClass(cls) -> None:
        cls.default = cls.start_web()
        cls.listed = cls.start_web(
            ("--env", "LISTEN_ADDRESSES=127.0.0.1 127.0.0.2")
        )

    @classmethod
    def start_web(cls, options: Sequence[str] = ()) -> helpers.Container:
        container: helpers.Container = helpers.Container("web", options=options)
        cls.addClassCleanup(container.remove)
        deadline: float = time.monotonic() + 30
        while container.execute(
            "sh", "-c", "test -s /tmp/nginx.pid && test -s /tmp/php-fpm.pid"
        ).returncode != 0:
            if time.monotonic() > deadline:
                raise AssertionError(
                    f"expected nginx and PHP-FPM to start within 30 s:\n{container.logs()}"
                )
            time.sleep(0.5)
        return container

    def nginx(self, container: helpers.Container, mode: str) -> subprocess.CompletedProcess[str]:
        result: subprocess.CompletedProcess[str] = container.execute(
            "nginx", mode, "-e", "/dev/stderr", "-c", "/tmp/nginx.conf"
        )
        self.assertEqual(0, result.returncode, result.stderr)
        return result

    def main_configuration(self, container: helpers.Container) -> list[str]:
        dump: str = self.nginx(container, "-T").stdout
        section: str = dump.split("# configuration file /tmp/nginx.conf:\n", 1)[1]
        main: str = section.split("# configuration file ", 1)[0]
        return [line.strip() for line in main.splitlines() if line.strip()]

    def test_rendered_nginx_configuration_passes_the_test_without_warnings(self) -> None:
        container: helpers.Container
        for container in (self.default, self.listed):
            with self.subTest(container=container.name):
                messages: str = self.nginx(container, "-t").stderr
                self.assertIn("syntax is ok", messages)
                self.assertIn("test is successful", messages)
                self.assertNotRegex(messages, r"\[(?:warn|error|emerg|alert|crit)\]")

    def test_without_listen_setting_nginx_listens_on_all_addresses(self) -> None:
        listens: list[str] = [
            line for line in self.main_configuration(self.default) if line.startswith("listen ")
        ]
        self.assertEqual(["listen 0.0.0.0:8080;"], listens)

    def test_each_listen_address_becomes_one_listen_directive(self) -> None:
        lines: list[str] = self.main_configuration(self.listed)
        self.assertEqual(
            ["listen 127.0.0.1:8080;", "listen 127.0.0.2:8080;"],
            [line for line in lines if line.startswith("listen ")],
        )
        self.assertNotIn("__LISTEN__", "\n".join(lines))

    def test_nginx_configuration_contains_every_designed_directive(self) -> None:
        lines: list[str] = self.main_configuration(self.default)
        directive: str
        for directive in (
            "worker_processes 2;",
            "pid /tmp/nginx.pid;",
            "error_log /dev/stderr warn;",
            "access_log /dev/stdout;",
            "server_tokens off;",
            "include /etc/nginx/mime.types;",
            "root /srv/app/public;",
            "index index.php index.html;",
            "try_files $uri $uri/ =404;",
            "try_files $uri =404;",
            "include /etc/nginx/fastcgi_params;",
            "fastcgi_param SCRIPT_FILENAME $document_root$fastcgi_script_name;",
            "fastcgi_pass unix:/tmp/php-fpm.sock;",
            "deny all;",
        ):
            with self.subTest(directive=directive):
                self.assertIn(directive, lines)

    def test_nginx_has_one_server_and_all_temporary_paths_under_tmp(self) -> None:
        lines: list[str] = self.main_configuration(self.default)
        self.assertEqual(1, lines.count("server {"))
        paths: dict[str, str] = dict(
            line.rstrip(";").split() for line in lines if "_temp_path " in line
        )
        self.assertEqual(
            {
                f"{kind}_temp_path"
                for kind in ("client_body", "proxy", "fastcgi", "uwsgi", "scgi")
            },
            set(paths),
        )
        self.assertEqual([], [path for path in paths.values() if not path.startswith("/tmp/")])

    def test_php_fpm_configuration_test_succeeds_with_the_designed_values(self) -> None:
        result: subprocess.CompletedProcess[str] = self.default.execute(
            "php-fpm", "-tt", "--fpm-config", "/etc/web/php-fpm.conf"
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("test is successful", result.stderr)
        self.assertNotRegex(result.stderr, r"\b(?:WARNING|ERROR|ALERT):")
        dumped: dict[str, str] = dict(
            re.findall(r"NOTICE:\s+([\w.]+) = (.+)", result.stderr)
        )
        expected: dict[str, str] = {
            "daemonize": "no",
            "listen": "/tmp/php-fpm.sock",
            "pm": "dynamic",
            "pm.max_children": "8",
            "pm.start_servers": "2",
            "pm.min_spare_servers": "1",
            "pm.max_spare_servers": "3",
            "clear_env": "no",
            "catch_workers_output": "yes",
            "decorate_workers_output": "no",
            "security.limit_extensions": ".php",
            "pid": "/tmp/php-fpm.pid",
            "error_log": "/proc/self/fd/2",
        }
        self.assertEqual(expected, {name: dumped.get(name) for name in expected})
        self.assertEqual(["www"], re.findall(r"NOTICE: \[(?!global)(\w+)\]", result.stderr))
