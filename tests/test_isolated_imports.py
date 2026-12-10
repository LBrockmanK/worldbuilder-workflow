"""The audit tool, the world builder and the style collage tool start under `python -I` (isolated mode drops the script's folder from sys.path), its call site
imports, and the model read reaches a runner under `python -I`. Subprocesses only; nothing is generated."""
import json, re, subprocess, sys, tempfile, unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
AUDIT = SCRIPTS / "audit_world.py"


def fake_fleet(tmp: Path) -> Path:
    (tmp / "fleet" / "scripts").mkdir(parents=True)
    (tmp / "fleet" / "scripts" / "role_runner.py").write_text(
        "import os, sys\na = sys.argv\nopen(a[a.index('--out') + 1], 'w').write('NO FINDINGS' + chr(10) + 'ran in ' + os.getcwd())\n",
        encoding="utf-8")
    return tmp / "fleet"


class Isolated(unittest.TestCase):
    def test_the_audit_tool_runs_help_under_isolated_mode(self):
        for command in ("script", "model-read", "check-model"):
            p = subprocess.run([sys.executable, "-I", str(AUDIT), command, "--help"],
                               capture_output=True, text=True, cwd=SCRIPTS.parent)
            self.assertEqual(p.returncode, 0, f"{command}: {p.stderr[-400:]}")

    def test_the_full_body_build_module_is_found_under_isolated_mode(self):
        # the required-fields check imports it lazily; under -I that fails unless the scripts folder is on the path
        code = ("import importlib.util, sys; s = importlib.util.spec_from_file_location('aw', sys.argv[1]); "
                "m = importlib.util.module_from_spec(s); s.loader.exec_module(m); import fullbody_build")
        p = subprocess.run([sys.executable, "-I", "-c", code, str(AUDIT)], capture_output=True, text=True, cwd=SCRIPTS.parent)
        self.assertEqual(p.returncode, 0, p.stderr[-400:])

    def test_model_read_reaches_the_runner_under_isolated_mode_and_runs_in_the_world_files_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            fleet = fake_fleet(tmp)
            (tmp / "game").mkdir()
            (tmp / "game" / "world.json").write_text(json.dumps({"worldName": "W"}), encoding="utf-8")
            p = subprocess.run([sys.executable, "-I", str(AUDIT), "model-read", "--file",
                                str(tmp / "game" / "world.json"), "--fleet", str(fleet)],
                               capture_output=True, text=True, cwd=SCRIPTS.parent)
            self.assertEqual(p.returncode, 0, p.stderr[-400:])
            reports = list((tmp / "game" / "audit").glob("*-model.txt"))
            self.assertEqual(len(reports), 1)
            self.assertIn(str((tmp / "game").resolve()), reports[0].read_text(encoding="utf-8"))

    def test_model_read_takes_a_world_folder_and_a_game(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            fleet = fake_fleet(tmp)
            (tmp / "w" / "g").mkdir(parents=True)
            (tmp / "w" / "config.json").write_text(json.dumps({"games": {"g": {}}}), encoding="utf-8")
            (tmp / "w" / "g" / "world.json").write_text(json.dumps({"worldName": "W"}), encoding="utf-8")
            p = subprocess.run([sys.executable, "-I", str(AUDIT), "model-read", "--world", str(tmp / "w"),
                                "--game", "g", "--fleet", str(fleet)], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr[-400:])
            self.assertEqual(len(list((tmp / "w" / "g" / "audit").glob("*-model.txt"))), 1)

    def test_the_builder_and_the_collage_tool_run_help_under_isolated_mode(self):
        for tool in ("build_world.py", "style_collage.py"):
            p = subprocess.run([sys.executable, "-I", str(SCRIPTS / tool), "--help"],
                               capture_output=True, text=True, cwd=SCRIPTS.parent)
            self.assertEqual(p.returncode, 0, f"{tool}: {p.stderr[-400:]}")
            self.assertIn("--world", p.stdout, tool)

    def test_the_builder_finds_the_full_body_build_module_and_the_audit_tool_under_isolated_mode(self):
        # the builder imports both from its own folder; under -I that fails unless the scripts folder is on the path
        code = ("import importlib.util, sys; s = importlib.util.spec_from_file_location('bw', sys.argv[1]); "
                "m = importlib.util.module_from_spec(s); s.loader.exec_module(m); import fullbody_build, audit_world")
        p = subprocess.run([sys.executable, "-I", "-c", code, str(SCRIPTS / "build_world.py")],
                           capture_output=True, text=True, cwd=SCRIPTS.parent)
        self.assertEqual(p.returncode, 0, p.stderr[-400:])

    def test_every_documented_command_carries_the_isolated_flag(self):
        docs = [AUDIT, SCRIPTS / "auditor-brief.md", SCRIPTS / "build_world.py", SCRIPTS / "style_collage.py"]
        bare = []
        for path in docs:
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r"python (?!-I)(scripts/audit|scripts/build|scripts/style|<fleet>|<plugin>)", line):
                    bare.append(f"{path.name}:{n}: {line.strip()[:80]}")
        self.assertEqual(bare, [])


if __name__ == "__main__":
    unittest.main()
