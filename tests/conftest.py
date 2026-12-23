import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1"


@pytest.fixture
def web():
    """A small web server: pages[path] = body, or a function that gets the JSON request."""
    pages, requests = {}, []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            size = int(self.headers.get("Content-Length") or 0)
            sent = json.loads(self.rfile.read(size)) if size else None
            requests.append((self.path, sent))
            answer = pages.get(self.path.split("?")[0])
            answer = answer(sent) if callable(answer) else answer
            status, answer = answer if isinstance(answer, tuple) else (200 if answer is not None else 404, answer)
            data = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_POST = do_GET

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.pages, server.requests, server.url = pages, requests, f"http://127.0.0.1:{server.server_port}"
    yield server
    server.shutdown()


@pytest.fixture
def claude_api(web, monkeypatch):
    """The API as the real SDK sees it. claude_api.answers holds the JSON the model returns."""
    monkeypatch.setenv("ANTHROPIC_BASE_URL", web.url)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    web.stop, web.answers = "end_turn", {}

    def messages(request):
        fields = request["output_config"]["format"]["schema"]["properties"]
        answer = next(a for name, a in web.answers.items() if name in fields)
        return {"id": "msg_1", "type": "message", "role": "assistant", "model": request["model"],
                "content": [{"type": "text", "text": json.dumps(answer)}], "stop_reason": web.stop,
                "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}

    web.pages["/v1/messages"] = messages
    return web
