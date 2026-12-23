import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


COMMAND = Path(__file__).resolve().parents[1] / "files/bin/clone"


class CloneCommandTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.repos = self.root / "repos"
        config = self.root / "config"
        config.mkdir()
        (config / "clone.toml").write_text(f"repos_root = {json.dumps(str(self.repos))}\n")
        binaries = self.root / "bin"
        binaries.mkdir()
        for name, body in {
            "gh": '''import os, sys, json
slug = sys.argv[2].removeprefix("repos/")
mapping = json.loads(os.environ["GITHUB_PROJECTS"])
if slug not in mapping:
    print("repository lookup unavailable", file=sys.stderr)
    sys.exit(4)
print(json.dumps(mapping[slug]))
''',
            "jj": '''import subprocess, sys
assert sys.argv[1:3] == ["git", "clone"]
remote, destination = sys.argv[3:5]
subprocess.run(["git", "init", "--quiet", destination], check=True)
subprocess.run(["git", "-C", destination, "remote", "add", "origin", remote], check=True)
''',
        }.items():
            script = binaries / name
            script.write_text(f"#!{sys.executable}\n" + body)
            script.chmod(0o755)
        self.env = {
            **os.environ,
            "PATH": str(binaries) + os.pathsep + os.environ["PATH"],
            "XDG_CONFIG_HOME": str(config),
            "GITHUB_PROJECTS": json.dumps({
                "contributor/project": {
                    "full_name": "contributor/project", "fork": True,
                    "parent": {"full_name": "upstream/project"},
                    "source": {"full_name": "upstream/project"},
                },
                "intermediate/project": {
                    "full_name": "intermediate/project", "fork": True,
                    "parent": {"full_name": "upstream/project"},
                    "source": {"full_name": "upstream/project"},
                },
                "nested/project": {
                    "full_name": "nested/project", "fork": True,
                    "parent": {"full_name": "intermediate/project"},
                    "source": {"full_name": "upstream/project"},
                },
                "upstream/project": {"full_name": "upstream/project", "fork": False},
                "other/project": {"full_name": "other/project", "fork": False},
            }),
        }
        self.env.pop("CLONE_RESULT_FD", None)

    def clone(self, remote):
        return subprocess.run([sys.executable, str(COMMAND), remote],
                              env=self.env, capture_output=True, text=True, timeout=10)

    def origin(self, destination):
        return subprocess.check_output(
            ["git", "-C", str(destination), "remote", "get-url", "origin"],
            text=True,
        ).strip()

    def test_fork_and_upstream_reuse_one_checkout_without_changing_origin(self):
        fork = "https://github.com/contributor/project/pull/123"
        destination = self.repos / "github.com/upstream/project"
        result = self.clone(fork)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), f"Cloned to {destination}")
        self.assertEqual(self.origin(destination), "https://github.com/contributor/project.git")
        self.assertEqual(subprocess.check_output(
            ["git", "-C", str(destination), "remote", "get-url", "upstream"], text=True,
        ).strip(), "https://github.com/upstream/project.git")
        self.assertNotIn("immediate fork parent", result.stderr)
        # A user's existing remote configuration must survive later clone calls.
        subprocess.run(["git", "-C", str(destination), "remote", "set-url", "upstream",
                        "https://github.com/custom/project.git"], check=True)
        for remote in ("git@github.com:upstream/project.git",
                       "ssh://git@github.com/intermediate/project.git"):
            with self.subTest(remote=remote):
                result = self.clone(remote)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), f"Already cloned at {destination}")
                self.assertEqual(self.origin(destination), "https://github.com/contributor/project.git")
                self.assertEqual(subprocess.check_output(
                    ["git", "-C", str(destination), "remote", "get-url", "upstream"], text=True,
                ).strip(), "https://github.com/custom/project.git")
        self.assertFalse((self.repos / "github.com/contributor").exists())

    def test_nested_fork_uses_root_and_reports_immediate_parent_on_stderr(self):
        result = self.clone("git@github.com:nested/project.git")
        self.assertEqual(result.returncode, 0, result.stderr)
        destination = self.repos / "github.com/upstream/project"
        self.assertEqual(result.stdout.strip(), f"Cloned to {destination}")
        self.assertEqual(self.origin(destination), "git@github.com:nested/project.git")
        self.assertEqual(subprocess.check_output(
            ["git", "-C", str(destination), "remote", "get-url", "upstream"], text=True,
        ).strip(), "https://github.com/upstream/project.git")
        self.assertIn("immediate fork parent is intermediate/project", result.stderr)
        self.assertIn("network root github.com/upstream/project", result.stderr)

    def test_upstream_first_checkout_stays_origin_only_when_reused_from_fork(self):
        destination = self.repos / "github.com/upstream/project"
        for remote in ("https://github.com/upstream/project",
                       "https://github.com/contributor/project"):
            result = self.clone(remote)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.origin(destination), "https://github.com/upstream/project.git")
            self.assertEqual(subprocess.check_output(
                ["git", "-C", str(destination), "remote"], text=True,
            ).strip(), "origin")

    def test_collision_with_unrelated_checkout_is_rejected(self):
        self.assertEqual(self.clone("https://github.com/upstream/project").returncode, 0)
        destination = self.repos / "github.com/upstream/project"
        subprocess.run(["git", "-C", str(destination), "remote", "set-url", "origin",
                        "https://github.com/other/project.git"], check=True)
        result = self.clone("https://github.com/contributor/project")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("destination already exists", result.stderr)
        self.assertEqual(self.origin(destination), "https://github.com/other/project.git")

    def test_failed_github_resolution_does_not_guess_a_destination(self):
        result = self.clone("https://github.com/unavailable/project")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("repository lookup unavailable", result.stderr)
        self.assertFalse(self.repos.exists())

    def test_other_hosts_do_not_need_github_resolution(self):
        result = self.clone("git@git.example.com:team/subgroup/project.git")
        self.assertEqual(result.returncode, 0, result.stderr)
        destination = self.repos / "git.example.com/team/subgroup/project"
        self.assertTrue(destination.is_dir())
        self.assertEqual(self.origin(destination), "git@git.example.com:team/subgroup/project.git")


if __name__ == "__main__":
    unittest.main()
