import json
from pathlib import Path
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import registry


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.data = Path(self.tmp) / "projects"
        self.palette = Path(self.tmp) / "colors.toml"
        self.enterContext(patch.object(registry, "THEME_COLORS", self.palette))
        self.enterContext(patch.object(registry, "DATA", self.data))
        registry.initialize()

    def save(self, **options):
        return registry.save({"name": "Work", "id": "", "color": "#3f9eda", **options})

    def image(self, fmt, size="32x512"):
        path = Path(self.tmp) / ("picture #1." + fmt)
        subprocess.run(["/usr/bin/magick", "-size", size, "xc:orange", str(path)], check=True)
        return path

    def test_defaults_once_and_creation_order(self):
        items = registry.records()
        self.assertEqual([row["name"] for row in items], ["Facet A", "Facet B", "Facet C"])
        self.assertEqual([row["id"] for row in items], list("abc"))
        for path in [self.data, self.data / "a", self.data / "a/home", self.data / "a/profile"]:
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700)
        new = self.save()
        self.assertRegex(new["id"], "^[a-f0-9]{16}$")
        self.assertEqual(new["color"], "#3F9EDA")
        items[0] = self.save(id="a", name="New name")
        registry.initialize()
        self.assertEqual(registry.records(), [*items, new])

    def test_old_examples_renamed_once_without_overwriting_custom_profiles(self):
        a = self.save(id="a", name="Project Apollo", theme="sample-night", logo=self.image("png").as_uri())
        b = self.save(id="b", name="Project B", theme="daylight")
        c = self.save(id="c", name="Project C")
        other = self.save(name="facet c")
        marker = self.data / ".initialized"
        marker.write_bytes(b"1\n")
        registry.initialize()
        self.assertEqual(registry.records(), [a, dict(b, name="Facet B"), c, other])
        self.save(id="b", name="Project B")
        registry.initialize()
        self.assertEqual(registry.records()[1]["name"], "Project B")

    def test_palette_colors_seeded_once_with_individual_fallback(self):
        fallback = ["#7AA2F7", "#9ECE6A", "#BB9AF7"]
        self.assertEqual([r["color"] for r in registry.records()], fallback)
        for i, (palette, expected) in enumerate([
            ('blue="#abcdef"\ngreen="#123456"\nmagenta="#fedcba"', ["#ABCDEF", "#123456", "#FEDCBA"]),
            ('blue="#abc123"\ngreen="not a color"', ["#ABC123", *fallback[1:]]),
            ('bad toml', fallback),
        ]):
            with self.subTest(palette=palette), patch.object(registry, "DATA", Path(self.tmp) / str(i)):
                self.palette.write_text(palette)
                registry.initialize()
                self.palette.write_text('blue="#000000"')
                registry.initialize()
                self.assertEqual([r["color"] for r in registry.records()], expected)

    def test_theme_default_backward_compatibility_and_edits(self):
        self.assertTrue(all(row["theme"] == "" for row in registry.records()))
        path = self.data / "b/profile/profile.json"
        legacy = json.loads(path.read_text())
        del legacy["theme"]
        path.write_text(json.dumps(legacy))
        self.assertEqual(registry.records()[1]["theme"], "")
        item = self.save(theme="catppuccin-mocha_2")
        self.assertEqual(item["theme"], "catppuccin-mocha_2")
        self.save(id=item["id"], name="Updated")
        self.assertEqual(registry.records()[-1]["theme"], item["theme"])
        self.assertEqual(self.save(id=item["id"], theme="")["theme"], "")

    def test_theme_slug_validation(self):
        for theme in [1, False, None, "Upper", "../foo", "-bad", "a\n", "a" * 65]:
            with self.subTest(theme=theme), self.assertRaisesRegex(ValueError, "^invalid$"):
                self.save(theme=theme)
        self.assertEqual(len(registry.records()), 3)
        self.assertEqual(self.save(theme="1" * 64)["theme"], "1" * 64)

    def test_archiving_all_preserves_homes_logos_and_order(self):
        self.save(id="b", logo=self.image("png").as_uri())
        private = self.data / "b/home/private"
        private.write_text("project-only")
        before = registry.records()
        for row in before:
            registry.archive(row["id"])
        registry.initialize()
        self.assertEqual(registry.records(), [dict(row, archived=True) for row in before])
        self.assertEqual(private.read_text(), "project-only")
        for row in before:
            registry.restore(row["id"])
        self.assertEqual(registry.records(), before)
        self.assertEqual(private.read_text(), "project-only")

    def test_literal_markup_and_names(self):
        markup = '<img src="https://example.invalid"/>'
        self.save(name=markup)
        self.assertEqual(registry.records()[-1]["name"], markup)
        for name in ["  ", None, "name\t", "line\nbreak", "a\u202eb", "a\u2067b",
                     "x" * 41, "FACET a ", "a\x00b"]:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "^invalid$"):
                self.save(name=name)
        self.save(name="Été")
        with self.assertRaisesRegex(ValueError, "^invalid$"):
            self.save(name="E\u0301te\u0301")

    def test_untrusted_ids_and_colors(self):
        for key in ["../a", "./a", "/tmp", "a/home", "ac", 1, None]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "^invalid$"):
                self.save(id=key)
        for color in ["red", "#abc", "red; echo", "#aaaaffff", None]:
            with self.subTest(color=color), self.assertRaisesRegex(ValueError, "^invalid$"):
                self.save(color=color)
        self.assertEqual(len(registry.records()), 3)

    def test_images_converted_resized_retained(self):
        folder = self.data / "b/profile"
        old = []
        for fmt in ("png", "jpeg", "webp"):
            row = self.save(id="b", logo=self.image(fmt).as_uri())
            logo = json.loads((folder / "profile.json").read_text())["logo"]
            self.assertRegex(logo, r"^logo-[0-9a-f]{64}\.png$")
            image = folder / logo
            self.assertEqual(row["logo"], image.as_uri())
            raw = image.read_bytes()
            self.assertTrue(raw.startswith(registry.PNG))
            self.assertEqual(struct.unpack(">II", raw[16:24]), (16, 256))
            old.append((image, raw))
            self.assertEqual(registry.save(row), row)
        self.assertEqual(self.save(id="b", logo="")["logo"], "")
        for path, raw in old:
            self.assertEqual(path.read_bytes(), raw)

    def test_reject_invalid_images_without_changing_profiles(self):
        before = registry.records()
        src = self.image("png")
        home = self.data / "b/home"
        (home / "logo.png").write_bytes(src.read_bytes())
        link = Path(self.tmp) / "link.png"
        link.symlink_to(src)
        fake = Path(self.tmp) / "fake.png"
        fake.write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg"/>')
        huge = Path(self.tmp) / "huge.png"
        with huge.open("wb") as f:
            f.write(src.read_bytes())
            f.truncate(registry.MAX_IMAGE + 1)
        for url in [None, "https://example.invalid/image.png", "file://host/path",
                    "file:///dev/null", link.as_uri(), fake.as_uri(), huge.as_uri(),
                    (home / "logo.png").as_uri(), self.image("webp", "4097x1").as_uri()]:
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "^badLogo$"):
                self.save(logo=url)
        self.assertEqual(registry.records(), before)

    def test_symlinked_profile_cannot_redirect_writes(self):
        target = self.data / "a/profile/profile.json"
        before = target.read_bytes()
        invalid = self.data / "0123456789abcdef"
        invalid.symlink_to(self.data / "a")
        with self.assertRaises(ValueError):
            registry.archive(invalid.name)
        self.assertEqual(target.read_bytes(), before)
        self.assertEqual(len(registry.records()), 3)


if __name__ == "__main__":
    unittest.main()
