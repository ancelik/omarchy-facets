import base64
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import projects
import registry


class ProjectUiTests(unittest.TestCase):
    def test_preview_is_a_local_png_and_does_not_change_profiles(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(registry, "DATA", tmp / "data"))
        before = projects.request("list", {})
        icon = tmp / "sample.png"
        subprocess.run(["/usr/bin/magick", "-size", "16x16", "xc:orange", str(icon)], check=True)
        result = projects.request("preview", {"logo": icon.as_uri()})
        self.assertTrue(result["png"].startswith("iVBORw0KGgo"))
        self.assertLess(len(base64.b64decode(result["png"])), 300000)
        with self.assertRaisesRegex(ValueError, "badLogo"):
            projects.request("preview", {"logo": "https://example.invalid/tracker"})
        self.assertEqual(before, projects.request("list", {}))

    def test_plain_text_and_no_project_values_in_tooltips(self):
        for file in [ROOT / "Facets.qml", ROOT / "Editor.qml"]:
            code = file.read_text()
            for tooltip in re.findall(r"tooltipText: (.*)", code):
                self.assertNotRegex(tooltip, r"record|name|modelData|logo|profile|payload")
                self.assertIn("strings.t(", tooltip)
            self.assertNotIn("Text.RichText", code)
            self.assertEqual(len(re.findall(r"\bText \{", code)), code.count("textFormat: Text.PlainText"))

    def test_language_catalogs(self):
        folder = ROOT / "i18n"
        expected = json.loads(Path("/usr/share/omarchy/default/i18n/locales.json").read_text())
        english = json.loads((folder / "en.json").read_text())
        self.assertEqual(english["title"], "Facets")
        self.assertNotRegex(" ".join(english.values()), r"(?i)\bprojects?\b")
        for language in expected:
            catalog = json.loads((folder / (language + ".json")).read_text())
            self.assertEqual(english.keys(), catalog.keys())
            self.assertTrue(all(isinstance(s, str) and s.strip() for s in catalog.values()))
