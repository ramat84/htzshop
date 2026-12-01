from __future__ import annotations

import unittest

import support
from syntax import helpers

NETWORK_PEERS: dict[str, set[str]] = {
    "edge": {"web"},
    "web_llm": {"web", "llm-api"},
    "llm_api": {"llm-api", "website-api"},
    "api_db": {"website-api", "db"},
    "llm_upstream": {"llm-api"},
}
RUNSC_OPTIONS = ("-f", "docker-compose.yml", "-f", "docker-compose.runsc.yml")


class ComposeConfigTests(unittest.TestCase):
    def test_default_four_service_stack_has_no_special_runtime_or_profiles(self) -> None:
        services = helpers.rendered(dev=False)["services"]
        self.assertEqual(set(support.SERVICES), set(services))
        for name, service in services.items():
            with self.subTest(service=name):
                self.assertNotIn("runtime", service)
                self.assertNotIn("profiles", service)
                self.assertEqual(name, service["build"]["target"])

    def test_only_shop_publishes_default_loopback_port(self) -> None:
        services = helpers.rendered(dev=False)["services"]
        self.assertEqual({"web"}, {name for name, service in services.items() if service.get("ports")})
        self.assertEqual(
            [{"mode": "ingress", "host_ip": "127.0.0.1", "target": 8080,
              "published": "8080", "protocol": "tcp"}],
            services["web"]["ports"],
        )

    def test_networks_each_have_only_their_documented_peers(self) -> None:
        config = helpers.rendered(dev=False)
        self.assertEqual(set(NETWORK_PEERS), set(config["networks"]))
        for network, expected in NETWORK_PEERS.items():
            with self.subTest(network=network):
                self.assertEqual(expected, {
                    name for name, service in config["services"].items()
                    if network in service["networks"]
                })
                if network in {"web_llm", "llm_api", "api_db"}:
                    self.assertTrue(config["networks"][network]["internal"])
                    self.assertEqual("isolated", config["networks"][network]["driver_opts"][
                        "com.docker.network.bridge.gateway_mode_ipv4"
                    ])

    def test_dev_isolates_upstream_and_keeps_four_services(self) -> None:
        config = helpers.rendered(dev=True)
        self.assertEqual(set(support.SERVICES), set(config["services"]))
        self.assertTrue(config["networks"]["llm_upstream"]["internal"])
        self.assertEqual("keyword", config["services"]["llm-api"]["environment"]["LLM_PROVIDER"])

    def test_runsc_is_explicit_and_uses_read_only_resolver_file(self) -> None:
        services = helpers.rendered(
            dev=False, settings={"LLM_API_RESOLV_CONF": "/example/selected resolver"},
            global_options=RUNSC_OPTIONS,
        )["services"]
        self.assertEqual({"runsc"}, {item["runtime"] for item in services.values()})
        self.assertEqual(
            [{"type": "bind", "source": "/example/selected resolver", "target": "/etc/resolv.conf",
              "read_only": True, "bind": {"create_host_path": False}}],
            services["llm-api"]["volumes"],
        )

    def test_listeners_start_only_after_their_direct_dependency_is_healthy(self) -> None:
        services = helpers.rendered(dev=False)["services"]
        dependencies = {"web": "llm-api", "llm-api": "website-api", "website-api": "db"}
        for client, server in dependencies.items():
            with self.subTest(client=client):
                self.assertEqual({server}, set(services[client]["depends_on"]))
                self.assertEqual("service_healthy", services[client]["depends_on"][server]["condition"])

    def test_dotenv_override_resolves_port_subnet_and_internal_addresses(self) -> None:
        services = helpers.rendered(
            dev=False,
            env_file_lines=("WEB_PORT=18240", "SUBNET_PREFIX=10.239", "HTZSHOP_BASE_PATH='/search-shop'"),
            settings={"WEB_PORT": "18241"},
        )["services"]
        self.assertEqual("18241", services["web"]["ports"][0]["published"])
        self.assertEqual("/search-shop", services["web"]["environment"]["HTZSHOP_BASE_PATH"])
        self.assertEqual("10.239.1.10", services["web"]["environment"]["LISTEN_ADDRESSES"])
        self.assertEqual("10.239.2.11", services["llm-api"]["environment"]["LISTEN_ADDRESS"])

    def test_provider_configuration_only_reaches_llm_service(self) -> None:
        config = helpers.rendered(dev=False, env_file_lines=(
            "ANTHROPIC_API_KEY=local-test-key", "ANTHROPIC_MODEL=fake-model",
            "OPENAI_COMPATIBLE_API_KEY=another-local-test-key", "AWS_SECRET_ACCESS_KEY=old-key",
        ))
        llm = config["services"]["llm-api"]["environment"]
        self.assertEqual("local-test-key", llm["ANTHROPIC_API_KEY"])
        for name, service in config["services"].items():
            with self.subTest(service=name):
                environment = service["environment"]
                self.assertNotIn("AWS_SECRET_ACCESS_KEY", environment)
                if name != "llm-api":
                    self.assertNotIn("ANTHROPIC_API_KEY", environment)
                    self.assertNotIn("OPENAI_COMPATIBLE_API_KEY", environment)

    def test_reader_credentials_volume_is_private_and_api_mount_is_read_only(self) -> None:
        config = helpers.rendered(dev=False, settings={"DB_ROOT_PASSWORD": "local-root-fixture"})
        services = config["services"]
        mounted = {
            name: mount for name, service in services.items()
            for mount in service.get("volumes", []) if mount.get("source") == "db-reader"
        }
        self.assertEqual({"db", "website-api"}, set(mounted))
        self.assertTrue(mounted["website-api"].get("read_only", False))
        for name in ("web", "website-api", "llm-api"):
            self.assertNotIn("DB_ROOT_PASSWORD", services[name]["environment"])

    def test_compose_project_name_and_bind_settings_can_be_overridden(self) -> None:
        default = helpers.rendered(dev=False)
        override = helpers.rendered(dev=False, settings={
            "COMPOSE_PROJECT_NAME": "htzshop-test", "WEB_BIND_ADDRESS": "192.0.2.2", "WEB_PORT": "18080",
        })
        self.assertEqual("htzshop", default["name"])
        self.assertEqual("htzshop-test", override["name"])
        port = override["services"]["web"]["ports"][0]
        self.assertEqual(("192.0.2.2", "18080"), (port["host_ip"], port["published"]))

    def test_service_links_are_ipv4_isolated_and_only_edge_and_provider_have_gateways(self) -> None:
        config = helpers.rendered(dev=False)
        self.assertFalse(any(network.get("enable_ipv6") for network in config["networks"].values()))
        self.assertFalse(config["networks"]["edge"].get("internal", False))
        self.assertFalse(config["networks"]["llm_upstream"].get("internal", False))
        gateways = {
            (service_name, network_name)
            for service_name, service in config["services"].items()
            for network_name, network in service["networks"].items() if network.get("gw_priority")
        }
        self.assertEqual({("web", "edge"), ("llm-api", "llm_upstream")}, gateways)

    def test_runsc_dns_peer_entries_follow_overridden_subnet(self) -> None:
        services = helpers.rendered(
            dev=False, settings={"SUBNET_PREFIX": "10.239"}, global_options=RUNSC_OPTIONS,
        )["services"]
        self.assertEqual({
            "web": {"llm-api": "10.239.2.11"},
            "llm-api": {"website-api": "10.239.5.12"},
            "website-api": {"db": "10.239.6.13"},
        }, {
            name: helpers.name_value_map(service["extra_hosts"])
            for name, service in services.items() if "extra_hosts" in service
        })

    def test_named_volumes_remain_limited_to_data_and_reader_credentials(self) -> None:
        config = helpers.rendered(dev=False)
        self.assertEqual({"db-data", "db-reader"}, set(config["volumes"]))
        for name, service in config["services"].items():
            with self.subTest(service=name):
                mounts = {mount["target"] for mount in service.get("volumes", [])}
                self.assertNotIn("/var/run/docker.sock", mounts)
                paths = {item.partition(":")[0] for item in service["tmpfs"]}
                self.assertEqual({"/tmp", "/run/mysqld"} if name == "db" else {"/tmp"}, paths)
