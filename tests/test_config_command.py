import copy
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "files/libexec/config-check-locks.py"
IMPLEMENTATION = ROOT / "files/libexec/config"


def graph():
    return {"version": 7, "root": "root", "nodes": {
        "root": {"inputs": {"tool": "tool", "shared": "shared"}},
        "tool": {"locked": {"type": "github", "rev": "tool-revision"},
                 "inputs": {"library": ["shared"]}},
        "shared": {"locked": {"type": "github", "rev": "library-revision", "narHash": "hash"}},
    }}


class ConfigCommandTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.checkout = self.directory / "checkout with spaces"
        self.checkout.mkdir()
        self.outer_path = self.directory / "flake.lock"
        self.manifest = self.directory / "inputs.json"
        self.manifest.write_text(json.dumps({"dotfiles": str(self.checkout)}))
        self.local = graph()
        self.outer = {"version": 7, "root": "outer-root", "nodes": {
            "outer-root": {"inputs": {"dotfiles": "embedded", "shared": "outer-shared"}},
            "embedded": {"inputs": {"tool": "outer-tool", "shared": "outer-shared"}},
            "outer-tool": {"locked": {"type": "github", "rev": "tool-revision"},
                           "inputs": {"library": ["shared"]}},
            "outer-shared": copy.deepcopy(self.local["nodes"]["shared"]),
        }}

    def write_locks(self):
        self.outer_path.write_text(json.dumps(self.outer))
        (self.checkout / "flake.lock").write_text(json.dumps(self.local))

    def run_checker(self):
        return subprocess.run([sys.executable, str(CHECKER), str(self.manifest), str(self.outer_path)],
                              capture_output=True, text=True, timeout=10)

    def check_locks(self):
        self.write_locks()
        result = self.run_checker()
        result.check_returncode()
        return result.stderr

    def test_equal_sources_despite_node_names_follows_and_metadata(self):
        self.outer["nodes"]["outer-shared"]["locked"].update(lastModified=123, revCount=17)
        self.local["nodes"]["tool"]["inputs"]["library"] = "shared"
        self.assertEqual(self.check_locks(), "")

        self.local["nodes"]["root"]["inputs"]["self"] = []
        self.outer["nodes"]["embedded"]["inputs"]["self"] = ["dotfiles"]
        self.assertEqual(self.check_locks(), "")

    def test_changed_descendant_is_reported_even_when_parent_matches(self):
        self.outer["nodes"]["embedded"]["inputs"].pop("shared")
        self.local["nodes"]["root"]["inputs"].pop("shared")
        self.local["nodes"]["tool"]["inputs"]["library"] = "shared"
        self.outer["nodes"]["outer-shared"]["locked"]["lastModified"] = 1704153599
        self.local["nodes"]["shared"]["locked"].update(lastModified=1704153600, rev="new-library-revision")
        self.write_locks()
        paths = [self.outer_path, self.checkout / "flake.lock"]
        before = [path.read_bytes() for path in paths]
        result = self.run_checker()
        self.assertEqual(result.returncode, 0)
        self.assertIn("'dotfiles'", result.stderr)
        self.assertIn("tool/library", result.stderr)
        self.assertIn("2024-01-01 (library-)", result.stderr)
        self.assertIn("2024-01-02 (new-libr)", result.stderr)
        self.assertEqual([path.read_bytes() for path in paths], before)

    def test_hash_flake_flag_and_missing_edges(self):
        for change in ("hash", "flake", "edge"):
            with self.subTest(change=change):
                self.local = graph()
                if change == "hash":
                    self.local["nodes"]["shared"]["locked"]["narHash"] = "different-hash"
                elif change == "flake":
                    self.local["nodes"]["shared"]["flake"] = False
                else:
                    self.local["nodes"]["root"]["inputs"]["added"] = "shared"
                output = self.check_locks()
                if change == "edge":
                    row = next(line for line in output.splitlines() if line.strip().startswith("added "))
                    self.assertEqual(row.split(), ["added", "absent", "present"])
                else:
                    field, before, after = {"hash": ("narHash", '"hash"', '"different-hash"'),
                                            "flake": ("flake", "true", "false")}[change]
                    self.assertIn(f"shared ({field}):", output)
                    self.assertIn(before, output)
                    self.assertIn(after, output)

    def test_cycles_and_unavailable_comparisons(self):
        for change in ("cycle", "version", "missing", "malformed"):
            with self.subTest(change=change):
                self.local = graph()
                if change == "cycle":
                    self.local["nodes"]["root"]["inputs"]["shared"] = ["shared"]
                elif change == "version":
                    self.local["version"] = 99
                self.write_locks()
                if change == "missing":
                    (self.checkout / "flake.lock").unlink()
                elif change == "malformed":
                    (self.checkout / "flake.lock").write_text("not JSON")
                result = self.run_checker()
                self.assertEqual(result.returncode, 0)
                self.assertIn("comparison unavailable", result.stderr)

    def run_wrapper(self, action, *, structured=True, backend_status=0):
        backend = self.directory / "backend"
        backend.write_text(f"#!{sys.executable}\nimport json, os, sys\n"
                           "print(json.dumps({'args': sys.argv[1:], 'cwd': os.getcwd()}))\n"
                           f"sys.exit({backend_status})\n")
        backend.chmod(0o755)
        script = f"""
manager=home-manager
manager_cmd={shlex.quote(str(backend))}
flake={shlex.quote(str(self.directory) + '#host')}
extra_args=(--opaque 'two words')
"""
        if structured:
            script += "local_input_args=(--override-input dotfiles 'git+file:///checkout')\n"
            # A failing checker must not stop the backend.
            script += "lock_checker=(/usr/bin/false)\n"
        script += f"source {shlex.quote(str(IMPLEMENTATION))}\n"
        return subprocess.run(["bash", "-euo", "pipefail", "-c", script, "config", action,
                               "--override-input", "dotfiles", "user supplied", "--update-input", "tool"],
                              capture_output=True, text=True, timeout=10)

    def test_backend_arguments_status_and_build_directory(self):
        for structured, action in ((True, "build"), (True, "switch"), (False, "build"), (True, "backend")):
            with self.subTest(structured=structured, action=action):
                result = self.run_wrapper(action, structured=structured, backend_status=19)
                self.assertEqual(result.returncode, 19, result.stderr)
                output = json.loads(result.stdout)
                forwarded = ["--override-input", "dotfiles", "user supplied", "--update-input", "tool"]
                expected = forwarded if action == "backend" else [action, "--flake", str(self.directory) + "#host"]
                if action != "backend":
                    if structured:
                        expected += ["--override-input", "dotfiles", "git+file:///checkout"]
                    expected += ["--opaque", "two words", "--no-write-lock-file"] + forwarded
                self.assertEqual(output["args"], expected)
                self.assertEqual(output["cwd"], str(self.directory.resolve()) if action == "build" else os.getcwd())
                self.assertEqual("comparison unavailable" in result.stderr, structured and action != "backend")

    def test_help_skips_checker(self):
        result = self.run_wrapper("-h")
        self.assertEqual(result.returncode, 0)
        self.assertIn("Usage:", result.stdout)
        self.assertEqual(result.stderr, "")


if __name__ == "__main__":
    unittest.main()
