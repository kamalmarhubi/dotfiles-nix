import copy
import json
import os
from pathlib import Path
import pty
import shlex
import subprocess
import sys
import tempfile
import tty
import unittest


ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "files/libexec/config-check-locks.py"
IMPLEMENTATION = ROOT / "files/libexec/config"
FORMATTER = ROOT / "files/libexec/config-diff.py"
sys.path.insert(0, str(FORMATTER.parent))
from config_diff_files import compare_etc, compare_home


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

    def run_wrapper(self, action, *, structured=True, backend_status=0,
                    options=(), configured=(), nix_config=None):
        backend = self.directory / "backend"
        backend.write_text(f"#!{sys.executable}\nimport json, os, sys\n"
                           "print(json.dumps({'args': sys.argv[1:], 'cwd': os.getcwd(), "
                           "'nix_config': os.environ.get('NIX_CONFIG')}))\n"
                           f"sys.exit({backend_status})\n")
        backend.chmod(0o755)
        script = f"""
manager=home-manager
manager_cmd={shlex.quote(str(backend))}
flake={shlex.quote(str(self.directory) + '#host')}
extra_args=(--opaque 'two words' {shlex.join(configured)})
"""
        if structured:
            script += "local_input_args=(--override-input dotfiles 'git+file:///checkout')\n"
            # A failing checker must not stop the backend.
            script += "lock_checker=(/usr/bin/false)\n"
        script += f"source {shlex.quote(str(IMPLEMENTATION))}\n"
        env = dict(os.environ)
        env.pop("NIX_CONFIG", None)
        if nix_config is not None:
            env["NIX_CONFIG"] = nix_config
        return subprocess.run(["bash", "-euo", "pipefail", "-c", script, "config", action,
                               "--override-input", "dotfiles", "user supplied", "--update-input", "tool",
                               *options], env=env, capture_output=True, text=True, timeout=10)

    def test_backend_arguments_status_and_build_directory(self):
        for structured, action in ((True, "build"), (True, "switch"), (False, "build"), (True, "backend")):
            with self.subTest(structured=structured, action=action):
                result = self.run_wrapper(action, structured=structured, backend_status=19)
                self.assertEqual(result.returncode, 19, result.stderr)
                output = json.loads(result.stdout)
                forwarded = ["--override-input", "dotfiles", "user supplied", "--update-input", "tool"]
                expected = forwarded if action == "backend" else [action, "--flake", str(self.directory) + "#host"]
                if action != "backend":
                    expected += ["--log-format", "bar"]
                    if structured:
                        expected += ["--override-input", "dotfiles", "git+file:///checkout"]
                    expected += ["--opaque", "two words", "--no-write-lock-file"] + forwarded
                self.assertEqual(output["args"], expected)
                self.assertEqual(output["cwd"], str(self.directory.resolve()) if action == "build" else os.getcwd())
                self.assertEqual("comparison unavailable" in result.stderr, structured and action != "backend")

    def test_build_and_switch_preserve_logging_choices(self):
        choices = (("-L",), ("-vL",), ("--print-build-logs",),
                   ("--log-format", "raw"), ("--option", "log-format", "multiline"))
        cases = [("build", "options", choice) for choice in choices]
        cases.append(("switch", "configured", ("-L",)))
        for action, source, choice in cases:
            with self.subTest(action=action, choice=choice, source=source):
                result = self.run_wrapper(action, **{source: choice})
                self.assertEqual(result.returncode, 0, result.stderr)
                args = json.loads(result.stdout)["args"]
                self.assertNotIn("bar", args)
                start = args.index(choice[0])
                self.assertEqual(args[start:start + len(choice)], list(choice))
        for config in ("", "warn-dirty = false"):
            with self.subTest(nix_config=config):
                result = self.run_wrapper("build", nix_config=config)
                self.assertEqual(result.returncode, 0, result.stderr)
                output = json.loads(result.stdout)
                self.assertNotIn("--log-format", output["args"])
                self.assertEqual(output["nix_config"], config)

    def test_help_skips_checker(self):
        result = self.run_wrapper("-h")
        self.assertEqual(result.returncode, 0)
        self.assertIn("Usage:", result.stdout)
        self.assertEqual(result.stderr, "")

    def test_diff_compares_activated_to_repo_without_replacing_result(self):
        bin_dir = self.directory / "bin"
        bin_dir.mkdir()
        before = self.directory / "activated"
        after = self.directory / "candidate"
        for generation, label in ((before, "old package"), (after, "new package")):
            (generation / "home-files").mkdir(parents=True)
            (generation / "package").write_text(label)
            source = generation / "home-files/config"
            source.write_text(label)
            (generation / "putter.json").write_text(json.dumps({"version": "1", "files": [
                {"source": str(source.resolve()), "target": str(self.directory / "home/.config/example")},
            ]}))
        (self.directory / "result").symlink_to(before)
        state = self.directory / "state"
        current = state / "home-manager/gcroots/current-home"
        current.parent.mkdir(parents=True)
        legacy = self.directory / "nix-state/gcroots/per-user/tester/current-home"
        legacy.parent.mkdir(parents=True)
        # A profile can point at a different generation; use the activated GC root.
        profile = state / "nix/profiles/home-manager"
        profile.parent.mkdir(parents=True)
        profile.symlink_to(after)
        backend = bin_dir / "backend"
        backend.write_text(f"#!{sys.executable}\n" + """
import json, os, pathlib, sys
pathlib.Path(os.environ['BUILD_LOG']).write_text(json.dumps({
    'args': sys.argv[1:], 'cwd': os.getcwd()}))
print('backend stdout', flush=True)
print('backend warning', file=sys.stderr)
if int(os.environ['BUILD_STATUS']):
    sys.exit(int(os.environ['BUILD_STATUS']))
pathlib.Path('result').symlink_to(os.environ['CANDIDATE'])
""")
        nix = bin_dir / "nix"
        nix.write_text(f"#!{sys.executable}\n" + """
import json, os, pathlib, sys
assert sys.argv[1:4] == ['store', 'diff-closures', '--json'], sys.argv
print(json.dumps({'schema': 'lix-closure-diff-v1', 'packages': {'example': {
    'versionsBefore': [(pathlib.Path(sys.argv[4]) / 'package').read_text()],
    'versionsAfter': [(pathlib.Path(sys.argv[5]) / 'package').read_text()], 'sizeDelta': 0}}}))
sys.exit(int(os.environ['DIFF_STATUS']))
""")
        backend.chmod(0o755)
        nix.chmod(0o755)
        log = self.directory / "build.json"
        script = f"""
manager=home-manager
manager_cmd={shlex.quote(str(backend))}
flake={shlex.quote(str(self.directory) + '#host')}
extra_args=(--show-trace)
local_input_args=(--override-input dotfiles 'git+file:///checkout with spaces')
lock_checker=(bash -c 'echo "checker warning" >&2; exit 1')
source {shlex.quote(str(IMPLEMENTATION))}
"""
        for mode, build_status, diff_status, terminal in (("current", 0, 0, False), ("legacy", 0, 0, False),
                                                         ("current", 17, 0, False), ("current", 0, 23, False),
                                                         ("missing", 0, 0, False),
                                                         ("current", 0, 0, True), ("current", 17, 0, True)):
            with self.subTest(mode=mode, build_status=build_status, diff_status=diff_status, terminal=terminal):
                for link in (current, legacy):
                    link.unlink(missing_ok=True)
                if mode != "missing":
                    (current if mode == "current" else legacy).symlink_to(before)
                log.unlink(missing_ok=True)
                env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ["PATH"],
                           XDG_STATE_HOME=str(state), NIX_STATE_DIR=str(self.directory / "nix-state"),
                           USER="tester", CANDIDATE=str(after), BUILD_LOG=str(log),
                           BUILD_STATUS=str(build_status), DIFF_STATUS=str(diff_status))
                command = ["bash", "-euo", "pipefail", "-c", script, "config", "diff", "--offline"]
                if terminal:
                    master, slave = pty.openpty()
                    with os.fdopen(master, "rb", buffering=0) as output, os.fdopen(slave, "wb") as error:
                        tty.setraw(slave)
                        env["TERM"] = "xterm"
                        result = subprocess.run(command, cwd=self.directory, env=env,
                                                stdout=subprocess.PIPE, stderr=error, text=True, timeout=10)
                        os.set_blocking(master, False)
                        result.stderr = output.read().decode()
                else:
                    result = subprocess.run(command, cwd=self.directory, env=env,
                                            capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 1 if mode == "missing" else build_status or diff_status,
                                 result.stderr)
                self.assertEqual((self.directory / "result").resolve(), before.resolve())
                self.assertEqual((before / "package").read_text(), "old package")
                if mode == "missing":
                    self.assertIn("no activated home-manager configuration", result.stderr)
                    self.assertFalse(log.exists())
                    continue
                build = json.loads(log.read_text())
                self.assertEqual(build["args"], ["build", "--flake", str(self.directory) + "#host",
                                                "--override-input", "dotfiles", "git+file:///checkout with spaces",
                                                "--show-trace", "--no-write-lock-file", "--offline"])
                self.assertFalse(Path(build["cwd"]).exists(), "temporary build directory was not removed")
                if build_status or diff_status:
                    self.assertEqual(result.stdout, "")
                else:
                    self.assertIn("\nexample\n  − old package\n  + new package\n", result.stdout)
                    self.assertIn("M " + str(self.directory / "home/.config/example") + "  [content]",
                                  result.stdout)
                    self.assertNotIn("comparison unavailable", result.stdout)
                self.assertIn("Building configuration for comparison", result.stderr)
                self.assertEqual("\r\033[K" in result.stderr, terminal and not build_status)
                if not terminal or build_status:
                    self.assertIn("Building configuration for comparison…\n", result.stderr)
                    self.assertNotIn("\033", result.stderr)
                self.assertIn("checker warning\n", result.stderr)
                self.assertIn("lockfile comparison unavailable", result.stderr)
                if build_status:
                    self.assertEqual(result.stderr[result.stderr.index("backend stdout"):],
                                     "backend stdout\nbackend warning\n")
                else:
                    self.assertNotIn("backend stdout", result.stderr)
                    self.assertNotIn("backend warning", result.stderr)

    def test_diff_format_orders_changes_and_scales_signed_sizes(self):
        packages = {
            "pi-roam": {"versionsBefore": ["202612180409-fish", "202612180409"],
                        "versionsAfter": ["1.10.0-fish", "1.10.0"], "sizeDelta": 11787840},
            "removed": {"versionsBefore": ["2.0"], "versionsAfter": [], "sizeDelta": -8192},
            "added": {"versionsBefore": [], "versionsAfter": ["3.1"], "sizeDelta": 1610612736},
            "tiny": {"versionsBefore": ["1"], "versionsAfter": ["2"], "sizeDelta": 8191},
            "unversioned": {"versionsBefore": [""], "versionsAfter": ["1"], "sizeDelta": 0},
        }
        result = subprocess.run([sys.executable, str(FORMATTER)],
                                input=json.dumps({"schema": "lix-closure-diff-v1", "packages": packages}),
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout,
                         "− active configuration\n+ repository build\n"
                         "\nadded (+1.5 GiB)\n  + 3.1\n"
                         "\npi-roam (+11.2 MiB)\n"
                         "  − 202612180409\n  − 202612180409-fish\n  + 1.10.0\n  + 1.10.0-fish\n"
                         "\nremoved (−8 KiB)\n  − 2.0\n"
                         "\ntiny\n  − 1\n  + 2\n"
                         "\nunversioned\n  − ε\n  + 1\n")

    def test_diff_format_does_not_claim_configurations_are_identical(self):
        result = subprocess.run([sys.executable, str(FORMATTER)],
                                input=json.dumps({"schema": "lix-closure-diff-v1", "packages": {}}),
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout,
                         "− active configuration\n+ repository build\n"
                         "No package version changes reported.\n")


class ManagedFilesTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.store = self.root / "store"
        self.store.mkdir()
        self.before = self.root / "before"
        self.after = self.root / "after"
        for system in (self.before, self.after):
            (system / "etc").mkdir(parents=True)

    def source(self, name, contents, executable=False):
        path = self.store / name
        path.write_bytes(contents)
        path.chmod(0o755 if executable else 0o644)
        return path

    def link(self, system, target, source):
        path = system / "etc" / target
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(source)

    def test_etc_reports_payload_changes_not_store_hash_churn(self):
        for target, old, new in (
            ("equal", self.source("equal-old", b"same"), self.source("equal-new", b"same")),
            ("content", self.source("content-old", b"old\x00"), self.source("content-new", b"new\x00")),
            ("mode", self.source("mode-old", b"same"), self.source("mode-new", b"same", True)),
        ):
            self.link(self.before, target, old)
            self.link(self.after, target, new)
        self.link(self.before, "deleted", self.source("deleted", b"old"))
        self.link(self.after, "nested/added", self.source("added", b"new"))
        self.assertEqual(compare_etc(self.before, self.after, self.store), ([
            ("M", "/etc/content", ["content"]), ("D", "/etc/deleted", []),
            ("M", "/etc/mode", ["executable bit"]), ("A", "/etc/nested/added", []),
        ], []))

    def test_etc_preserves_payload_links_and_never_follows_live_targets(self):
        for side, system in (("old", self.before), ("new", self.after)):
            wrapper = self.store / ("wrapper-" + side)
            wrapper.symlink_to(self.root / "missing-checkout")
            self.link(system, "same-live", wrapper)
            directory = self.store / ("dir-" + side)
            directory.mkdir()
            (directory / "relative").symlink_to("../missing")
            (directory / "config").write_text(side)
            self.link(system, "directory", directory)
            actual = self.source("actual-" + side, b"identical")
            intentional = self.store / ("intentional-" + side)
            intentional.symlink_to(actual)
            self.link(system, "retargeted", intentional)
            prefix = self.store / ("prefix-" + side)
            prefix.symlink_to(self.root / "missing-prefix")
            self.link(system, "prefix", prefix / "config")
            self.link(system, "profiles/per-user/tester", directory)
        self.assertEqual(compare_etc(self.before, self.after, self.store), ([
            ("M", "/etc/directory", ["directory contents"]),
            ("M", "/etc/profiles/per-user/tester", ["directory contents"]),
            ("M", "/etc/retargeted", ["link target"]),
        ], []))

    def test_etc_missing_payload_is_unavailable_not_unchanged(self):
        self.link(self.before, "missing", self.store / "missing")
        self.link(self.after, "missing", self.store / "missing")
        changes, unavailable = compare_etc(self.before, self.after, self.store)
        self.assertEqual(changes, [])
        self.assertEqual([target for target, _ in unavailable], ["/etc/missing"])

    def home_manifest(self, generation, entries):
        (generation / "putter.json").write_text(json.dumps({"version": "1", "files": entries}))

    def test_home_compares_declared_payloads_including_copied_files_and_live_links(self):
        for side, generation in (("old", self.before), ("new", self.after)):
            root = generation / "home-files"
            root.mkdir()
            entries = []
            for name in ("equal", "changed", "live", "deleted" if side == "old" else "added"):
                source = root / name
                contents = side.encode() if name == "changed" else b"same"
                if name == "equal" and side == "new":
                    source.write_bytes(contents)  # HM copies files when adjusting permissions.
                else:
                    stored = self.source(name + "-" + side, contents)
                    if name == "live":
                        stored.unlink()
                        stored.symlink_to(self.root / "missing")
                    source.symlink_to(stored)
                entries.append({"source": str(source), "target": "/home/test/.config/" + name})
            self.home_manifest(generation, entries)
        self.assertEqual(compare_home(self.before, self.after, self.store), ([
            ("A", "/home/test/.config/added", []),
            ("M", "/home/test/.config/changed", ["content"]),
            ("D", "/home/test/.config/deleted", []),
        ], []))

    def test_home_recursive_transition_and_missing_manifest_are_unavailable(self):
        for generation in (self.before, self.after):
            (generation / "home-files").mkdir()
        old = self.before / "home-files/dir"
        old.mkdir()
        (old / "child").write_text("old")
        self.home_manifest(self.before, [{"source": str(old), "target": "/home/test/dir",
                                         "action": {"type": "recursive_symlink"}}])
        new = self.after / "home-files/child"
        new.write_text("new")
        self.home_manifest(self.after, [{"source": str(new), "target": "/home/test/dir/child"}])
        changes, unavailable = compare_home(self.before, self.after, self.store)
        self.assertEqual(changes, [])
        self.assertEqual([target for target, _ in unavailable], ["/home/test/dir"])
        (self.before / "putter.json").unlink()
        changes, unavailable = compare_home(self.before, self.after, self.store)
        self.assertEqual(changes, [])
        self.assertIn("manifest unavailable", unavailable[0][1])

    def test_darwin_renderer_selects_users_candidate_generation(self):
        candidate_home = self.root / "candidate-home"
        for generation in (self.before, candidate_home):
            (generation / "home-files").mkdir(parents=True)
        self.home_manifest(self.before, [])
        source = candidate_home / "home-files/new"
        source.write_text("new")
        self.home_manifest(candidate_home, [{"source": str(source), "target": "/home/test/.config/new"}])
        (self.after / "config-home-generations.json").write_text(json.dumps({
            "version": 1, "users": {"tester": {"username": "tester", "homeDirectory": "/home/test",
                                                "generation": str(candidate_home)}}}))
        command = [sys.executable, str(FORMATTER), "--darwin", str(self.before), str(self.after),
                   "--active-home", str(self.before)]
        result = subprocess.run(command, input='{"packages": {}}', env=dict(os.environ, USER="tester"),
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("A ~/.config/new", result.stdout)
        self.assertNotIn("comparison unavailable", result.stdout)
        (self.after / "config-home-generations.json").unlink()
        result = subprocess.run(command, input='{"packages": {}}', env=dict(os.environ, USER="tester"),
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("generation unavailable", result.stdout)
        self.assertNotIn("No package version or managed-file changes", result.stdout)


if __name__ == "__main__":
    unittest.main()
