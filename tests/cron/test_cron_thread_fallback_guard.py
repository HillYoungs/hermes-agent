"""Regression: the cron live lane must not probe an adapter-defined
``raw_response`` with ``.get()``.

Symptom (pre-fix): ``cron/scheduler_delivery.py::_live_send_text`` inspected
``send_raw_response.get("thread_fallback")`` unguarded.  Telegram returns a dict
there, but other adapters hand back a platform SDK object (Feishu returns lark's
``ReplyMessageResponse``), so any thread-targeted cron delivery on such a
platform raised

    AttributeError: 'ReplyMessageResponse' object has no attribute 'get'

*after* the send had already been confirmed.  The exception escaped the live
lane, so the whole delivery fell through to the standalone path — a duplicate
message plus a warning on every run.

Fix under test: only the dict shape can carry the flag; a non-dict is skipped,
and the dict contract (thread_fallback notice) still fires.

Run standalone (no pytest needed):
    venv/bin/python tests/cron/test_cron_thread_fallback_guard.py
"""
import asyncio
import os
import sys
from concurrent.futures import Future
from unittest.mock import MagicMock, patch

try:  # pytest is optional — this file also runs standalone.
    import pytest  # noqa: F401
except ImportError:  # pragma: no cover
    pytest = None

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from cron.scheduler_delivery import _TargetDelivery, _live_send_text
from gateway.config import Platform
from gateway.platforms.base import SendResult


class _OpaqueResponse:
    """Stands in for a platform SDK response (no dict interface at all)."""

    def __init__(self, **fields):
        self.__dict__.update(fields)


def _target() -> _TargetDelivery:
    return _TargetDelivery(
        job={"id": "feishu-thread-job"},
        platform=Platform.FEISHU,
        platform_name="feishu",
        chat_id="oc_chat",
        # A thread_id makes the post-send thread-fallback inspection run.
        thread_id="omt_topic",
        transport=None,
        pconfig=MagicMock(),
        runtime_adapter=MagicMock(),
        target_adapters={},
        config=MagicMock(),
        loop=MagicMock(),
        notify_delivery=False,
        origin={},
        origin_target=True,
        origin_user_id=None,
        is_dm_target=False,
        mirror_text="",
        mirror_this_target=False,
        in_channel_surface=False,
        inchannel_continuable=False,
        opened_thread_id=None,
    )


def _run(raw_response):
    """Drive the live text lane with a confirmed send and ``raw_response``."""
    send_result = SendResult(success=True, message_id="om_sent_1", raw_response=raw_response)
    future: Future = Future()
    future.set_result(send_result)

    def fake_schedule(coro, _loop):
        close = getattr(coro, "close", None)
        if close:
            close()
        return future

    target_errors: list = []
    delivery_errors: list = []
    unverified: list = []
    with patch("gateway.delivery.DeliveryRouter"), \
         patch("agent.async_utils.safe_schedule_threadsafe", side_effect=fake_schedule):
        result = _live_send_text(
            _target(), "Hello world", None, {},
            target_errors=target_errors, delivery_errors=delivery_errors,
            unverified_targets=unverified,
        )
    return result, target_errors, delivery_errors


def test_sdk_object_raw_response_keeps_live_delivery():
    """A non-dict raw_response must not abort the confirmed live send."""
    result, target_errors, delivery_errors = _run(_OpaqueResponse(code=0, msg="ok"))

    assert result == (True, False, "om_sent_1"), f"live delivery should succeed, got: {result!r}"
    assert target_errors == []
    # The live adapter already confirmed delivery — the standalone resend is
    # what pre-fix code did (duplicate message + warning every run).
    assert delivery_errors == []


def test_dict_thread_fallback_still_reported():
    """The dict contract is preserved: thread_fallback is still surfaced."""
    result, _target_errors, delivery_errors = _run(
        {"success": True, "thread_fallback": True, "requested_thread_id": "omt_missing"}
    )

    assert result[0] is True
    assert len(delivery_errors) == 1, delivery_errors
    assert "omt_missing" in delivery_errors[0]
    assert "was not found" in delivery_errors[0]


def test_unguarded_get_is_the_bug_class():
    """Documents the pre-fix failure: a non-dict has no ``.get``."""
    response = _OpaqueResponse(code=0, msg="ok")
    try:
        response.get("thread_fallback")
    except AttributeError:
        return
    raise AssertionError("a platform SDK response must not expose .get()")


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
