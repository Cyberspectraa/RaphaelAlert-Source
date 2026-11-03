"""Local StreamStage compatibility transport for Raphael.

Raphael keeps its existing TikFinity-facing UI and event engine. This adapter
only handles transport discovery and SSE framing for StreamStage's localhost
service. It never reads StreamStage settings, cookies, tokens, or private files.
"""
from __future__ import annotations

import http.client
import json
import threading
from urllib.parse import urlparse


DEFAULT_STREAMSTAGE_BASE = "http://127.0.0.1:7788"
SUPPORTED_EVENTS = {"follow", "gift", "member", "roomUser", "room_user"}


class StreamStageError(RuntimeError):
    pass


def validate_streamstage_base(value: str) -> str:
    raw = str(value or DEFAULT_STREAMSTAGE_BASE).strip()
    parsed = urlparse(raw)
    if parsed.scheme != "http":
        raise StreamStageError("StreamStage bridge must use local http://")
    host = (parsed.hostname or "").strip().lower()
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise StreamStageError("StreamStage bridge is restricted to this computer")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise StreamStageError("StreamStage bridge URL contains unsupported fields")
    try:
        port = parsed.port or 7788
    except ValueError:
        raise StreamStageError("Invalid StreamStage port") from None
    if not 1 <= port <= 65535:
        raise StreamStageError("Invalid StreamStage port")
    if parsed.path not in {"", "/"}:
        raise StreamStageError("StreamStage base URL must not include an API path")
    shown_host = f"[{host}]" if ":" in host else host
    return f"http://{shown_host}:{port}"


def decode_streamstage_event(event_name: str, payload) -> tuple[str, dict] | None:
    """Map one StreamStage SSE frame to Raphael's existing bridge contract."""
    name = str(event_name or "").strip()
    data = payload if isinstance(payload, dict) else {}

    if name in SUPPORTED_EVENTS:
        return name, dict(data)

    if name in {"live-event", "streamstage-live-event", "raphael-live-event"}:
        inner_name = str(data.get("event") or data.get("type") or "").strip()
        inner_data = data.get("data")
        if inner_data is None:
            inner_data = data.get("payload")
        if inner_name in SUPPORTED_EVENTS and isinstance(inner_data, dict):
            return inner_name, dict(inner_data)

    return None


class StreamStageBridge:
    """Small localhost HTTP/SSE client used by Raphael's TikFinity bridge."""

    def __init__(self, base_url: str = DEFAULT_STREAMSTAGE_BASE, timeout: float = 1.0):
        self.base_url = validate_streamstage_base(base_url)
        parsed = urlparse(self.base_url)
        self.host = parsed.hostname or "127.0.0.1"
        self.port = int(parsed.port or 7788)
        self.timeout = max(0.2, min(5.0, float(timeout)))
        self._lock = threading.Lock()
        self._connection: http.client.HTTPConnection | None = None
        self.version = ""

    def close(self) -> None:
        with self._lock:
            connection = self._connection
            self._connection = None
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass

    def probe(self) -> dict:
        connection = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
        try:
            connection.request("GET", "/api/health", headers={"Accept": "application/json"})
            response = connection.getresponse()
            raw = response.read(64 * 1024)
            if response.status != 200:
                raise StreamStageError(f"StreamStage health check returned HTTP {response.status}")
            try:
                value = json.loads(raw.decode("utf-8"))
            except Exception:
                raise StreamStageError("StreamStage health check returned invalid JSON") from None
            if not isinstance(value, dict) or value.get("ok") is not True or value.get("app") != "StreamStage":
                raise StreamStageError("Local service is not StreamStage")
            self.version = str(value.get("version") or "")[:40]
            return {"ok": True, "app": "StreamStage", "version": self.version}
        except StreamStageError:
            raise
        except Exception:
            raise StreamStageError("StreamStage is not available on localhost") from None
        finally:
            try:
                connection.close()
            except Exception:
                pass

    def events(self, stop_event: threading.Event):
        """Yield supported LIVE events from StreamStage's SSE endpoint."""
        connection = http.client.HTTPConnection(self.host, self.port, timeout=30.0)
        with self._lock:
            self._connection = connection
        try:
            connection.request(
                "GET",
                "/api/events",
                headers={
                    "Accept": "text/event-stream",
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                },
            )
            response = connection.getresponse()
            content_type = str(response.getheader("Content-Type") or "").lower()
            if response.status != 200:
                raise StreamStageError(f"StreamStage event stream returned HTTP {response.status}")
            if "text/event-stream" not in content_type:
                raise StreamStageError("StreamStage event endpoint is not an SSE stream")

            event_name = "message"
            data_lines: list[str] = []
            while not stop_event.is_set():
                raw = response.readline()
                if not raw:
                    raise StreamStageError("StreamStage event stream closed")
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                if not line:
                    if data_lines:
                        raw_data = "\n".join(data_lines)
                        try:
                            payload = json.loads(raw_data)
                        except Exception:
                            payload = None
                        mapped = decode_streamstage_event(event_name, payload)
                        if mapped is not None:
                            yield mapped
                    event_name = "message"
                    data_lines = []
                    continue
                if line.startswith(":"):
                    continue
                if line.startswith("event:"):
                    event_name = line[6:].strip() or "message"
                elif line.startswith("data:"):
                    data_lines.append(line[5:].lstrip())
        except StreamStageError:
            raise
        except Exception:
            if stop_event.is_set():
                return
            raise StreamStageError("StreamStage event stream disconnected") from None
        finally:
            self.close()
