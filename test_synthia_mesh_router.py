import json
import tempfile
import unittest
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request
from unittest.mock import patch

import synthia_mesh_router as router


class MeshRouterTests(unittest.TestCase):
    def test_validate_endpoint_allows_local_and_private_ip_addresses(self):
        self.assertEqual(
            router.validate_endpoint("http://127.0.0.1:11434/"),
            "http://127.0.0.1:11434",
        )
        self.assertEqual(
            router.validate_endpoint("https://192.168.1.20:11434"),
            "https://192.168.1.20:11434",
        )

    def test_validate_endpoint_rejects_public_hosts_and_credentials(self):
        for endpoint in (
            "http://1.1.1.1:11434",
            "http://example.com:11434",
            "http://user:password@192.168.1.20:11434",
            "http://192.168.1.20:11434/api?token=x",
        ):
            with self.subTest(endpoint=endpoint):
                with self.assertRaises(ValueError):
                    router.validate_endpoint(endpoint)

    def test_load_config_checks_node_endpoints(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nodes.json"
            path.write_text(
                json.dumps(
                    {
                        "namespace": "test",
                        "nodes": [
                            {
                                "name": "external",
                                "role": "model",
                                "endpoint": "http://8.8.8.8:11434",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "local or private"):
                router.load_config(path)

    @patch("synthia_mesh_router.check_node")
    @patch("synthia_mesh_router._request_json")
    def test_route_falls_back_after_generation_error(self, request_json, check_node):
        nodes = [
            {
                "name": "first",
                "role": "primary",
                "endpoint": "http://127.0.0.1:11434",
            },
            {
                "name": "second",
                "role": "backup",
                "endpoint": "http://127.0.0.1:11435",
            },
        ]
        check_node.side_effect = [
            {
                "status": "ONLINE",
                "synthia_models": ["synthia-siq-xyz:model"],
                "endpoint": nodes[0]["endpoint"],
            },
            {
                "status": "ONLINE",
                "synthia_models": ["synthia-siq-xyz:model"],
                "endpoint": nodes[1]["endpoint"],
            },
        ]
        request_json.side_effect = [
            URLError("unavailable"),
            {"response": "  routed  "},
        ]

        result = router.route_prompt(nodes, "synthia-siq-xyz:model", "hello")

        self.assertEqual(result["routed_node"], "second")
        self.assertEqual(result["response"], "routed")
        self.assertEqual(request_json.call_count, 2)

    def test_bearer_token_is_sent_in_authorization_header(self):
        headers = router._headers("local-secret")
        request = Request("http://127.0.0.1:11434/api/tags", headers=headers)
        self.assertEqual(request.get_header("Authorization"), "Bearer local-secret")

    def test_check_node_reports_network_failure_without_raising(self):
        node = {
            "name": "offline",
            "role": "worker",
            "endpoint": "http://127.0.0.1:11434",
        }
        with patch(
            "synthia_mesh_router._request_json", side_effect=URLError("offline")
        ):
            result = router.check_node(node)
        self.assertEqual(result["status"], "OFFLINE (URLError)")
        self.assertIn("offline", result["error"])


if __name__ == "__main__":
    unittest.main()
