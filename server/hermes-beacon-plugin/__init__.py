"""hermes-beacon —— 把 Hermes 的工作状态推给本地状态服务。

设计要点：hook 回调必须极快返回，绝不能拖慢 Hermes 的回合，
所以这里只往内存队列里塞一条消息，由后台线程异步 POST 给
http://127.0.0.1:8099/event。服务没起、超时、报错一律静默忽略。
"""

from __future__ import annotations

import json
import os
import queue
import re
import threading
import time
from typing import Any, Dict, Optional
from urllib import request
from urllib.error import URLError

PET_ENDPOINT = os.environ.get("HERMES_BEACON_ENDPOINT", "http://127.0.0.1:8099/event")
PET_TIMEOUT = float(os.environ.get("HERMES_BEACON_TIMEOUT", "1.2"))
DEBUG = os.environ.get("HERMES_BEACON_DEBUG", "").strip().lower() in {"1", "true", "yes"}

# 事件 -> (状态, 事件名)
# 六态：idle 空闲 / working 工作 / waiting 等你 / done 完成 / error 出错 / offline 失联
HOOKS: Dict[str, tuple] = {
    "on_session_start": ("idle", "SessionStart"),
    "pre_llm_call": ("working", "UserPromptSubmit"),
    # post_llm_call 在一轮里会触发多次（每次工具调用后都会再问模型一次），
    # 它只表示「模型这步想完了」，保持工作态。
    "post_llm_call": ("working", "LlmDone"),
    "pre_tool_call": ("working", "PreToolUse"),
    "post_tool_call": ("working", "PostToolUse"),
    # 中断（/stop、/new 打断）不是「等你回话」，别闪
    "agent_loop_stopped": ("idle", "Interrupted"),
    # 「等你」优先靠真实事件：真的向用户要输入才算，不靠读回复文本猜
    "on_human_input_request": ("waiting", "AskUser"),
    "on_human_input_resolved": ("working", "UserReplied"),
    # 回合结束：这一轮正常做完 -> done（亮 60 秒）；在问用户 -> waiting；啥也没问 -> idle
    "on_session_end": ("done", "TurnEnd"),
    "on_session_finalize": ("idle", "SessionEnd"),
    "on_session_reset": ("idle", "SessionStart"),
}

# 这些工具代表"并行/派生任务"
JUGGLING_TOOLS = {"delegate_task", "spawn_agent", "parallel"}

_queue: "queue.Queue[Optional[dict]]" = queue.Queue(maxsize=500)
_worker_started = False
_worker_lock = threading.Lock()

# 回合收尾后，后台的技能/记忆复盘（bg-review）会用同一个 session_id 继续调工具，
# pre_tool_call / post_tool_call 照常触发 —— 那些事件不能把灯重新点成「工作中」。
# 记下已收尾的会话；直到下一次 pre_llm_call（用户新发一轮）才恢复上报。
_closed_sessions: set = set()
_closed_lock = threading.Lock()

# 最近一轮的回复文本（按 session_id），用来判断这轮是不是在问用户。
# post_llm_call 先于 on_session_end 触发（同一 turn_finalizer 内先后执行），
# 所以 on_session_end 时能拿到本轮最终回复。
_last_reply: Dict[str, tuple] = {}
_reply_lock = threading.Lock()

# 编号选项：行首 "1." "2、" "3)" 之类
_OPTION_RE = re.compile(r"^\s*[1-9]\s*[.、)）]\s", re.M)
# 光有编号列表不算「在问用户」——那多半只是展示清单（用户 2026-12-15 明确否掉这种误判）。
# 还得有明确在请他拍板的措辞，才认作交球。
_ASK_CUE_RE = re.compile(
    r"(回\s*[1-9]|回个|回复|选哪|选\s*[1-9]|你选|你挑|你定|你要哪|要不要|说一声|告诉我|拍板|等你)"
)

# 引用/代码/链接里的问号不算提问：助手常会把规则原文（如「末尾带 ？ 才算」）
# 或网址（?vm_i）原样贴出来，2026-12-15 因此误判过两次，灯无故绿闪 10 分钟。
_FENCE_RE = re.compile(r"```.*?```", re.S)
_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
_QUOTED_RE = re.compile(r"「[^」]*」|『[^』]*』|“[^”]*”|‘[^’]*’|\"[^\"\n]*\"")
_URL_RE = re.compile(r"https?://\S+")
_QUESTION_RE = re.compile(r"？|\?(?![A-Za-z0-9_])")


def _sanitize_reply(text: str) -> str:
    """去掉代码块、行内代码、引号引用和网址，只留助手真正自己说的话。"""
    out = _FENCE_RE.sub(" ", text)
    out = _INLINE_CODE_RE.sub(" ", out)
    out = _QUOTED_RE.sub(" ", out)
    out = _URL_RE.sub(" ", out)
    return out


def _asks_user(text: str) -> bool:
    """这一轮回复是不是在等用户拍板：末尾有问号，或者给了编号选项且明确请他选。"""
    if not text:
        return False
    tail = _sanitize_reply(text)[-800:]
    if _QUESTION_RE.search(tail):
        return True
    return len(_OPTION_RE.findall(tail)) >= 2 and bool(_ASK_CUE_RE.search(tail))


def _debug(msg: str) -> None:
    if not DEBUG:
        return
    try:
        with open(os.path.join(os.environ.get("HERMES_HOME", os.path.expanduser("~/.hermes")),
                               "logs", "hermes-beacon.log"), "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except Exception:
        pass


def _sender_loop() -> None:
    while True:
        try:
            payload = _queue.get()
            if payload is None:
                return
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = request.Request(
                PET_ENDPOINT,
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                request.urlopen(req, timeout=PET_TIMEOUT).read()
            except (URLError, OSError, ValueError) as exc:
                _debug(f"post failed: {exc}")
            except Exception as exc:  # 永不抛出到 Hermes
                _debug(f"post error: {exc}")
        except Exception as exc:
            _debug(f"sender loop error: {exc}")


def _ensure_worker() -> None:
    global _worker_started
    if _worker_started:
        return
    with _worker_lock:
        if _worker_started:
            return
        t = threading.Thread(target=_sender_loop, name="hermes-beacon-sender", daemon=True)
        t.start()
        _worker_started = True


def _session_id(kwargs: Dict[str, Any]) -> str:
    for key in ("session_id", "task_id", "conversation_id"):
        value = kwargs.get(key)
        if isinstance(value, str) and value:
            return value
    return "default"


def _platform(kwargs: Dict[str, Any]) -> str:
    for key in ("platform", "channel", "surface"):
        value = kwargs.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def _result_has_error(result: Any) -> bool:
    if not isinstance(result, dict):
        return False
    if result.get("error") or result.get("is_error") is True:
        return True
    if str(result.get("status", "")).lower() in {"error", "failed", "failure"}:
        return True
    return False


def _emit(state: str, event: str, kwargs: Dict[str, Any], **extra: Any) -> None:
    _ensure_worker()
    payload = {
        "state": state,
        "event": event,
        "ts": time.time(),
        "session_id": _session_id(kwargs),
        "platform": _platform(kwargs),
    }
    payload.update({k: v for k, v in extra.items() if v not in (None, "", {})})
    try:
        _queue.put_nowait(payload)
    except queue.Full:
        # 队列满说明服务端跟不上，丢掉这条即可，绝不阻塞 Hermes
        _debug("queue full, drop event")


def _make_callback(hook_name: str):
    state, event = HOOKS[hook_name]

    def callback(**kwargs: Any) -> None:
        try:
            extra: Dict[str, Any] = {}
            tool_name = kwargs.get("tool_name") or kwargs.get("name") or ""
            if isinstance(tool_name, str) and tool_name:
                extra["tool"] = tool_name[:64]

            sid = _session_id(kwargs)

            # 新一轮开始：这个会话重新算「进行中」
            if hook_name == "pre_llm_call":
                with _closed_lock:
                    _closed_sessions.discard(sid)

            # 收尾之后的后台复盘（同 session_id 的 skill_manage 等工具事件）一律不上报
            if hook_name in ("pre_tool_call", "post_tool_call", "post_llm_call"):
                with _closed_lock:
                    if sid in _closed_sessions:
                        _debug(f"skip bg event {hook_name} sid={sid} tool={tool_name}")
                        return

            # 回合收尾本身要发（done/等待/空闲），发完把该会话标成已收尾
            if hook_name in ("on_session_end", "on_session_finalize", "on_session_reset"):
                with _closed_lock:
                    _closed_sessions.add(sid)

            # 先记下本轮最终回复，on_session_end 时用来判断要不要交球
            if hook_name == "post_llm_call":
                resp = kwargs.get("assistant_response")
                if isinstance(resp, str) and resp.strip():
                    with _reply_lock:
                        _last_reply[sid] = (resp[-4000:], time.time())
                _emit("working", "LlmDone", kwargs)
                return

            # 回合收尾：中断 -> 空闲；这一轮在问用户 -> 等你；正常做完 -> 完成
            if hook_name == "on_session_end":
                with _reply_lock:
                    item = _last_reply.pop(sid, None)
                text = item[0] if item else ""
                if kwargs.get("interrupted"):
                    _emit("idle", "Interrupted", kwargs)
                elif _asks_user(text):
                    # 兜底：hook 没报「要用户输入」，但回复确实在请他拍板
                    _emit("waiting", "AskUser", kwargs)
                else:
                    _emit("done", "TurnEnd", kwargs)
                return

            if hook_name == "pre_tool_call":
                if tool_name in JUGGLING_TOOLS:
                    _emit("juggling", "SubagentStart", kwargs, **extra)
                    return
                if tool_name in {"clarify", "question"}:
                    _emit("waiting", "AskUser", kwargs, **extra)
                    return
            if hook_name == "post_tool_call" and _result_has_error(kwargs.get("result")):
                _emit("error", "PostToolUseFailure", kwargs, **extra)
                return

            _emit(state, event, kwargs, **extra)
        except Exception as exc:  # hook 永不抛异常
            _debug(f"callback error {hook_name}: {exc}")

    callback.__name__ = f"hermes_beacon_{hook_name}"
    return callback


def register(ctx) -> None:
    _ensure_worker()
    registered = []
    for hook_name in HOOKS:
        try:
            ctx.register_hook(hook_name, _make_callback(hook_name))
            registered.append(hook_name)
        except (ValueError, KeyError) as exc:
            # 旧版 Hermes 没有「要用户输入」这类 hook，注册不上就跳过，别让整个插件加载失败
            _debug(f"skip hook {hook_name}: {exc}")
    _debug(f"registered hooks: {registered}")
