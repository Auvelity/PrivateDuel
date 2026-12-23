from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import io
import json

import duel


class PrivateConfigTests(TestCase):
    def test_local_config_round_trip_never_overwrites(self):
        with TemporaryDirectory() as folder:
            web = Path(folder)
            local = web / ".local"
            (web / ".env.example").write_text("APP_URL=http://localhost:8080\n", encoding="utf8")
            with patch.object(duel, "WEB", web), patch.object(duel, "LOCAL", local), patch("sys.stdout", new_callable=io.StringIO):
                duel.init()
                original = (web / ".env").read_text(encoding="utf8")
                self.assertIn("NGINX_PORT=127.0.0.1:8080", original)
                cfg = json.loads((local / "server.json").read_text())
                self.assertTrue(cfg["SHARED_INTEROP_SECRET"])
                self.assertIn("SHARED_INTEROP_SECRET=" + cfg["SHARED_INTEROP_SECRET"], original)
                with self.assertRaises(ValueError):
                    duel.init()
                self.assertEqual(original, (web / ".env").read_text())
                with self.assertRaises(ValueError):
                    duel.configure()
                (web / "storage").mkdir()
                (web / "storage/oauth-public.key").touch()
                with patch("builtins.input", return_value="42"), patch("duel.getpass.getpass", return_value="fixture"):
                    duel.configure()
                    with self.assertRaises(ValueError):
                        duel.configure()
                server = json.loads((local / "server.json").read_text())
                client = json.loads((local / "client.json").read_text())
                self.assertEqual(server["DUEL_CLIENT_ID"], client["DUEL_CLIENT_ID"])
                self.assertNotIn("DUEL_CLIENT_SECRET", server)
                self.assertNotIn("SHARED_INTEROP_SECRET", client)
