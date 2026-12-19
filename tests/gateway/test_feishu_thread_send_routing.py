"""Regression test: Feishu topic/thread-routed sends must not use
``receive_id_type="thread_id"``.

Symptom (pre-fix): any non-image attachment (``.md``/``.txt``/``.pdf``/audio/
video) sent while the inbound message was a *reply* or inside a *topic* never
arrived; the gateway logged

    [Feishu] Failed to send media (.md): [99992402] field validation failed

Root cause: ``_send_raw_message`` posted topic-routed messages with
``receive_id_type="thread_id"`` — but Feishu's message-create API only accepts
``open_id`` / ``union_id`` / ``user_id`` / ``email`` / ``chat_id``.  Text sends
dodged it because they always carry a reply anchor; file/audio/video sends do
not, so the payload was rejected and dropped silently.

Fix under test: anchor a ``reply_in_thread=True`` reply to the thread's last
message, then fall back to a plain ``chat_id`` send so the payload is never
lost.  See ``plugins/platforms/feishu/adapter.py::_send_raw_message``.

Run standalone (no pytest needed):
    venv/bin/python tests/gateway/test_feishu_thread_send_routing.py
"""
import asyncio
import os
import sys
from types import SimpleNamespace

try:  # pytest is optional — this file also runs standalone.
    import pytest  # noqa: F401
except ImportError:  # pragma: no cover
    pytest = None

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from gateway.config import PlatformConfig
from plugins.platforms.feishu.adapter import FeishuAdapter


class _Resp:
    def __init__(self, ok=True, code=0, msg="ok"):
        self._ok, self.code, self.msg = ok, code, msg

    def success(self):
        return self._ok


class _Rec:
    """Records requests; returns a fixed response."""

    def __init__(self, resp):
        self.calls, self.resp = [], resp

    def __call__(self, request):
        self.calls.append(request)
        return self.resp


def _mk_adapter(create_resp=None, reply_resp=None, anchor=None):
    adapter = FeishuAdapter(PlatformConfig())
    create = _Rec(create_resp or _Resp())
    reply = _Rec(reply_resp or _Resp())
    adapter._client = SimpleNamespace(
        im=SimpleNamespace(
            v1=SimpleNamespace(message=SimpleNamespace(create=create, reply=reply))
        )
    )

    async def _fake_run_blocking(func, *args):
        return func(*args)

    adapter._run_blocking = _fake_run_blocking

    async def _fake_fetch(thread_id):
        return anchor

    adapter._fetch_last_message_in_thread = _fake_fetch
    return adapter, create, reply


def _send(adapter, metadata):
    return asyncio.run(
        adapter._send_raw_message(
            chat_id="oc_chat1",
            msg_type="file",
            payload='{"file_key":"fk"}',
            reply_to=None,
            metadata=metadata,
        )
    )


def _create_routing(req):
    return {
        "receive_id_type": getattr(req, "receive_id_type", None),
        "receive_id": getattr(getattr(req, "request_body", None), "receive_id", None),
    }


def _reply_routing(req):
    return {
        "message_id": getattr(req, "message_id", None),
        "reply_in_thread": getattr(getattr(req, "request_body", None), "reply_in_thread", None),
    }


def test_no_thread_uses_chat_id():
    adapter, create, reply = _mk_adapter()
    _send(adapter, None)
    assert len(create.calls) == 1
    assert len(reply.calls) == 0
    assert _create_routing(create.calls[0])["receive_id_type"] == "chat_id"


def test_message_id_thread_anchors_a_reply():
    """``om_*`` thread ids ARE message ids — reply to them directly."""
    adapter, create, reply = _mk_adapter()
    _send(adapter, {"thread_id": "om_x100b65120e69ccacc296884ff64cdc2"})
    assert len(reply.calls) == 1
    assert len(create.calls) == 0
    routing = _reply_routing(reply.calls[0])
    assert routing["message_id"] == "om_x100b65120e69ccacc296884ff64cdc2"
    assert routing["reply_in_thread"] is True


def test_topic_id_resolves_anchor_then_replies():
    """``omt_*`` topic ids: resolve the last message in the topic first."""
    adapter, create, reply = _mk_adapter(anchor="om_anchor_msg")
    _send(adapter, {"thread_id": "omt_19fa330d5dce9c8e"})
    assert len(reply.calls) == 1
    routing = _reply_routing(reply.calls[0])
    assert routing["message_id"] == "om_anchor_msg"
    assert routing["reply_in_thread"] is True


def test_missing_anchor_falls_back_to_chat_send():
    adapter, create, reply = _mk_adapter(anchor=None)
    _send(adapter, {"thread_id": "omt_19fa330d5dce9c8e"})
    assert len(reply.calls) == 0
    assert len(create.calls) == 1
    assert _create_routing(create.calls[0])["receive_id_type"] == "chat_id"


def test_reply_failure_falls_back_to_chat_send():
    """The old 99992402 must never drop the payload again."""
    adapter, create, reply = _mk_adapter(
        reply_resp=_Resp(ok=False, code=99992402, msg="field validation failed")
    )
    _send(adapter, {"thread_id": "om_x100b65120e69ccacc296884ff64cdc2"})
    assert len(reply.calls) == 1
    assert len(create.calls) == 1
    assert _create_routing(create.calls[0])["receive_id_type"] == "chat_id"


def test_source_has_no_thread_id_receive_id_type():
    """Guard against reintroducing the invalid receive_id_type."""
    src_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "plugins", "platforms", "feishu", "adapter.py",
    )
    with open(src_path, encoding="utf-8") as fh:
        src = fh.read()
    assert '_build_create_message_request("thread_id"' not in src


if __name__ == "__main__":
    _tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = []
    for fn in _tests:
        try:
            fn()
            print(f"  [PASS] {fn.__name__}")
        except AssertionError as exc:
            failed.append(fn.__name__)
            print(f"  [FAIL] {fn.__name__}: {exc}")
    print(f"\n{len(_tests) - len(failed)} passed, {len(failed)} failed")
    sys.exit(1 if failed else 0)
