"""OpenAI-compatible gateway around the agent graph."""

from __future__ import annotations

import json

AUTH = {"Authorization": "Bearer test-backend-key"}


async def test_health_is_public(client):
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


async def test_gateway_rejects_missing_and_wrong_keys(client):
    missing = await client.get("/v1/models")
    wrong = await client.get("/v1/models", headers={"Authorization": "Bearer nope"})
    assert missing.status_code == 401
    assert wrong.status_code == 401


async def test_models_lists_nextrip(client):
    response = await client.get("/v1/models", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["data"][0]["id"] == "nextrip"


async def test_chat_completion_returns_the_responder_reply(client, models):
    from fakes import route, says

    models["supervisor"].responses = [
        route(next_agent="finish", reasoning="Greet the traveler"),
    ]
    models["responder"].responses = [says("Welcome to NexTrip.")]

    response = await client.post(
        "/v1/chat/completions",
        headers={**AUTH, "x-chat-id": "chat-1"},
        json={"model": "nextrip", "messages": [{"role": "user", "content": "Hello"}]},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["choices"][0]["message"]["content"] == "Welcome to NexTrip."
    assert body["choices"][0]["finish_reason"] == "stop"


async def test_streaming_emits_progress_then_only_responder_text(client, models):
    from fakes import route, says

    models["supervisor"].responses = [
        route(next_agent="finish", reasoning="Greet the traveler"),
    ]
    models["responder"].responses = [says("Welcome to NexTrip.")]

    async with client.stream(
        "POST",
        "/v1/chat/completions",
        headers={**AUTH, "x-chat-id": "chat-stream"},
        json={
            "model": "nextrip",
            "stream": True,
            "messages": [{"role": "user", "content": "Hello"}],
        },
    ) as response:
        assert response.status_code == 200
        raw = "".join([chunk async for chunk in response.aiter_text()])

    assert "data: [DONE]" in raw
    payloads = []
    for line in raw.splitlines():
        if not line.startswith("data: ") or line == "data: [DONE]":
            continue
        payloads.append(json.loads(line[6:]))

    text = "".join(
        choice["delta"].get("content") or ""
        for payload in payloads
        for choice in payload["choices"]
    )
    assert "<think>" in text
    assert "Understanding your request" in text
    assert "Writing your reply" in text
    assert "</think>" in text
    after_think = text.split("</think>", 1)[1]
    assert "Welcome to NexTrip." in after_think
    assert "Greet the traveler" not in after_think
    assert payloads[-1]["choices"][0]["finish_reason"] == "stop"
