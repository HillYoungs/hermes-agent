from collections import deque
from types import SimpleNamespace

from agent.turn_usage import _record_generation_sample
from agent.usage_pricing import CanonicalUsage
from tui_gateway.server import _generation_speed_payload


def _agent(provider="custom", model="ccd-deepseek-v4.1-flash", calls=1):
    return SimpleNamespace(
        provider=provider,
        model=model,
        session_api_calls=calls,
        _api_generation_history=deque(maxlen=10),
    )


def test_generation_sample_excludes_thinking_and_ttft():
    agent = _agent()
    start = 1000.0
    agent._last_api_first_chunk_at = start + 0.25
    agent._last_api_first_text_at = start + 3.25
    agent._last_api_last_chunk_at = start + 8.25
    agent._last_api_visible_chars = 220
    agent._last_api_reasoning_chars = 800
    _record_generation_sample(
        agent,
        CanonicalUsage(output_tokens=300, reasoning_tokens=240),
        api_start_time=start,
        api_duration=8.6,
    )
    row = agent._api_generation_history[0]
    # 60 visible tokens / 5.0 s answer decode time = 12 tok/s; the 3.25 s TTFT
    # and 3.0 s reasoning span are reported separately, never in the rate.
    assert row["output_tokens"] == 60
    assert row["duration_s"] == 5.0
    assert row["ttft_s"] == 3.25
    assert row["thinking_s"] == 3.0
    assert row["output_tokens"] / row["duration_s"] == 12.0


def test_generation_sample_splits_output_tokens_by_streamed_chars():
    agent = _agent()
    start = 2000.0
    agent._last_api_first_text_at = start + 1.0
    agent._last_api_last_chunk_at = start + 3.0
    agent._last_api_visible_chars = 220
    agent._last_api_reasoning_chars = 800
    _record_generation_sample(
        agent,
        CanonicalUsage(output_tokens=300, reasoning_tokens=0),
        api_start_time=start,
        api_duration=3.2,
    )
    row = agent._api_generation_history[0]
    assert row["output_tokens"] == 65  # 300 * 220 / 1020 rounded
    assert row["duration_s"] == 2.0
    assert row["ttft_s"] == 1.0


def test_generation_speed_payload_aggregates_and_keeps_latest():
    agent = _agent(calls=2)
    agent._api_generation_history.extend([
        {
            "provider": "custom", "model": "m1", "output_tokens": 60, "duration_s": 5.0,
            "calls": 1, "ttft_s": 3.25, "thinking_s": 3.0,
        },
        {
            "provider": "custom", "model": "m2", "output_tokens": 120, "duration_s": 3.0,
            "calls": 1, "ttft_s": 1.0,
        },
    ])
    payload = _generation_speed_payload(agent)
    assert payload["version"] == 1
    assert payload["measurement"] == "completed_api_response"
    assert payload["coverage"] == "measured_calls_only"
    assert payload["revision"] == 2
    assert payload["latest"]["model"] == "m2"
    assert payload["latest"]["ttft_s"] == 1.0
    assert [row["model"] for row in payload["models"]] == ["m1", "m2"]
    assert payload["models"][0]["ttft_s"] == 3.25
    assert payload["models"][0]["thinking_s"] == 3.0
