"""Local Streamer.bot bridge used by Raphael Live Guardian.

TikFinity documents custom chatbot messages via Streamer.bot. Raphael therefore
invokes one user-created Streamer.bot action by name and passes a single
"message" argument. The bridge is deliberately restricted to localhost.
"""
from __future__ import annotations

import json
import queue
import threading
import time
import uuid
from urllib.parse import urlparse

try:
    import websocket
except Exception:
    websocket = None


class BridgeError(RuntimeError):
    pass


def validate_local_ws_url(value: str) -> str:
    raw = str(value or "").strip() or "ws://127.0.0.1:8080/"
    try:
        parsed = urlparse(raw)
    except Exception:
        raise BridgeError("Invalid Streamer.bot WebSocket URL") from None
    if parsed.scheme != "ws":
        raise BridgeError("Streamer.bot bridge must use local ws://")
    host = (parsed.hostname or "").strip().lower()
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise BridgeError("Streamer.bot bridge is restricted to this computer")
    try:
        port = parsed.port or 8080
    except ValueError:
        raise BridgeError("Invalid Streamer.bot WebSocket port") from None
    if not 1 <= port <= 65535:
        raise BridgeError("Invalid Streamer.bot WebSocket port")
    path = parsed.path or "/"
    if parsed.query or parsed.fragment or parsed.username or parsed.password:
        raise BridgeError("Streamer.bot WebSocket URL contains unsupported fields")
    shown_host = f"[{host}]" if ":" in host else host
    return f"ws://{shown_host}:{port}{path}"


def _clean_message(value: str) -> str:
    text = " ".join(str(value or "").replace("\r", " ").replace("\n", " ").split())
    return text[:220]


class StreamerBotClient:
    def __init__(self, url: str, action_name: str, timeout: float = 4.0):
        self.url = validate_local_ws_url(url)
        self.action_name = str(action_name or "").strip()[:100]
        self.timeout = max(1.0, min(10.0, float(timeout)))
        if not self.action_name:
            raise BridgeError("Streamer.bot action name is required")

    def _connect(self):
        if websocket is None:
            raise BridgeError("websocket-client package is unavailable")
        try:
            ws = websocket.create_connection(self.url, timeout=self.timeout)
            ws.settimeout(self.timeout)
            return ws
        except Exception:
            raise BridgeError("Could not connect to the local Streamer.bot WebSocket server") from None

    @staticmethod
    def _recv_json(ws):
        try:
            raw = ws.recv()
            value = json.loads(raw)
            return value if isinstance(value, dict) else {}
        except Exception:
            raise BridgeError("Streamer.bot returned an invalid or timed-out response") from None

    def _request(self, payload: dict) -> dict:
        ws = self._connect()
        request_id = str(payload.get("id") or uuid.uuid4())
        payload = dict(payload, id=request_id)
        try:
            # Streamer.bot begins with a Hello frame. Ignore it and any unrelated
            # event frames while waiting for our request id.
            try:
                first = self._recv_json(ws)
            except BridgeError:
                first = {}
            if first.get("id") == request_id:
                return first
            ws.send(json.dumps(payload, ensure_ascii=True, separators=(",", ":")))
            for _ in range(8):
                response = self._recv_json(ws)
                if str(response.get("id") or "") == request_id:
                    return response
            raise BridgeError("Streamer.bot did not answer the Raphael request")
        finally:
            try:
                ws.close()
            except Exception:
                pass

    def probe(self) -> dict:
        response = self._request({"request": "GetActions"})
        if str(response.get("status") or "").lower() != "ok":
            raise BridgeError("Streamer.bot rejected the action-list request")
        actions = response.get("actions") if isinstance(response.get("actions"), list) else []
        match = next((
            action for action in actions
            if isinstance(action, dict) and str(action.get("name") or "") == self.action_name
        ), None)
        if match is None:
            raise BridgeError(f'Streamer.bot action "{self.action_name}" was not found')
        if match.get("enabled") is False:
            raise BridgeError(f'Streamer.bot action "{self.action_name}" is disabled')
        return {"ok": True, "action_id": str(match.get("id") or ""), "action_name": self.action_name}

    def send_message(self, message: str) -> None:
        if not self.bridge_verified():
            error = "Outbound bridge has not been verified; click Test Bridge first"
            with self._lock:
                self.last_error = error
            if callable(callback):
                callback(False, error, context)
            return False
        cleaned = _clean_message(message)
        if not cleaned:
            raise BridgeError("Refusing to send an empty chat message")
        response = self._request({
            "request": "DoAction",
            "action": {"name": self.action_name},
            "args": {"message": cleaned},
        })
        if str(response.get("status") or "").lower() != "ok":
            error = str(response.get("error") or response.get("message") or "").lower()
            if "auth" in error:
                raise BridgeError("Streamer.bot requires authentication for this request")
            raise BridgeError("Streamer.bot rejected the Raphael chat-message action")


class OutboundChatBridge:
    """Small serialized sender with a global anti-spam delay."""

    def __init__(self, settings: dict, log=None):
        self.settings = dict(settings or {})
        self.log = log
        self.jobs = queue.Queue(maxsize=16)
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._worker, daemon=True, name="Raphael-Guardian-Chat")
        self._lock = threading.RLock()
        self.sent = 0
        self.failed = 0
        self.last_error = ""
        self.last_sent_at = 0.0
        self._verified_bridge = None
        self.thread.start()

    @staticmethod
    def _bridge_identity(settings: dict) -> tuple[str, str]:
        url = validate_local_ws_url(settings.get("moderation_streamerbot_ws", "ws://127.0.0.1:8080/"))
        action = str(settings.get("moderation_streamerbot_action", "Raphael TikFinity Chat Message") or "").strip()[:100]
        return url, action

    def update(self, settings: dict) -> None:
        with self._lock:
            previous = self._bridge_identity(self.settings)
            self.settings = dict(settings or {})
            current = self._bridge_identity(self.settings)
            if current != previous:
                self._verified_bridge = None

    def bridge_verified(self) -> bool:
        with self._lock:
            try:
                current = self._bridge_identity(self.settings)
            except Exception:
                return False
            return self._verified_bridge == current

    def close(self) -> None:
        self.stop_event.set()
        try:
            self.jobs.put_nowait(None)
        except Exception:
            pass

    def _settings_snapshot(self) -> dict:
        with self._lock:
            return dict(self.settings)

    def _client(self) -> StreamerBotClient:
        settings = self._settings_snapshot()
        return StreamerBotClient(
            settings.get("moderation_streamerbot_ws", "ws://127.0.0.1:8080/"),
            settings.get("moderation_streamerbot_action", "Raphael TikFinity Chat Message"),
        )

    def probe(self) -> dict:
        result = self._client().probe()
        with self._lock:
            self._verified_bridge = self._bridge_identity(self.settings)
            self.last_error = ""
        return result

    def enqueue(self, message: str, *, context=None, callback=None) -> bool:
        settings = self._settings_snapshot()
        if not bool(settings.get("moderation_enabled", False)):
            if callable(callback):
                callback(False, "Live Guardian is disabled", context)
            return False
        cleaned = _clean_message(message)
        if not cleaned:
            if callable(callback):
                callback(False, "Empty Guardian chat message", context)
            return False
        try:
            self.jobs.put_nowait((cleaned, context, callback))
            return True
        except queue.Full:
            with self._lock:
                self.failed += 1
                self.last_error = "Guardian chat queue is full"
            if self.log:
                self.log.warning("Live Guardian chat message dropped | reason=queue_full", gui=False)
            if callable(callback):
                callback(False, "Guardian chat queue is full", context)
            return False

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "queue": self.jobs.qsize(),
                "sent": self.sent,
                "failed": self.failed,
                "last_error": self.last_error,
                "last_sent_at": self.last_sent_at,
                "thread_alive": self.thread.is_alive(),
                "verified": self.bridge_verified(),
            }

    def _worker(self) -> None:
        while not self.stop_event.is_set():
            try:
                item = self.jobs.get(timeout=0.5)
            except queue.Empty:
                continue
            if item is None:
                self.jobs.task_done()
                break
            message, context, callback = item
            success = False
            error = ""
            try:
                settings = self._settings_snapshot()
                try:
                    gap = max(15.0, min(60.0, float(settings.get("moderation_outbound_gap_seconds", 15.0))))
                except Exception:
                    gap = 15.0
                with self._lock:
                    last_sent_at = self.last_sent_at
                wait = gap - (time.monotonic() - last_sent_at)
                if wait > 0:
                    self.stop_event.wait(wait)
                if self.stop_event.is_set():
                    error = "Guardian chat bridge is stopping"
                    continue
                settings = self._settings_snapshot()
                if not bool(settings.get("moderation_enabled", False)):
                    error = "Live Guardian was disabled before delivery"
                    continue
                self._client().send_message(message)
                success = True
                with self._lock:
                    self.sent += 1
                    self.last_sent_at = time.monotonic()
                    self.last_error = ""
                if self.log:
                    self.log.info("Live Guardian chat message sent via Streamer.bot", gui=False)
            except Exception as exc:
                error = str(exc)[:220]
                with self._lock:
                    self.failed += 1
                    self.last_error = error
                if self.log:
                    self.log.warning(
                        f"Live Guardian chat send failed | error={str(exc)[:220]!r}",
                        gui=False,
                    )
            finally:
                if callable(callback):
                    try:
                        callback(success, error, context)
                    except Exception as exc:
                        if self.log:
                            self.log.warning(f"Live Guardian delivery callback failed | error={str(exc)[:180]!r}", gui=False)
                self.jobs.task_done()
