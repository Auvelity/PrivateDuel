from base64 import urlsafe_b64encode
import hashlib
from http.client import HTTPConnection
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import ProxyHandler, build_opener
import zipfile

from tools import auth_service as operator
from tools import official_auth as auth


class AuthServiceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "auth-service.json"
        self.config = {"client": "101", "origin": "https://duel.example"}
        self.path.write_text(json.dumps(self.config), "utf-8")
        config = patch.object(auth, "SERVICE_CONFIG", self.path)
        config.start()
        self.addCleanup(config.stop)

    def test_package_origin_is_pinned_https(self):
        self.assertEqual(auth.service_config(), self.config)
        for url in ["http://duel.example", "https://user@duel.example", "https://127.0.0.1",
                    "https://duel.example#test", "https://duel.example/x", "https://duel.example?q=1"]:
            self.path.write_text(json.dumps(dict(self.config, origin=url)), "utf-8")
            with self.assertRaises(auth.LoginError):
                auth.service_config()
        self.path.write_text(json.dumps(dict(self.config, client_secret="forbidden")), "utf-8")
        with self.assertRaises(auth.LoginError):
            auth.service_config()

    def test_signin_opens_only_official_website_and_exchanges_once(self):
        exchange = []
        ticket = "c" * 64
        messages = []

        def request(config, action, body):
            self.assertEqual(config, self.config)
            exchange.append((action, body))
            if action == "begin":
                self.assertEqual(set(body), {"challenge"})
                return {"client": config["client"], "ticket": ticket}
            self.assertEqual(action, "exchange")
            self.assertEqual(set(body), {"ticket", "code", "verifier"})
            self.assertEqual(body["code"], "returned-code")
            self.assertEqual(body["ticket"], ticket)
            challenge = urlsafe_b64encode(hashlib.sha256(body["verifier"].encode()).digest()).decode().rstrip("=")
            self.assertEqual(challenge, exchange[0][1]["challenge"])
            return {"access_token": "short-grant", "expires_in": 99000}

        urls = []
        responses = []
        threads = []

        def simulate_browser(url):
            urls.append(url)
            params = parse_qs(urlsplit(url).query)

            def send():
                for state in ["wrong-state", params["state"][0]]:
                    conn = HTTPConnection(*auth.ADDRESS, timeout=3)
                    conn.request("GET", "/oauth/callback?" + urlencode({"state": state, "code": "returned-code"}))
                    res = conn.getresponse()
                    responses.append((res.status, res.read()))
                    conn.close()

            thread = threading.Thread(target=send, daemon=True)
            thread.start()
            threads.append(thread)
            return True

        # Ephemeral loopback port for this test. Do not interfere with the player's real listener.
        real_server = auth.HTTPServer

        def ephemeral(addr, handler):
            server = real_server(("127.0.0.1", 0), handler)
            address = patch.object(auth, "ADDRESS", server.server_address)
            address.start()
            self.addCleanup(address.stop)
            return server

        with patch.object(auth, "service_request", request), patch.object(auth, "HTTPServer", ephemeral), \
                patch.object(auth.webbrowser, "open", simulate_browser), patch.object(auth, "save_private") as save, \
                patch.object(auth.time, "time", return_value=900):
            auth.service_login(messages.append)
            save.assert_called_once_with(auth.CACHE, {"token": "short-grant", "until": 87300})
        threads[0].join(timeout=4)
        self.assertEqual([r[0] for r in responses], [400, 200])
        self.assertNotIn(b"returned-code", responses[-1][1])
        self.assertEqual(len(urls), 1)
        parts = urlsplit(urls[0])
        self.assertEqual((parts.scheme, parts.netloc, parts.path), ("https", "osu.ppy.sh", "/oauth/authorize"))
        args = parse_qs(parts.query)
        self.assertEqual(args["redirect_uri"], [auth.REDIRECT])
        self.assertEqual(args["scope"], ["public"])
        self.assertEqual(args["client_id"], ["101"])
        self.assertEqual(args["code_challenge_method"], ["S256"])
        self.assertEqual(args["code_challenge"], [exchange[0][1]["challenge"]])
        self.assertNotEqual(args["state"], [ticket])
        self.assertNotIn("code_verifier", args)
        self.assertEqual(len(exchange), 2)
        for value in ["returned-code", ticket, "short-grant", exchange[1][1]["verifier"]]:
            self.assertNotIn(value, "".join(messages))

    def test_cancel_and_wrong_client_never_replace_saved_signin(self):
        with patch.object(auth, "save_private") as save, patch.object(auth, "browser_code") as browser, \
                patch.object(auth, "service_request") as send:
            send.return_value = {"client": "102", "ticket": "a" * 64}
            with self.assertRaises(auth.LoginError):
                auth.service_login(lambda s: None)
            browser.assert_not_called()
            send.return_value = {"client": "101", "ticket": "a" * 64}
            browser.side_effect = auth.LoginError("取消")
            with self.assertRaises(auth.LoginError):
                auth.service_login(lambda s: None)
            self.assertEqual([c.args[1] for c in send.call_args_list], ["begin", "begin"])
            save.assert_not_called()

    @unittest.skipUnless(shutil.which("node"), "Node.js 24 is optional for client builds")
    def test_python_client_and_node_exchange_share_a_wire_format(self):
        node = shutil.which("node")
        version = int(subprocess.check_output([node, "-p", "process.versions.node.split('.')[0]"], text=True))
        if version < 24:
            self.skipTest("Node.js 24 required by the standalone service")
        script = """
            import {createAuthServer} from './auth/standalone.mjs';
            const send = async (url, init) => {
                if(url !== 'https://osu.ppy.sh/oauth/token' || init.body.get('code') !== 'local-auth-code')
                    return new Response(null, {status:400});
                return Response.json({scope:'identify public', access_token:'example', refresh_token:'omit', expires_in:900});
            };
            const server = createAuthServer({OSU_CLIENT_ID:'101', OSU_CLIENT_SECRET:'stub'}, send);
            server.listen(0, '127.0.0.1', () => console.log(server.address().port));
            setTimeout(() => process.exit(1),15000).unref();
        """
        with subprocess.Popen([node, "--input-type=module", "-e", script], cwd=operator.ROOT, text=True,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as server:
            try:
                port = int(server.stdout.readline())
                config = {"origin": "http://127.0.0.1:" + str(port), "client": "101"}
                with patch.object(auth, "service_config", return_value=config), \
                        patch.object(auth, "browser_code", return_value="local-auth-code"), \
                        patch.object(auth, "build_opener", return_value=build_opener(ProxyHandler({}), auth.DenyRedirect())), \
                        patch.object(auth, "save_grant") as save:
                    auth.service_login(lambda s: None)
                    save.assert_called_once_with({"access_token": "example", "expires_in": 900})
            finally:
                server.terminate()
                server.wait(timeout=5)

    def test_errors_are_local_and_redirects_are_refused(self):
        for status in [302, 400, 403, 410, 429, 500, 502, 503]:
            with patch.object(auth, "build_opener") as opener:
                opener.return_value.open.side_effect = HTTPError("private", status, "private", {}, BytesIO(b"private"))
                with self.assertRaises(auth.LoginError) as err:
                    auth.service_request(self.config, "begin", {"challenge": "test"})
                self.assertNotIn("private", str(err.exception))
                self.assertIsInstance(opener.call_args.args[0], auth.DenyRedirect)
                request = opener.return_value.open.call_args.args[0]
                self.assertEqual(request.full_url, "https://duel.example/v1/begin")
                self.assertEqual(request.get_method(), "POST")

    def test_only_private_magicdns_addresses_use_direct_tailnet_routing(self):
        def resolver(address):
            return [(0, 0, 0, "", (address, 443))]

        host = "https://duel.example.ts.net"
        with patch.object(auth.socket, "getaddrinfo") as resolve, patch.object(auth, "build_opener") as opener:
            for address in ("100.100.1.9", "fd7a:115c:a1e0::11"):
                resolve.return_value = resolver(address)
                auth.service_opener(host)
                self.assertIsInstance(opener.call_args.args[0], ProxyHandler)
                self.assertIsInstance(opener.call_args.args[1], auth.DenyRedirect)
            resolve.return_value = resolver("192.0.2.13")
            auth.service_opener(host)
            self.assertIsInstance(opener.call_args.args[0], auth.DenyRedirect)
            resolve.return_value = resolver("100.100.1.9")
            auth.service_opener("https://duel.example")
            self.assertIsInstance(opener.call_args.args[0], auth.DenyRedirect)

    def test_strict_callback(self):
        for path in ["/oauth/callback?state=s&state=&code=x", "https://other.example/oauth/callback?state=s&code=x",
                     "/oauth/callback?state=s&code=x#fragment"]:
            self.assertIsNone(auth.callback_code(path, "s"))
        self.assertEqual(auth.callback_code("/oauth/callback?state=s&code=x&code=", "s"), "")

    def test_operator_only_saves_public_descriptor_after_success(self):
        private = self.path.parent / ".local"
        url = "https://duel.example.ts.net"
        with patch.object(operator, "PRIVATE", private), patch.object(operator, "wait_ready") as ready:
            ready.side_effect = RuntimeError()
            with self.assertRaises(RuntimeError):
                operator.connect(url, "101")
            self.assertEqual(auth.service_config(), self.config)
            ready.side_effect = None
            operator.connect(url, "101")
            self.assertEqual(auth.service_config(), {"origin": url, "client": "101"})

    def test_host_fails_closed_when_tailscale_unavailable_or_in_use(self):
        from tools import auth_host
        info = {"BackendState": "Running", "Self": {"Online": True, "DNSName": "duel.example.ts.net."},
                "CurrentTailnet": {"MagicDNSEnabled": True}}
        self.assertEqual(auth_host.domain(info), "https://duel.example.ts.net")
        for invalid in [{}, dict(info, BackendState="Stopped"), dict(info, Self={"Online": True, "DNSName": "other.example"})]:
            with self.assertRaises(RuntimeError):
                auth_host.domain(invalid)
        with patch.object(auth_host, "ts_info", side_effect=[info, {"TCP": {"443": {}}}]):
            with self.assertRaises(RuntimeError):
                auth_host.status()

    def test_update_prebuilt_archive_only_changes_public_config(self):
        archive = self.path.with_name("in.zip")
        output = self.path.with_name("out.zip")
        with zipfile.ZipFile(archive, "w") as target:
            for name in ("duel_worker.py", "tools/official_auth.py"):
                target.write(operator.ROOT / name, "PrivateDuel/" + name)
            target.writestr("PrivateDuel/game/osu.Game.dll", "service-login".encode("utf-16-le"))
            target.writestr("PrivateDuel/auth-service.json", "{}")
        operator.patch_release(archive, output, self.config)
        with zipfile.ZipFile(output) as result:
            self.assertEqual(len(result.namelist()), 4)
            self.assertEqual(json.loads(result.read("PrivateDuel/auth-service.json")), self.config)
