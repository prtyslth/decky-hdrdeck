"""Exercises hdrdeck.net.Http against a local HTTP server (aiohttp or urllib path)."""

import gzip
import http.server
import os
import tempfile
import threading
import unittest

import helpers  # noqa: F401  (sets sys.path)

from hdrdeck import net


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path == "/file.bin":
            body = b"x" * 300000
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/gzipped.bin":
            # Content-Length is the compressed size; the client unpacks to 300000 bytes.
            body = gzip.compress(b"x" * 300000)
            self.send_response(200)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/file.bin")
            self.end_headers()
        elif self.path == "/broken":
            body = b"page still rendered"
            self.send_response(500)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/ua":
            body = (self.headers.get("User-Agent", "") + "|" + self.headers.get("Referer", "")).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def log_message(self, *args):
        pass


class HttpTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    async def test_download_follows_redirect_and_reports_progress(self):
        seen = []

        async def progress(done, total):
            seen.append((done, total))

        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "sub", "file.bin")
            result = await net.Http().download(self.base + "/redirect", dest, progress=progress)
            self.assertEqual(result.size, 300000)
            self.assertEqual(os.path.getsize(dest), 300000)
            self.assertTrue(result.final_url.endswith("/file.bin"))
            self.assertEqual(seen[-1][0], 300000)
            self.assertFalse(os.path.exists(dest + ".part"))

    async def test_progress_never_passes_the_total(self):
        seen = []

        async def progress(done, total):
            seen.append((done, total))

        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "file.bin")
            await net.Http().download(self.base + "/gzipped.bin", dest, progress=progress)
            # Whatever ends up on disk (the unpacked or the gzip bytes), progress stays within 100%.
            self.assertTrue(all(total == 0 or done <= total for done, total in seen), seen[-3:])

    async def test_errors(self):
        http = net.Http()
        with self.assertRaises(net.HttpError):
            await http.get_text(self.base + "/missing")
        status, text = await http.get_text(self.base + "/broken", accept_error_body=True)
        self.assertEqual((status, text), (500, "page still rendered"))
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(net.HttpError):
                await http.download(self.base + "/missing", os.path.join(tmp, "x"))
            self.assertEqual(os.listdir(tmp), [])

    async def test_headers(self):
        _, text = await net.Http().get_text(self.base + "/ua", headers={"Referer": "https://reshade.me/"})
        self.assertEqual(text, net.USER_AGENT + "|https://reshade.me/")

    def test_backend_in_use(self):
        print(f"\n[net] aiohttp backend: {net._HAVE_AIOHTTP}")


if __name__ == "__main__":
    unittest.main()
