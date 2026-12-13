import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch


path = Path(__file__).resolve().parents[1] / "scripts" / "bootstrap_repositories.py"
spec = importlib.util.spec_from_file_location("repo_bootstrap", path)
bootstrap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bootstrap)


class BootstrapTests(unittest.TestCase):
    def test_create_privately_and_seed_idempotently(self):
        repos, content, created = {}, set(), []

        def api(endpoint, *, method="GET", body=None):
            if endpoint == "user":
                return {"login": "fixture"}
            if endpoint == "user/repos":
                self.assertTrue(body["private"])
                created.append(body["name"])
                key = "repos/fixture/" + body["name"]
                repos[key] = {"private": True, "owner": {"login": "fixture"}, "default_branch": "trunk"}
                return repos[key]
            if endpoint.endswith("/branches/trunk/rename"):
                repos[endpoint.split("/branches/")[0]]["default_branch"] = body["new_name"]
                return {}
            if method == "PUT":
                self.assertNotIn(endpoint, content)
                self.assertEqual(body["branch"], "main")
                content.add(endpoint)
                return {}
            return repos[endpoint]

        def lookup(endpoint):
            if endpoint.endswith("?ref=main"):
                return {} if endpoint.partition("?")[0] in content else None
            return repos.get(endpoint)

        with patch.object(bootstrap, "api", api), patch.object(bootstrap, "lookup", lookup):
            bootstrap.bootstrap("fixture")
            bootstrap.bootstrap("fixture")
            bootstrap.bootstrap("fixture", raw_name="work-raw", wiki_name="work-wiki")
            bootstrap.bootstrap("fixture", raw_name="work-raw", wiki_name="work-wiki")
        self.assertEqual(created, ["memini-raw", "memini-wiki", "work-raw", "work-wiki"])
        self.assertEqual(content, {
            "repos/fixture/memini-raw/contents/mcp/README.md",
            "repos/fixture/memini-wiki/contents/wiki/index.md",
            "repos/fixture/memini-wiki/contents/.brain/forget.json",
            "repos/fixture/work-raw/contents/mcp/README.md",
            "repos/fixture/work-wiki/contents/wiki/index.md",
            "repos/fixture/work-wiki/contents/.brain/forget.json",
        })

    def test_require_distinct_valid_names_before_requesting_github(self):
        with patch.object(bootstrap, "api") as api:
            with self.assertRaisesRegex(ValueError, "different repositories"):
                bootstrap.bootstrap("fixture", raw_name="work-raw", wiki_name="WORK-RAW")
            with self.assertRaisesRegex(ValueError, "invalid GitHub repository name"):
                bootstrap.bootstrap("fixture", raw_name="another/owner", wiki_name="work-wiki")
            api.assert_not_called()

    def test_public_existing_repository_gets_no_writes(self):
        with patch.object(bootstrap, "lookup", return_value={"private": False, "owner": {"login": "fixture"}}), \
             patch.object(bootstrap, "api", return_value={"login": "fixture"}) as api:
            with self.assertRaisesRegex(ValueError, "private"):
                bootstrap.bootstrap("fixture")
            api.assert_called_once_with("user")
