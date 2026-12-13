import subprocess
import sys
import tempfile
import argparse
import io
import json
from pathlib import Path
import unittest
from zipfile import ZipFile

from scripts.build_chatgpt_plugin import build_plugin


ROOT = Path(__file__).resolve().parents[1]
SKILLS = ("brain-memory", "brain-raw-intake", "brain-ideas")


class ChatGPTPluginTests(unittest.TestCase):
    def test_skills_only_zip_is_reproducible_and_contains_only_declared_files(self):
        data = build_plugin(ROOT)
        self.assertEqual(data, build_plugin(ROOT))
        with ZipFile(io.BytesIO(data)) as archive:
            icon = "assets/second-brain-icon.png"
            members = ["plugin.json", icon, *(f"skills/{name}/SKILL.md" for name in SKILLS)]
            self.assertCountEqual(archive.namelist(), members)
            self.assertIsNone(archive.testzip())
            manifest = json.loads(archive.read("plugin.json"))
            self.assertNotIn("apps", manifest["extensions"]["com.openai"])
            interface = manifest["extensions"]["com.openai"]["interface"]
            for field in ("composerIcon", "logo"):
                self.assertEqual(interface[field], "./" + icon)
            image = archive.read(icon)
            self.assertEqual(image, (ROOT / "src/secondbrain/ui/second-brain-icon.png").read_bytes())
            self.assertEqual(image[:8], b"\x89PNG\r\n\x1a\n")
            width = int.from_bytes(image[16:20], "big")
            height = int.from_bytes(image[20:24], "big")
            self.assertEqual(width, height)
            self.assertTrue(48 <= width <= 4096)
            for name in SKILLS:
                member = f"skills/{name}/SKILL.md"
                self.assertEqual(archive.read(member), (ROOT / member).read_bytes())
                frontmatter, body = archive.read(member).decode().split("---\n", 2)[1:]
                self.assertIn(f"name: {name}\n", frontmatter)
                self.assertIn("description: ", frontmatter)
                self.assertTrue(body.strip())

    def test_registered_app_uses_workspace_mapping(self):
        app_id = "asdk_app_a123"
        self.assertEqual(build_plugin(ROOT, app_id), build_plugin(ROOT, "plugin_" + app_id))
        with ZipFile(io.BytesIO(build_plugin(ROOT, app_id))) as archive:
            manifest = json.loads(archive.read("plugin.json"))
            self.assertEqual(manifest["extensions"]["com.openai"]["apps"], "./.app.json")
            mapping = json.loads(archive.read(".app.json"))
            self.assertEqual(mapping, {"apps": {"brain": {"id": app_id, "required": True}}})

    def test_endpoint_and_empty_id_are_rejected(self):
        for value in ("", "asdk_app_", "https://example.invalid/mcp"):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                build_plugin(ROOT, value)

    def test_cli_writes_private_archive_once(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "memini.zip"
            command = [sys.executable, str(ROOT / "scripts/build_chatgpt_plugin.py"), str(output)]
            subprocess.run(command, check=True, capture_output=True)
            self.assertEqual(output.stat().st_mode & 0o077, 0)
            self.assertEqual(output.read_bytes(), build_plugin(ROOT))
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
            self.assertEqual(output.read_bytes(), build_plugin(ROOT))
