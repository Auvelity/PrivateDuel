"""Offline checks for portable builds, Unix workers and temporary credentials."""
import json
import os
from pathlib import Path
import socketserver
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from tools import pack_linux


class LinuxBundleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.build = Path(tmp.name)

    def assets(self, lib, target="net10.0"):
        manifest = {"runtimeTarget": {"name": target}, "targets": {target: {"Test/1.0": lib}}}
        (self.build / "App.deps.json").write_text(json.dumps(manifest), "utf8")
        return pack_linux.assets(self.build, "App")

    def test_portable_dependencies(self):
        native = "runtimes/linux-x64/native/libexample.so"
        (self.build / native).parent.mkdir(parents=True)
        (self.build / native).touch()
        files = self.assets({
            "runtime": {"lib/net8.0/osu.Game.Resources.dll": {}, "lib/net10.0/Managed.dll": {}},
            "resources": {"lib/net10.0/zh-Hans/UI.resources.dll": {}},
            "runtimeTargets": {
                native: {"rid": "linux-x64"},
                "runtimes/unix/lib/net10.0/Unix.dll": {"rid": "unix"},
                "runtimes/win-x64/native/Example.dll": {"rid": "win-x64"},
                "runtimes/linux-arm64/native/other.so": {"rid": "linux-arm64"},
            },
        })
        self.assertEqual(files, {"App.dll", "App.deps.json", "App.runtimeconfig.json", native,
                                 "Unix.dll", "Managed.dll", "zh-Hans/UI.resources.dll"})

    def test_reject_incompatible_or_escaping_assets(self):
        with self.assertRaises(ValueError):
            self.assets({}, "net10.0/win-x64")
        for path in ("../outside.dll", "/absolute.so", "lib\\bad.so"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.assets({"native": {path: {}}})

    def test_launcher_is_a_unix_script(self):
        script = (pack_linux.ROOT / "PrivateDuel.sh").read_bytes()
        self.assertTrue(script.startswith(b"#!/bin/sh\n"))
        self.assertNotIn(b"\r", script)


@unittest.skipUnless(sys.platform == "linux", "Linux sockets and advisory locks")
class LinuxSessionTests(unittest.TestCase):
    def test_shortcut_handles_spaces_unicode_and_percent(self):
        from tools import linux_launcher as launcher
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, XDG_DATA_HOME=tmp):
            launcher.add_shortcut(Path(tmp) / "游戏 100%")
            item = Path(tmp) / "applications/PrivateDuel.desktop"
            self.assertIn(f'Exec="{tmp}/游戏 100%%/PrivateDuel.sh"\n', item.read_text("utf8"))
            item.write_text("Existing entry", "utf8")
            with self.assertRaises(RuntimeError):
                launcher.add_shortcut(Path(tmp))
            self.assertEqual(item.read_text("utf8"), "Existing entry")

    def test_grant_lives_only_in_current_session(self):
        from tools import linux_launcher as launcher, official_auth as auth
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            endpoint = str(Path(tmp) / "session")
            with patch.dict(os.environ, PRIVATE_DUEL_SESSION=endpoint):
                self.assertEqual(auth.access(), "")
                with socketserver.UnixStreamServer(endpoint, launcher.Session) as server:
                    server.grant = None
                    thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
                    thread.start()
                    try:
                        grant = {"access_token": "local-test", "expires_in": 120}
                        auth.save_grant(grant)
                        self.assertEqual(auth.access(), "local-test")
                        auth.forget()
                        self.assertEqual(auth.access(), "")
                        auth.save_grant(grant)
                        server.grant["until"] = time.time() - 1
                        self.assertEqual(auth.access(), "")
                        self.assertIsNone(server.grant)
                        auth.save_grant(grant)
                    finally:
                        server.shutdown()
                        thread.join()
                self.assertEqual(auth.access(), "")
                self.assertEqual(list(Path(tmp).iterdir()), [Path(endpoint)])
                with self.assertRaises(auth.LoginError):
                    auth.save_grant(grant)

    def test_worker_lock_is_released(self):
        from tools import ghost_library
        with tempfile.TemporaryDirectory() as tmp:
            with ghost_library.exclusive(Path(tmp)):
                with self.assertRaisesRegex(RuntimeError, "busy"), ghost_library.exclusive(Path(tmp)):
                    self.fail("A second worker acquired the lock")
            with ghost_library.exclusive(Path(tmp)):
                pass
