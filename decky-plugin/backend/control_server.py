from __future__ import annotations

import json
import logging
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .audio_pipeline import AudioPipeline, AudioPipelineError
from .pairing import PairingManager

logger = logging.getLogger("audiobeam.control_server")

DECK_NAME = socket.gethostname().split(".")[0]


def _extract_token(headers, body: dict) -> str | None:
    token = body.get("token")
    if token:
        return str(token)
    auth = headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[len("Bearer ") :].strip()
    return None


def make_handler(pairing: PairingManager, audio: AudioPipeline) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "AudioBeam/0.1"

        def log_message(self, fmt: str, *args) -> None:
            logger.debug("%s - %s", self.address_string(), fmt % args)

        def _send_json(self, status: int, payload: dict) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                return {}
            return parsed if isinstance(parsed, dict) else {}

        def do_GET(self) -> None:
            if self.path == "/status":
                self._send_json(
                    200,
                    {
                        "deck_name": DECK_NAME,
                        "streaming": audio.is_streaming(),
                        "client_name": audio.client_name,
                    },
                )
                return
            self._send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:
            body = self._read_json()

            if self.path == "/pair":
                pin = str(body.get("pin", ""))
                client_name = str(body.get("client_name", "Mac"))
                token = pairing.redeem_pin(pin, client_name)
                if token is None:
                    self._send_json(403, {"error": "invalid_pin"})
                    return
                self._send_json(200, {"token": token, "deck_name": DECK_NAME})
                return

            client_name = pairing.client_for_token(_extract_token(self.headers, body))
            if client_name is None:
                self._send_json(401, {"error": "unauthorized"})
                return

            if self.path == "/start":
                receiver_ip = body.get("receiver_ip")
                receiver_port = body.get("receiver_port")
                if not isinstance(receiver_ip, str) or not isinstance(receiver_port, int):
                    self._send_json(400, {"error": "missing_receiver_info"})
                    return
                try:
                    fmt = audio.start(receiver_ip, receiver_port, client_name)
                except AudioPipelineError as exc:
                    logger.exception("failed to start audio pipeline")
                    self._send_json(500, {"error": "pipeline_failed", "detail": str(exc)})
                    return
                self._send_json(200, {"deck_name": DECK_NAME, **fmt})
                return

            if self.path == "/stop":
                audio.stop()
                self._send_json(200, {"stopped": True})
                return

            self._send_json(404, {"error": "not_found"})

    return Handler


class ControlServer:
    """Background HTTP/JSON control channel the Mac app calls to pair and start/stop streaming."""

    def __init__(self, pairing: PairingManager, audio: AudioPipeline, port: int = 5899):
        self.pairing = pairing
        self.audio = audio
        self.port = port
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._httpd is not None

    def start(self) -> None:
        if self._httpd is not None:
            return
        handler = make_handler(self.pairing, self.audio)
        self._httpd = ThreadingHTTPServer(("0.0.0.0", self.port), handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        logger.info("control server listening on port %s", self.port)

    def stop(self) -> None:
        if self._httpd is None:
            return
        self._httpd.shutdown()
        self._httpd.server_close()
        self._httpd = None
        self._thread = None
