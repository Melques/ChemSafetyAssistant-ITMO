"""Exercise the actual API adapter through a local mock transport, without network/model claims."""

import json

try:
    import httpx2 as httpx
except ImportError:  # Older supported OpenAI SDK releases.
    import httpx
from openai import OpenAI

from chemsafety.config import LLMSettings
from chemsafety.llm import LLMClient
from chemsafety.schemas import Answer
from chemsafety.tracing import Tracer


def test_real_client_serialization_usage_and_trace(tmp_path):
    calls = []

    def handle(request):
        payload = json.loads(request.content)
        calls.append(payload)
        assert payload["response_format"]["json_schema"]["schema"]["$defs"]["Citation"]["properties"]["field"]
        assert payload["model"] == "transport-test"
        return httpx.Response(
            200,
            json={
                "id": "test",
                "object": "chat.completion",
                "created": 0,
                "model": "transport-test",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": '{"answerable":false,"verdict":"insufficient_data",'
                            '"answer":"Test response"}',
                        },
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        )

    settings = LLMSettings("https://example.invalid/v1", "test-key", "transport-test", 0, 100, True, 1, 2)
    tracer = Tracer(tmp_path / "llm.jsonl", "transport")
    client = LLMClient(settings, tracer)
    client._client.close()
    client._client = OpenAI(
        base_url=settings.base_url,
        api_key=settings.api_key,
        http_client=httpx.Client(transport=httpx.MockTransport(handle)),
    )
    result = client.chat([{"role": "user", "content": "fixture request"}], schema=Answer)
    client._client.close()
    assert len(calls) == 1 and result.prompt_tokens == 10 and result.completion_tokens == 5
    assert result.cost_usd == 20 / 1_000_000
    event = json.loads(tracer.path.read_text(encoding="utf-8"))
    assert event["kind"] == "llm" and event["output"] == result.text and event["latency_s"] >= 0
    assert "test-key" not in tracer.path.read_text(encoding="utf-8")
