"""Guards for promises the skill makes: offline scripts, Python 3.8+, valid SKILL.md."""

import ast
import os
import re
import sys
import unittest

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(SKILL, "scripts")
NETWORK_MODULES = {"socket", "ssl", "urllib", "http", "ftplib", "smtplib", "poplib", "imaplib",
                   "telnetlib", "xmlrpc", "requests", "httpx", "aiohttp", "websocket", "websockets"}


def script_files():
    return sorted(os.path.join(SCRIPTS, f) for f in os.listdir(SCRIPTS) if f.endswith(".py"))


def imported_modules(path):
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read(), path)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            yield node.module.split(".")[0]


class Scripts(unittest.TestCase):
    def test_no_network_imports(self):
        for path in script_files():
            bad = set(imported_modules(path)) & NETWORK_MODULES
            self.assertFalse(bad, "%s imports network modules: %s" % (os.path.basename(path), bad))

    def test_python_38_syntax(self):
        for path in script_files():
            with open(path, encoding="utf-8") as fh:
                ast.parse(fh.read(), path, feature_version=(3, 8))

    @unittest.skipUnless(hasattr(sys, "stdlib_module_names"), "needs Python 3.10+")
    def test_no_script_shadows_stdlib(self):
        for path in script_files():
            name = os.path.splitext(os.path.basename(path))[0]
            self.assertNotIn(name, sys.stdlib_module_names,
                             "scripts/%s.py shadows the standard library" % name)


class SkillFolder(unittest.TestCase):
    def test_text_files_only(self):
        """The Gemini app rejects binary files in a skill upload, so the skill folder stays text-only.
        Binary test fixtures (FIT, .gz) are generated at test or eval time instead."""
        for root, dirs, files in os.walk(SKILL):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for f in files:
                path = os.path.join(root, f)
                with open(path, "rb") as fh:
                    data = fh.read()
                self.assertNotIn(b"\x00", data, "binary file in skill: %s" % os.path.relpath(path, SKILL))
                try:
                    data.decode("utf-8")
                except UnicodeDecodeError:
                    self.fail("non-UTF-8 file in skill: %s" % os.path.relpath(path, SKILL))
                self.assertFalse(f.startswith("."), "hidden file in skill: %s" % f)


class SkillMd(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(SKILL, "SKILL.md"), encoding="utf-8") as fh:
            self.text = fh.read()
        m = re.match(r"^---\n(.*?)\n---\n", self.text, re.S)
        self.assertIsNotNone(m, "SKILL.md needs YAML frontmatter")
        self.front = m.group(1)

    def field(self, key):
        m = re.search(r"^%s:\s*(.+)$" % key, self.front, re.M)
        self.assertIsNotNone(m, "frontmatter is missing %r" % key)
        return m.group(1).strip().strip('"')

    def test_name_matches_folder(self):
        name = self.field("name")
        self.assertEqual(name, os.path.basename(SKILL))
        self.assertRegex(name, r"^[a-z0-9]+(-[a-z0-9]+)*$")
        self.assertLessEqual(len(name), 64)

    def test_description_length(self):
        self.assertLessEqual(len(self.field("description")), 1024)

    def test_under_500_lines(self):
        self.assertLess(self.text.count("\n"), 500)

    def test_referenced_files_exist(self):
        for rel in set(re.findall(r"\b((?:references|scripts)/[\w.-]+\.(?:md|py))", self.text)):
            self.assertTrue(os.path.exists(os.path.join(SKILL, rel)), "missing %s" % rel)


if __name__ == "__main__":
    unittest.main()
