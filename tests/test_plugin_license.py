"""Keep plugin metadata in step with the distributed license."""

import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class PluginLicenseTests(unittest.TestCase):
    def test_manifest_and_skill_use_the_project_license(self):
        manifest = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["license"], "LicenseRef-MIT-NON-AI")
        license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT NON-AI License", license_text)
        self.assertEqual(license_text,
                         (ROOT / "skills" / manifest["name"] / "LICENSE").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
