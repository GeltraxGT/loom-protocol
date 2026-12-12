import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


class TestDemo(unittest.TestCase):
    def test_files_exist(self):
        for path in ("index.html", os.path.join("web", "index.html"),
                     os.path.join("web", "loom.js")):
            self.assertTrue(os.path.exists(os.path.join(ROOT, path)), path)

    def test_root_redirects_to_web(self):
        self.assertIn("web/", read("index.html"))

    def test_no_external_resources(self):
        for content in (read("index.html"), read("web", "index.html"),
                        read("web", "loom.js")):
            self.assertNotRegex(content, r"https?://")
            self.assertNotRegex(content, r"(?:src|href)\s*=\s*['\"]//")
            self.assertNotIn("@import", content)
            self.assertNotIn("url(", content.replace("url=web/", ""))

    def test_honest_label_and_loading_state(self):
        html = read("web", "index.html")
        self.assertIn("In-browser simulation", html)
        self.assertIn("not a real scheduler or benchmark", html)
        self.assertIn('id="loading"', html)
        self.assertIn("loading the simulation", html)

    def test_controls_and_counters_in_words(self):
        html = read("web", "index.html")
        for needle in ("plain", "twill", "satin", "Play", "Step one pick",
                       "Break a warp thread", "Inject tension fault",
                       "picks woven", "jobs done", "defects",
                       "broken warp threads", "never colour alone"):
            self.assertIn(needle, html)

    def test_keyboard_and_reduced_motion(self):
        html, js = read("web", "index.html"), read("web", "loom.js")
        self.assertIn("prefers-reduced-motion", html)
        self.assertIn("prefers-reduced-motion", js)
        self.assertIn("keydown", js)
        self.assertIn('tabindex="0"', html)
        self.assertIn("aria-live", html)

    def test_canvas_loom_model(self):
        js = read("web", "loom.js")
        for needle in ("draftRows", "shed", "broken", "tension", "defect"):
            self.assertIn(needle, js)


if __name__ == "__main__":
    unittest.main()
