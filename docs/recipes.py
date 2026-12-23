"""Local HTTP and Unix socket services for browser checks and recordings."""

# FastAPI needs the locally imported WebSocket annotation at route registration.
# ruff: noqa: I002
import threading
import time
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer


class Server(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@contextmanager
def serve(directory):
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(Server, directory=str(directory))) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join()


@contextmanager
def unix_service(path):
    """Run only the socket examples against a private, temporary Unix socket."""
    import uvicorn
    from fastapi import FastAPI, Response, WebSocket

    app = FastAPI()

    @app.get("/version")
    async def version():
        return {"version": "1.0"}

    @app.get("/status")
    async def status():
        return {"status": "ready"}

    @app.get("/sse")
    async def events():
        return Response("data: first\n\ndata: second\n\n", media_type="text/event-stream")

    @app.websocket("/ws")
    async def echo(socket: WebSocket):
        await socket.accept()
        await socket.send_text(await socket.receive_text())
        await socket.close()

    config = uvicorn.Config(app, uds=str(path), ws="wsproto", log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while not server.started:
            if not thread.is_alive() or time.monotonic() >= deadline:
                raise RuntimeError("The Unix socket demo service did not start")
            time.sleep(0.01)
        yield
    finally:
        server.should_exit = True
        thread.join(timeout=5)
