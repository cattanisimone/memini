import json
import os
from pathlib import Path
import plistlib
import sys
import tempfile
import unittest

from secondbrain.supervisor import configure, private_settings


class LaunchAgentsTest(unittest.TestCase):
    def test_plists_keep_secrets_external_and_cadences_independent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "jobs.json"
            config.write_text(json.dumps({"SECRET_VALUE": "do-not-export"}), encoding="utf-8")
            os.chmod(config, 0o600)
            configure(config, root / "state", root / "agents", {"dreamer": 45, "indexer": 17})
            for job, interval in [("dreamer", 45), ("indexer", 17)]:
                raw = (root / "agents" / f"com.memini.{job}.plist").read_bytes()
                self.assertNotIn(b"do-not-export", raw)
                entry = plistlib.loads(raw)
                self.assertEqual(interval, entry["StartInterval"])
                self.assertEqual([sys.executable, "-m", "secondbrain.supervisor", "run", job],
                                 entry["ProgramArguments"][:5])

    def test_rejects_world_readable_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "jobs.json"
            config.write_text("{}", encoding="utf-8")
            os.chmod(config, 0o644)
            with self.assertRaisesRegex(ValueError, "0600"):
                private_settings(config)
