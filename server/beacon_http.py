#!/usr/bin/env python3
"""hermes-beacon 状态服务。

- 插件 POST /event 上报状态
- 桌面宠物 GET /state 拉取
- 纯标准库，无第三方依赖

启动：python3 beacon_http.py   （systemd: hermes-beacon.service）
"""

from __future__ import annotations

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

LISTEN_HOST = os.environ.get("BEACON_HOST", "0.0.0.0")
LISTEN_PORT = int(os.environ.get("BEACON_PORT", "8099"))

# 允许的状态（六态：空闲 / 工作 / 等你 / 完成 / 出错 / 失联）
VALID_STATES = {
    "idle", "thinking", "working", "juggling", "error",
    "waiting", "done", "sleeping", "offline",
}
# 旧名兼容：外部脚本可能还在发 attention / notification，收进来转成 waiting，别让它们 400
ALIASES = {"attention": "waiting", "notification": "waiting"}

# 状态衰减（秒）
IDLE_AFTER = int(os.environ.get("BEACON_IDLE_AFTER", "60"))       # 干活态 60 秒无事件 -> idle
WAITING_AFTER = int(os.environ.get("BEACON_WAITING_AFTER", "600"))  # 「等你」10 分钟没回应 -> idle（不再呼吸）
DONE_AFTER = int(os.environ.get("BEACON_DONE_AFTER", "60"))       # 「完成」亮 60 秒 -> idle
EVENT_LOG = os.environ.get(
    "BEACON_EVENT_LOG",
    os.path.join(os.path.expanduser("~"), ".hermes", "logs", "beacon-events.log"),
)
SLEEP_AFTER = int(os.environ.get("BEACON_SLEEP_AFTER", "1800"))    # 30 分钟无事件 -> sleeping
FORGET_AFTER = int(os.environ.get("BEACON_FORGET_AFTER", "86400"))  # 24 小时清空

TOKEN_FILE = Path(os.environ.get("BEACON_TOKEN_FILE", "/root/.hermes/secrets/beacon_token"))
REQUIRE_TOKEN = os.environ.get("BEACON_REQUIRE_TOKEN", "0") == "1"   # 1=必须带密钥；0=谁都能读状态
STATE_DIR = Path(os.environ.get("HERMES_HOME", str(Path.home() / ".hermes"))) / "state"
SNAPSHOT = STATE_DIR / "beacon-last.json"


def _load_token() -> str:
    try:
        return TOKEN_FILE.read_text(encoding="utf-8").strip()
    except Exception:
        return ""


TOKEN = _load_token()

_lock = threading.Lock()
_persist_last = 0.0
_state: dict = {
    "state": "idle",
    "event": "Boot",
    "tool": "",
    "session_id": "",
    "platform": "",
    "ts": time.time(),
    "since": time.time(),
    "seq": 0,
}


def _persist() -> None:
    """偶尔落盘，服务重启后不丢当前状态。"""
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = SNAPSHOT.with_suffix(".tmp")
        tmp.write_text(json.dumps(_state, ensure_ascii=False), encoding="utf-8")
        tmp.replace(SNAPSHOT)
    except Exception:
        pass


def _bootstrap() -> None:
    try:
        if SNAPSHOT.exists():
            data = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data["state"] = ALIASES.get(str(data.get("state") or ""), data.get("state"))
            if isinstance(data, dict) and data.get("state") in VALID_STATES:
                _state.update({k: data.get(k, _state[k]) for k in _state})
    except Exception:
        pass


def _effective() -> dict:
    """按时间衰减出当前应该显示的对外状态。"""
    now = time.time()
    with _lock:
        snap = dict(_state)
    age = now - float(snap.get("ts") or 0)
    state = snap.get("state", "idle")

    if age > FORGET_AFTER:
        state, snap["tool"] = "offline", ""
    elif age > SLEEP_AFTER:
        state, snap["tool"] = "sleeping", ""
    elif age > WAITING_AFTER and state == "waiting":
        # 在等你回话，超过 10 分钟还没动静就退回普通空闲，不再呼吸
        state, snap["tool"] = "idle", ""
    elif age > DONE_AFTER and state == "done":
        # 「完成」只亮一小会儿，之后回到不闪的空闲
        state, snap["tool"] = "idle", ""
    elif age > IDLE_AFTER and state in {"working", "thinking", "juggling"}:
        state, snap["tool"] = "idle", ""

    out = {
        "state": state,
        "event": snap.get("event", ""),
        "tool": snap.get("tool", ""),
        "session_id": snap.get("session_id", ""),
        "platform": snap.get("platform", ""),
        "age": round(age, 1),
        "since": round(now - float(snap.get("since") or now), 1),
        "seq": snap.get("seq", 0),
        "server_time": int(now * 1000),
        "host": os.uname().nodename if hasattr(os, "uname") else "",
    }
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "hermes-beacon/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # 静音，避免刷爆 journal
        if os.environ.get("BEACON_VERBOSE"):
            super().log_message(fmt, *args)

    def _json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _token_ok(self) -> bool:
        """严格校验：只要给了 token 就必须对上，跟 REQUIRE_TOKEN 无关。
        用于写接口和 /raw —— 读可以放开，写和内部细节不能。"""
        if not TOKEN:
            return False
        qs = parse_qs(urlparse(self.path).query)
        if qs.get("k", [""])[0] == TOKEN:
            return True
        if self.headers.get("X-Beacon-Token", "") == TOKEN or self.headers.get("X-Pet-Token", "") == TOKEN:
            return True
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer ") and auth[7:].strip() == TOKEN:
            return True
        return False

    def _authorized(self) -> bool:
        if not REQUIRE_TOKEN:
            return True
        if not TOKEN:
            return True
        qs = parse_qs(urlparse(self.path).query)
        if qs.get("k", [""])[0] == TOKEN:
            return True
        if self.headers.get("X-Beacon-Token", "") == TOKEN or self.headers.get("X-Pet-Token", "") == TOKEN:
            return True
        # 带 Authorization: Bearer 也接受（Lucky basic auth 场景不走这条）
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer ") and auth[7:].strip() == TOKEN:
            return True
        return False

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in {"/ping", "/health"}:
            self._json(200, {"ok": True, "ts": int(time.time() * 1000)})
            return
        if not self._authorized():
            self._json(401, {"error": "unauthorized"})
            return
        if path in {"/state", "/", "/api/state"}:
            self._json(200, _effective())
            return
        if path == "/raw":
            if not self._token_ok():
                self._json(403, {"error": "raw requires token"})
                return
            with _lock:
                self._json(200, dict(_state))
            return
        self._json(404, {"error": "not found"})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path != "/event":
            self._json(404, {"error": "not found"})
            return
        # 本地插件来源不校验 token；外部来源（含经反代进来的）必须带 token。
        # 注意这跟 REQUIRE_TOKEN 无关：读可以公开，写不能随便让人改灯。
        remote = self.client_address[0] if self.client_address else ""
        is_local = remote in {"127.0.0.1", "::1"}
        if not is_local and not self._token_ok():
            self._json(403, {"error": "writing from remote requires token"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(min(length, 16384)) if length else b""
            data = json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            self._json(400, {"error": "bad json"})
            return
        if not isinstance(data, dict):
            self._json(400, {"error": "bad payload"})
            return

        state = str(data.get("state") or "").strip().lower()
        state = ALIASES.get(state, state)
        if state not in VALID_STATES:
            self._json(400, {"error": f"unknown state: {state}"})
            return

        now = time.time()
        global _persist_last
        with _lock:
            if state != _state.get("state") or data.get("event") != _state.get("event") \
                    or data.get("tool") != _state.get("tool"):
                _state["since"] = now
            _state.update({
                "state": state,
                "event": str(data.get("event") or "")[:48],
                "tool": str(data.get("tool") or "")[:64],
                "session_id": str(data.get("session_id") or "")[:64],
                "platform": str(data.get("platform") or "")[:32],
                "ts": now,
                "seq": int(_state.get("seq", 0)) + 1,
            })
            snap_for_log = dict(_state)
        if EVENT_LOG:
            try:
                with open(EVENT_LOG, "a", encoding="utf-8") as fh:
                    fh.write(
                        "%s #%d %-10s %-16s tool=%-14s sid=%s\n"
                        % (
                            time.strftime("%Y-%m-%d %H:%M:%S"),
                            snap_for_log.get("seq", 0),
                            snap_for_log.get("state", ""),
                            snap_for_log.get("event", ""),
                            snap_for_log.get("tool") or "-",
                            str(snap_for_log.get("session_id") or "")[:26],
                        )
                    )
            except Exception:
                pass
            snapshot = dict(_state)

        # 每秒最多落盘一次
        if now - _persist_last >= 1.0:
            _persist_last = now
            _persist()

        self._json(200, {"ok": True, "state": snapshot["state"], "seq": snapshot["seq"]})


def main() -> None:
    _bootstrap()
    # 预热一个空闲态，避免首次拉取 404
    server = ThreadingHTTPServer((LISTEN_HOST, LISTEN_PORT), Handler)
    server.daemon_threads = True
    print(f"hermes-beacon listening on {LISTEN_HOST}:{LISTEN_PORT} "
          f"(token={'set' if TOKEN else 'none'})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
