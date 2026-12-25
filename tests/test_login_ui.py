#!/usr/bin/env python3
"""本机浏览器登录页的离线回归（本地 fake 爱思创站点，不触达真实站点）。"""

from __future__ import annotations

import json
import os
import re
import io
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import assign  # noqa: E402
from fake_asc import FakeAscServer  # noqa: E402


def _env_for(base_url: str | None, auth_file: Path) -> dict[str, str]:
    env = os.environ.copy()
    for key in ("ASC_AUTH_JSON", "ASC_PHONE", "ASC_PASSWORD"):
        env.pop(key, None)
    env["ASC_AUTH_FILE"] = str(auth_file)
    env["PYTHONUTF8"] = "1"
    if base_url:
        env["ASC_BASE_URL"] = base_url
    else:
        env.pop("ASC_BASE_URL", None)
    return env


class LoginPageTest(unittest.TestCase):
    def _wait_for_url(self, err_path: Path, proc: subprocess.Popen,
                      timeout: float = 10.0) -> str:
        deadline = time.monotonic() + timeout
        last = ""
        while time.monotonic() < deadline:
            if err_path.exists():
                last = err_path.read_text(encoding="utf-8", errors="replace")
                match = re.search(
                    r"http://127\.0\.0\.1:\d+/[A-Za-z0-9_-]+/", last,
                )
                if match:
                    return match.group(0)
            if proc.poll() is not None:
                self.fail("登录进程在输出地址前就退出了：\n" + last)
            time.sleep(0.05)
        self.fail("等待登录页地址超时：\n" + last)

    def test_browser_login_page_saves_credentials(self):
        with FakeAscServer() as srv, tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            auth_path = tmp / "auth.json"
            err_path = tmp / "login-stderr.txt"
            env = _env_for(srv.base_url, auth_path)
            err_file = open(err_path, "w", encoding="utf-8")
            proc = subprocess.Popen(
                [sys.executable, str(SCRIPTS / "asc_api.py"), "login",
                 "--no-open", "--timeout", "20"],
                cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=err_file,
                text=True, encoding="utf-8", errors="replace",
            )
            try:
                url = self._wait_for_url(err_path, proc)

                # 没有一次性 token 的地址不能访问。
                origin = "/".join(url.split("/")[:3])
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(origin + "/", timeout=5)
                self.assertEqual(ctx.exception.code, 404)

                with urllib.request.urlopen(url, timeout=5) as resp:
                    page = resp.read().decode("utf-8")
                self.assertIn("登录爱思创", page)
                self.assertIn('name="phone"', page)
                self.assertIn('type="password"', page)
                match = re.search(r'<form[^>]+action="([^"]+)"', page)
                self.assertIsNotNone(match)
                post_url = urllib.parse.urljoin(url, match.group(1))

                empty = urllib.parse.urlencode({
                    "phone": "13800000000", "password": "",
                }).encode("utf-8")
                bad_req = urllib.request.Request(
                    post_url, data=empty,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
                with self.assertRaises(urllib.error.HTTPError) as bad_ctx:
                    urllib.request.urlopen(bad_req, timeout=5)
                self.assertEqual(bad_ctx.exception.code, 400)
                bad_page = bad_ctx.exception.read().decode("utf-8")
                self.assertIn("请输入手机号和密码", bad_page)

                data = urllib.parse.urlencode({
                    "phone": "13800000000", "password": "pw-test",
                }).encode("utf-8")
                req = urllib.request.Request(
                    post_url, data=data,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    done = resp.read().decode("utf-8")
                self.assertIn("登录成功", done)
                self.assertNotIn("pw-test", done)

                rc = proc.wait(timeout=15)
                out = proc.stdout.read()
                err = err_path.read_text(encoding="utf-8")
                self.assertEqual(rc, 0, (out, err))
                result = json.loads(out)
                self.assertTrue(result["ok"])
                self.assertEqual(result["id"], 487)
                self.assertEqual(result["role"], "teacher")
                self.assertNotIn("pw-test", out)
                self.assertNotIn("pw-test", err)

                saved = json.loads(auth_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["satoken"], "test-satoken")
                logins = [r for r in srv.state.requests
                          if r["path"] == "/login/loginByPassword"]
                self.assertEqual(len(logins), 1)
                self.assertEqual(logins[0]["body"], {
                    "phone": "13800000000", "password": "pw-test",
                })

                who = subprocess.run(
                    [sys.executable, str(SCRIPTS / "asc_api.py"), "whoami"],
                    cwd=str(ROOT), env=env, capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=30,
                )
                self.assertEqual(who.returncode, 0, who.stderr)
                self.assertTrue(json.loads(who.stdout)["ok"])
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
                err_file.close()
                if proc.stdout:
                    proc.stdout.close()


class AuthRequiredTest(unittest.TestCase):
    def test_whoami_without_auth_reports_code(self):
        with tempfile.TemporaryDirectory() as td:
            env = _env_for(None, Path(td) / "missing.json")
            p = subprocess.run(
                [sys.executable, str(SCRIPTS / "asc_api.py"), "whoami"],
                cwd=str(ROOT), env=env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=30,
            )
            self.assertEqual(p.returncode, 1)
            out = json.loads(p.stdout)
            self.assertEqual(out["ok"], False)
            self.assertEqual(out["code"], "AUTH_REQUIRED")

    def test_assign_without_auth_reports_code(self):
        with tempfile.TemporaryDirectory() as td:
            env = _env_for(None, Path(td) / "missing.json")
            p = subprocess.run(
                [sys.executable, str(SCRIPTS / "assign.py"), "find-class",
                 "--date", "2026-12-27", "--time", "13:30", "--json"],
                cwd=str(ROOT), env=env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=30,
            )
            self.assertEqual(p.returncode, 1)
            out = json.loads(p.stdout)
            self.assertEqual(out["ok"], False)
            self.assertEqual(out["code"], "AUTH_REQUIRED")
            self.assertIn("login", out["hint"])


class FirstUseAutoLoginTest(unittest.TestCase):
    def test_interactive_terminal_opens_login_and_continues(self):
        class Tty(io.StringIO):
            def isatty(self):
                return True

        with mock.patch.object(assign, "needs_first_login", return_value=True), \
                mock.patch.object(assign, "interactive_login",
                                  return_value={"ok": True, "role": "teacher",
                                                "id": 487}) as login, \
                mock.patch.object(sys, "stdin", Tty()), \
                mock.patch.object(sys, "stdout", Tty()):
            assign.maybe_first_use_login(SimpleNamespace(json=False))
        login.assert_called_once()

    def test_json_and_non_tty_modes_do_not_open_login(self):
        with mock.patch.object(assign, "needs_first_login", return_value=True), \
                mock.patch.object(assign, "interactive_login") as login, \
                mock.patch.object(sys, "stdin", io.StringIO()), \
                mock.patch.object(sys, "stdout", io.StringIO()):
            assign.maybe_first_use_login(SimpleNamespace(json=True))
            assign.maybe_first_use_login(SimpleNamespace(json=False))
        login.assert_not_called()


if __name__ == "__main__":
    unittest.main()
