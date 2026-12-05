from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import deadweight


def write_bytes(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def make_venv(path: Path, payload_size: int) -> None:
    path.mkdir(parents=True)
    (path / "pyvenv.cfg").write_text("home = /usr/bin\n", encoding="utf-8")
    write_bytes(path / "lib" / "python3.15" / "site-packages" / "pkg" / "__pycache__" / "mod.pyc", payload_size)


class TempProjectTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tempdir = tempfile.TemporaryDirectory(prefix="deadweight-test-")
        self.addCleanup(self._tempdir.cleanup)
        self.root = Path(self._tempdir.name)

    def run_cli(
        self, root: Path, *arguments: str, input_text: str = ""
    ) -> subprocess.CompletedProcess[str]:
        environment = os.environ.copy()
        environment["PYTHONIOENCODING"] = "utf-8"
        return subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "deadweight.py"), str(root), *arguments],
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=PROJECT_ROOT,
            env=environment,
            timeout=60,
            check=False,
        )


class VenvDetectionTests(TempProjectTestCase):
    def test_custom_venvs_are_detected_and_not_traversed(self) -> None:
        project = self.root / "app"
        make_venv(project / "my_env", 5000)
        make_venv(project / "atlas vpn env", 6000)
        write_bytes(project / ".venv" / "lib" / "payload.bin", 2000)
        write_bytes(project / "__pycache__" / "app.pyc", 1000)

        heavy = deadweight.find_heavy_dirs(project, True, 0)
        names = {item.path.name for item in heavy}
        self.assertEqual(names, {"my_env", "atlas vpn env", ".venv", "__pycache__"})
        self.assertEqual(len(heavy), 4)

        by_name = {item.path.name: item for item in heavy}
        marker_size = len((project / "my_env" / "pyvenv.cfg").read_bytes())
        self.assertEqual(by_name["my_env"].size, marker_size + 5000)
        pycache_items = [item for item in heavy if item.path.name == "__pycache__"]
        self.assertEqual([item.path for item in pycache_items], [project / "__pycache__"])

    def test_root_level_custom_venv_is_an_artifact_not_a_project(self) -> None:
        env = self.root / "atlas vpn env"
        make_venv(env, 4000)

        targets = deadweight.discover_targets(self.root)
        self.assertEqual(len(targets), 1)
        self.assertEqual(targets[0].path, self.root)
        self.assertFalse(targets[0].recursive)

        heavy = deadweight.find_heavy_dirs(targets[0].path, targets[0].recursive, 0)
        self.assertEqual([item.path.name for item in heavy], ["atlas vpn env"])

    def test_git_directory_with_venv_marker_is_not_an_artifact(self) -> None:
        project = self.root / "repo"
        (project / ".git").mkdir(parents=True)
        (project / ".git" / "pyvenv.cfg").write_text("home = /usr/bin\n", encoding="utf-8")
        write_bytes(project / "__pycache__" / "app.pyc", 1000)

        heavy = deadweight.find_heavy_dirs(project, True, 0)
        self.assertEqual([item.path.name for item in heavy], ["__pycache__"])
        with self.assertRaises(OSError):
            deadweight._validate_clean_target(project / ".git", self.root)

    def test_custom_venv_passes_clean_validation(self) -> None:
        project = self.root / "app"
        env = project / "my_env"
        make_venv(env, 1000)

        deadweight._validate_clean_target(env, self.root)


class AgeFilterTests(unittest.TestCase):
    def make_project(
        self, name: str, last_commit: datetime | None
    ) -> deadweight.Project:
        status = "clean" if last_commit is not None else "no-git"
        return deadweight.Project(
            path=Path(name),
            heavy_dirs=[],
            git=deadweight.GitInfo(status=status, last_commit=last_commit),
        )

    def test_filters_only_projects_with_old_commits(self) -> None:
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        old = self.make_project("old", now - timedelta(days=200))
        recent = self.make_project("recent", now - timedelta(days=20))
        cutoff = self.make_project("cutoff", now - timedelta(days=100))
        no_git = self.make_project("no-git", None)

        filtered = deadweight.filter_projects_by_age(
            [old, recent, cutoff, no_git], 100, now=now
        )

        self.assertEqual(filtered, [old])
        self.assertEqual(
            deadweight.filter_projects_by_age([old, recent], 0, now=now),
            [old, recent],
        )


class AgeFilterCliTests(TempProjectTestCase):
    def test_older_than_rejects_invalid_values(self) -> None:
        for value in ("-1", "1.5", "abc"):
            with self.subTest(value=value):
                result = self.run_cli(self.root, "--older-than", value)
                self.assertEqual(result.returncode, 2)


class SelectionParserTests(unittest.TestCase):
    def test_numbers_ranges_all_and_blank(self) -> None:
        self.assertEqual(deadweight.parse_selection("1, 3-5", 5), [1, 3, 4, 5])
        self.assertEqual(deadweight.parse_selection("5,1,1", 5), [1, 5])
        self.assertEqual(deadweight.parse_selection("ALL", 3), [1, 2, 3])
        self.assertEqual(deadweight.parse_selection("   ", 3), [])

    def test_invalid_selections(self) -> None:
        for value in ("0", "6", "3-1", "abc", "1,,2", "1-", "all,1", "1.5"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                deadweight.parse_selection(value, 5)


class SelectiveCleanupTests(TempProjectTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.alpha = self.root / "alpha"
        self.beta = self.root / "beta"
        make_venv(self.alpha / "my_env", 300_000)
        write_bytes(self.alpha / "app.py", 10)
        write_bytes(self.beta / "node_modules" / "package" / "index.js", 200_000)
        write_bytes(self.beta / ".pytest_cache" / "README.md", 50_000)
        write_bytes(self.beta / "app.py", 10)

    def test_select_deletes_only_chosen_artifact(self) -> None:
        result = self.run_cli(self.root, "--clean", "--select", input_text="2\ny\n")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Removed 1 directory", result.stdout)
        self.assertFalse((self.beta / "node_modules").exists())
        self.assertTrue((self.alpha / "my_env").exists())
        self.assertTrue((self.beta / ".pytest_cache").exists())
        self.assertTrue((self.alpha / "app.py").exists())
        self.assertTrue((self.beta / "app.py").exists())

    def test_range_selection_deletes_custom_venv(self) -> None:
        result = self.run_cli(self.root, "--clean", "--select", input_text="1, 3\ny\n")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Removed 2 directories", result.stdout)
        self.assertFalse((self.alpha / "my_env").exists())
        self.assertFalse((self.beta / ".pytest_cache").exists())
        self.assertTrue((self.beta / "node_modules").exists())

    def test_clean_without_select_still_deletes_everything(self) -> None:
        result = self.run_cli(self.root, "--clean", input_text="y\n")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Removed 3 directories", result.stdout)
        self.assertFalse((self.alpha / "my_env").exists())
        self.assertFalse((self.beta / "node_modules").exists())
        self.assertFalse((self.beta / ".pytest_cache").exists())
        self.assertTrue((self.alpha / "app.py").exists())
        self.assertTrue((self.beta / "app.py").exists())

    def test_final_confirmation_can_cancel(self) -> None:
        result = self.run_cli(self.root, "--clean", "--select", input_text="all\nn\n")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Cleanup cancelled", result.stdout)
        self.assertTrue((self.alpha / "my_env").exists())
        self.assertTrue((self.beta / "node_modules").exists())
        self.assertTrue((self.beta / ".pytest_cache").exists())

    def test_invalid_selection_retries(self) -> None:
        result = self.run_cli(self.root, "--clean", "--select", input_text="0\n2\ny\n")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Invalid selection", result.stdout)
        self.assertEqual(result.stdout.count("Selection:"), 2)
        self.assertFalse((self.beta / "node_modules").exists())
        self.assertTrue((self.alpha / "my_env").exists())

    def test_select_requires_clean(self) -> None:
        result = self.run_cli(self.root, "--select")

        self.assertEqual(result.returncode, 2)
        self.assertIn("--select requires --clean", result.stderr)
        self.assertTrue((self.alpha / "my_env").exists())
        self.assertTrue((self.beta / "node_modules").exists())


if __name__ == "__main__":
    unittest.main()
