"""Loopback-only CORS relay for the beiluoxi.xyz OpenAI-compatible API."""

from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import argparse
import json


UPSTREAM = "https://beiluoxi.xyz"
ALLOWED_HEADERS = "Authorization, Content-Type, OpenAI-Organization, OpenAI-Project, Accept"
FORWARDED_HEADERS = (
    "Authorization",
    "Content-Type",
    "Accept",
    "OpenAI-Organization",
    "OpenAI-Project",
)
RESPONSE_HEADERS = ("Content-Type", "Retry-After", "Cache-Control", "OpenAI-Request-ID")


class SameHostRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, request, file_pointer, code, message, headers, new_url):
        target = urlsplit(new_url)
        if target.scheme != "https" or target.hostname != "beiluoxi.xyz":
            return None
        return super().redirect_request(request, file_pointer, code, message, headers, new_url)


UPSTREAM_OPENER = build_opener(SameHostRedirectHandler)


def allowed_origin(origin):
    if origin == "null" or origin == "https://ymrwithnoworry.github.io":
        return True
    parsed = urlsplit(origin or "")
    return parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"}


class ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def end_headers(self):
        self.send_header("Connection", "close")
        super().end_headers()

    def log_message(self, _format, *_args):
        return

    def add_cors_headers(self):
        origin = self.headers.get("Origin")
        if origin and allowed_origin(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", ALLOWED_HEADERS)
        if self.headers.get("Access-Control-Request-Private-Network") == "true":
            self.send_header("Access-Control-Allow-Private-Network", "true")

    def send_json_error(self, status, message):
        body = json.dumps({"error": {"message": message}}).encode("utf-8")
        self.send_response(status)
        self.add_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def validate_path(self):
        path = urlsplit(self.path).path
        segments = unquote(path).split("/")
        if not path.startswith("/v1/") or any(part in {".", ".."} for part in segments):
            self.send_json_error(404, "Only /v1/ API paths are proxied")
            return False
        return True

    def do_OPTIONS(self):
        if not self.validate_path():
            return
        origin = self.headers.get("Origin")
        if origin and not allowed_origin(origin):
            self.send_json_error(403, "This page origin is not allowed by the local proxy")
            return
        self.send_response(204)
        self.add_cors_headers()
        self.end_headers()

    def do_GET(self):
        self.proxy_request()

    def do_POST(self):
        self.proxy_request()

    def proxy_request(self):
        if not self.validate_path():
            return
        origin = self.headers.get("Origin")
        if origin and not allowed_origin(origin):
            self.send_json_error(403, "This page origin is not allowed by the local proxy")
            return

        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_json_error(400, "Invalid Content-Length")
            return
        body = self.rfile.read(content_length) if content_length else None
        headers = {
            name: self.headers[name]
            for name in FORWARDED_HEADERS
            if self.headers.get(name) is not None
        }
        request = Request(UPSTREAM + self.path, data=body, headers=headers, method=self.command)

        try:
            response = UPSTREAM_OPENER.open(request, timeout=240)
        except HTTPError as error:
            response = error
        except URLError as error:
            self.send_json_error(502, "Upstream request failed: " + str(error.reason))
            return

        with response:
            self.send_response(response.status)
            self.add_cors_headers()
            for name in RESPONSE_HEADERS:
                value = response.headers.get(name)
                if value:
                    self.send_header(name, value)
            self.end_headers()
            try:
                while True:
                    chunk = response.read(64 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except BrokenPipeError:
                pass


def main():
    parser = argparse.ArgumentParser(description="Run a loopback CORS relay for beiluoxi.xyz")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = HTTPServer(("127.0.0.1", args.port), ProxyHandler)
    print("Proxy listening at http://127.0.0.1:{}".format(args.port))
    print("Press Ctrl+C to stop. API keys are forwarded in memory and are not logged or saved.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
