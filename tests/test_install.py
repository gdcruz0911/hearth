from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from hearth import install

# The Python this suite runs on, or the base it was made from when it runs in a virtual environment.
BASE = sys.executable if sys.prefix == sys.base_prefix else sys._base_executable

# Just enough of `hearth web --desktop` for the installer's check: the handshake, the challenge, and the dashboard's script.
CLI = '''
import hashlib, hmac, json, os, pathlib, secrets, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

if sys.argv[1:3] == ["profile", "create"]:  # The installer's scratch profile; this stand-in reads no data.
    sys.exit(0)
TOKEN, COOKIE = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
SCRIPT = pathlib.Path(__file__).with_name("web_assets") / "dashboard.js"

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/desktop/challenge":
            body = json.dumps({"answer": hmac.new(TOKEN.encode(), b"hearth-desktop-challenge\\0" + parse_qs(url.query)["c"][0].encode(),
                                                   hashlib.sha256).hexdigest()}).encode()
        elif url.path == "/assets/dashboard.js" and f"={COOKIE}" in self.headers.get("Cookie", "") and SCRIPT.exists():
            body = SCRIPT.read_bytes()
        else:
            self.send_response(404); self.end_headers(); return
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

class Server(HTTPServer):
    def server_bind(self):
        import socketserver
        socketserver.TCPServer.server_bind(self)

server = Server(("127.0.0.1", 0), Handler)
fd = int(sys.argv[sys.argv.index("--handshake-fd") + 1])
with os.fdopen(fd, "w") as pipe:
    pipe.write(json.dumps({"port": server.server_address[1], "cookie_name": "hearth_x", "cookie": COOKIE, "token": TOKEN}) + "\\n")
server.serve_forever()
'''


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


class RuntimeInstallTests(unittest.TestCase):
    """A released, pure-stdlib runtime with a recorded base interpreter."""

    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.repo = self.root / "project"
        (self.repo / "src/hearth/web_assets").mkdir(parents=True)
        git(self.repo, "init", "-q", "-b", "main")
        (self.repo / "src/hearth/__init__.py").write_text('RELEASE = "committed"\n', encoding="utf-8")
        (self.repo / "src/hearth/cli.py").write_text(CLI, encoding="utf-8")
        (self.repo / "src/hearth/web_assets/dashboard.js").write_text("// dashboard\n", encoding="utf-8")
        self.commit()
        self.runtimes = self.root / "runtime"

    def commit(self) -> None:
        git(self.repo, "add", "-A")
        git(self.repo, "-c", "user.email=p@e", "-c", "user.name=P", "commit", "-q", "-m", "release")

    def install(self, base: str = BASE) -> Path:
        return install.install(self.repo, "main", base, self.runtimes)

    def test_a_runtime_holds_the_committed_release_and_records_its_base_interpreter(self) -> None:
        (self.repo / "src/hearth/__init__.py").write_text('RELEASE = "uncommitted edit"\n', encoding="utf-8")

        runtime = self.install()

        record = json.loads((runtime / "runtime.json").read_text(encoding="utf-8"))
        self.assertEqual(record["base"], {"path": BASE, "version": ".".join(map(str, sys.version_info[:3]))})
        self.assertEqual(record["commit"], git(self.repo, "rev-parse", "HEAD").strip())
        self.assertEqual(record["source"], str(self.repo.resolve()))
        self.assertRegex(runtime.name, rf"-py{re.escape(record['base']['version'])}-[0-9a-f]{{8}}$")
        self.assertEqual((self.runtimes / "current").resolve(), runtime.resolve())
        shown = subprocess.run([str(runtime / "bin/python"), "-c", "import hearth; print(hearth.RELEASE, hearth.__file__)"],
                               capture_output=True, text=True, check=True, env=install.clean_environment()).stdout
        self.assertTrue(shown.startswith("committed "), shown)
        self.assertTrue(Path(shown.split()[1]).resolve().is_relative_to(runtime.resolve()), shown)

    def test_after_the_base_python_changes_the_same_release_rebuilds_beside_the_old_runtime(self) -> None:
        first = self.install()
        changed = {"path": BASE, "version": "3.14.99"}

        with unittest.mock.patch.object(install, "base_python", return_value=changed):
            second = self.install()

        self.assertNotEqual(second, first)
        self.assertTrue(first.is_dir())
        self.assertEqual((self.runtimes / "current").resolve(), second.resolve())
        self.assertEqual(json.loads((second / "runtime.json").read_text(encoding="utf-8"))["base"], changed)
        with self.assertRaisesRegex(install.InstallError, "already installed"):
            self.install()

    def test_a_replacement_interpreter_at_another_path_rebuilds_beside_the_old_runtime(self) -> None:
        first = self.install()
        version = json.loads((first / "runtime.json").read_text(encoding="utf-8"))["base"]["version"]
        moved = {"path": str(self.root / "elsewhere/python3"), "version": version}

        with unittest.mock.patch.object(install, "base_python", return_value=moved):
            second = self.install()

        self.assertNotEqual(second, first)
        self.assertEqual(json.loads((second / "runtime.json").read_text(encoding="utf-8"))["base"], moved)
        self.assertEqual((self.runtimes / "current").resolve(), second.resolve())

    def test_a_virtual_environment_is_refused_as_the_base(self) -> None:
        subprocess.run([BASE, "-m", "venv", "--without-pip", str(self.root / "venv")], check=True)

        with self.assertRaisesRegex(install.InstallError, "virtual environment"):
            self.install(str(self.root / "venv/bin/python"))
        self.assertFalse(self.runtimes.exists())

    def test_a_backend_that_cannot_serve_the_dashboard_is_never_made_current(self) -> None:
        first = self.install()
        (self.repo / "src/hearth/web_assets/dashboard.js").unlink()
        self.commit()

        with self.assertRaisesRegex(install.InstallError, "web assets are missing"):
            self.install()
        self.assertEqual((self.runtimes / "current").resolve(), first.resolve())
        self.assertEqual(sorted(path.name for path in self.runtimes.iterdir()), sorted(["current", first.name]))

    def test_a_backend_that_never_hands_over_its_session_fails_the_install_within_the_apps_wait(self) -> None:
        (self.repo / "src/hearth/cli.py").write_text(
            "import sys, time\nif sys.argv[1:3] != ['profile', 'create']:\n    time.sleep(60)\n", encoding="utf-8")
        self.commit()

        with unittest.mock.patch.object(install, "READY_SECONDS", 2), self.assertRaisesRegex(install.InstallError, "within 2 seconds"):
            self.install()
        self.assertEqual([path.name for path in self.runtimes.iterdir()], [])

    def test_the_environment_never_points_the_runtime_at_other_code(self) -> None:
        with unittest.mock.patch.dict(os.environ, {"PYTHONPATH": "/elsewhere", "VIRTUAL_ENV": "/venv", "PYTHONHOME": "/home"}):
            cleaned = install.clean_environment()
        self.assertFalse({"PYTHONPATH", "VIRTUAL_ENV", "PYTHONHOME"} & set(cleaned))
        self.assertEqual(cleaned["PYTHONNOUSERSITE"], "1")


class CommandLineTests(unittest.TestCase):
    def test_the_runtime_command_reaches_the_installer(self) -> None:
        with unittest.mock.patch.object(install, "runtime", return_value=Path("/runtimes/v1")) as runtime, \
                unittest.mock.patch("sys.stdout"):
            code = install.main(["--repo", "/repo", "runtime", "--base", "/python", "--ref", "v1", "--root", "/runtimes"])

        self.assertEqual(code, 0)
        runtime.assert_called_once_with(Path("/repo"), "v1", "/python", Path("/runtimes"))

    def test_a_missing_ref_prints_what_to_do_not_a_traceback(self) -> None:
        source = Path(install.__file__).parents[1]
        with tempfile.TemporaryDirectory() as scratch:
            env = {**os.environ, "HEARTH_HOME": scratch, "PYTHONPATH": str(source)}
            result = subprocess.run([sys.executable, "-m", "hearth.install", "--repo", str(source.parent), "runtime", "--ref", "v0.0.0-missing",
                                     "--base", BASE, "--root", str(Path(scratch) / "runtimes")], env=env, capture_output=True, text=True, timeout=60)

        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertIn("v0.0.0-missing is not a commit or tag", result.stderr)
        self.assertIn("Next:", result.stderr)

    def test_a_folder_that_is_not_a_checkout_keeps_gits_own_error(self) -> None:
        with tempfile.TemporaryDirectory() as scratch, self.assertRaisesRegex(install.InstallError, "not a git repository"):
            install._commit(Path(scratch), "v1")


if __name__ == "__main__":
    unittest.main()
