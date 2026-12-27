"""Loopback-only tests for the optional local model provider."""

import json
import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

import local_model


def reply(content, **extras):
    message = {"role": "assistant", "content": content, **extras}
    return json.dumps({"choices": [{"message": message}]}).encode()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        server = self.server
        body = self.rfile.read(int(self.headers["Content-Length"]))
        server.requests.append((self.path, self.headers, json.loads(body)))
        payload, delay = server.payload, server.delay
        self.send_response(server.status)
        if server.status == 307:
            self.send_header("Location", "/different")
        if server.with_length:
            self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if delay:
            time.sleep(delay)
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass


class ProviderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/v1/chat/completions"
        thread = threading.Thread(target=cls.server.serve_forever, kwargs={"poll_interval": .02})
        thread.start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        self.server.requests = []
        self.server.status = 200
        self.server.delay = 0
        self.server.with_length = True
        self.server.payload = reply('{"score":7}')

    def run_model(self, **fields):
        return local_model.generate(self.url, "example", {"prompt": "Answer as JSON.", **fields})

    def test_exact_endpoint_without_proxies_or_secrets(self):
        with patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:1", "NO_PROXY": "",
                                     "OPENAI_API_KEY": "do-not-read"}):
            self.assertEqual(self.run_model(expected=7, id="hidden"), {"score": 7})
        path, headers, body = self.server.requests[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertIsNone(headers.get("Authorization"))
        self.assertIsNone(headers.get("Proxy-Authorization"))
        self.assertNotIn("hidden", json.dumps(body))
        self.assertNotIn("expected", json.dumps(body))
        self.assertEqual(body["messages"], [{"role": "user", "content": "Answer as JSON."}])
        self.assertFalse(body["stream"])
        self.assertEqual(body["model"], "example")

    def test_multimodal_payload(self):
        image = "data:image/png;base64,iVBORw0KGgo="
        self.run_model(image=image, audio="data:audio/wav;base64,UklGRg==")
        body = self.server.requests[0][2]
        self.assertEqual(body["messages"][0]["content"], [
            {"type": "text", "text": "Answer as JSON."},
            {"type": "image_url", "image_url": {"url": image}},
            {"type": "input_audio", "input_audio": {"data": "UklGRg==", "format": "wav"}},
        ])

    def test_reject_bad_endpoints_before_connecting(self):
        for endpoint in [
            self.url + "/other", self.url + "?token=private", self.url + "#foo",
            self.url + "\n", self.url.replace("127.0.0.1", "localhost"),
            self.url.replace("127.0.0.1", "127.1"), self.url.replace("127.0.0.1", "[::1]"),
            self.url.replace("127.0.0.1", "private@127.0.0.1"), self.url.replace("http:", "https:"),
            "http://127.0.0.1:0/v1/chat/completions", "http://127.0.0.1:65536/v1/chat/completions",
            "http://127.0.0.1/v1/chat/completions", "http://example.invalid:8000/v1/chat/completions",
        ]:
            with self.subTest(endpoint=endpoint), patch("local_model.http.client.HTTPConnection") as conn:
                with self.assertRaisesRegex(ValueError, "^invalid loopback endpoint$"):
                    local_model.generate(endpoint, "example", {"prompt": "abc"})
                conn.assert_not_called()

    def test_bad_fixture_does_not_send_request(self):
        for fields in [{"prompt": ""}, {"image": "https://example.invalid"},
                       {"audio": "file:///test.wav"}, {"image": "data:image/png;base64,!"},
                       {"audio": "data:audio/wav;base64,"}]:
            with self.assertRaisesRegex(ValueError, "^invalid local model request$"):
                self.run_model(**fields)
        self.assertFalse(self.server.requests)

    def test_raw_json_values(self):
        for answer in [None, False, "hello", 42, [1, 2.5], {"nested": ["ö"]}]:
            self.server.payload = reply(" \n" + json.dumps(answer) + " ")
            self.assertEqual(self.run_model(), answer)

    def test_malformed_and_nonfinite_data_do_not_leak(self):
        bad = ["private", "json\n42\nend", "[] {}", '{"a":{"x":1,"x":2}}',
               "NaN", "Infinity", "-Infinity", "[1e999]", ""]
        for data in [
            *(reply(value) for value in bad), reply(None), reply({"private": True}),
            reply("7", tool_calls=[{"id": "private"}]), reply("7", function_call={"name": "private"}),
            b'{"error":"private"}', b'{"choices":[]}', b'{"choices":null}',
            b'{"choices":[{"message":{"content":"1","content":"2"}}]}',
        ]:
            self.server.payload = data
            with self.assertRaisesRegex(ValueError, "^invalid local model response$"):
                self.run_model()

    def test_no_redirects_or_provider_error_text(self):
        for status in [307, 401, 500]:
            self.server.status = status
            self.server.payload = b"private"
            with self.assertRaisesRegex(ValueError, "^local model unavailable$"):
                self.run_model()
        self.assertEqual(len(self.server.requests), 3)

    def test_size_cap_with_and_without_content_length(self):
        for self.server.with_length in [True, False]:
            with patch.object(local_model, "_RESPONSE_LIMIT", 24):
                with self.assertRaisesRegex(ValueError, "^local model unavailable$"):
                    self.run_model()

    def test_timeout(self):
        self.server.delay = .15
        with patch.object(local_model, "_TIMEOUT", .04):
            with self.assertRaisesRegex(ValueError, "^local model unavailable$"):
                self.run_model()


if __name__ == "__main__":
    unittest.main()
