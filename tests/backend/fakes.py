"""Offline stand-ins for the LLM and the external travel APIs."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any

from langchain_core.callbacks import (
    AsyncCallbackManagerForLLMRun,
    CallbackManagerForLLMRun,
)
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.output_parsers.openai_tools import PydanticToolsParser
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import BaseModel


class ScriptExhausted(AssertionError):
    """Raised when an agent calls the model more times than the test scripted."""


@dataclass
class ModelCall:
    """One recorded model invocation."""

    messages: list[BaseMessage]
    bound_tools: list[str] = field(default_factory=list)

    @property
    def system_text(self) -> str:
        for message in self.messages:
            if message.type == "system":
                return str(message.content)
        return ""

    @property
    def tool_results(self) -> list[BaseMessage]:
        return [message for message in self.messages if message.type == "tool"]


def tool_call(name: str, /, **args: Any) -> AIMessage:
    """Script the model to call a tool."""
    call_id = f"call_{name}_{id(args)}"
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
    )


def structured(model: BaseModel) -> AIMessage:
    """Script a ProviderStrategy final answer (JSON in the message content)."""
    return AIMessage(content=model.model_dump_json())


def route(**decision: Any) -> AIMessage:
    """Script a supervisor RouterDecision (function-calling structured output)."""
    return tool_call("RouterDecision", **decision)


def says(text: str) -> AIMessage:
    """Script a plain-text reply."""
    return AIMessage(content=text)


class ScriptedChatModel(BaseChatModel):
    """Chat model that returns a fixed sequence of scripted replies.

    The sequence is consumed in order. When it runs out, the model raises
    ScriptExhausted instead of looping, and a leftover reply is reported by
    the test fixture so a test cannot pass on an unused script.
    """

    responses: list[Any] = []
    calls: list[ModelCall] = []

    model_config = {"arbitrary_types_allowed": True}

    def model_post_init(self, __context: Any) -> None:
        # Give each instance its own lists; the class defaults are shared otherwise.
        self.responses = list(self.responses)
        self.calls = []

    @property
    def _llm_type(self) -> str:
        return "scripted-chat-model"

    def _next(self, messages: list[BaseMessage], bound_tools: list[str]) -> BaseMessage:
        self.calls.append(ModelCall(messages=list(messages), bound_tools=bound_tools))
        if not self.responses:
            raise ScriptExhausted(
                f"Model was called {len(self.calls)} time(s) but the script has no reply left"
            )
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, BaseMessage):
            return item.model_copy(deep=True)
        return AIMessage(content=str(item))

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        message = self._next(messages, _bound_tool_names(kwargs))
        return ChatResult(generations=[ChatGeneration(message=message)])

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        return self._generate(messages, stop=stop, **kwargs)

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        message = self._next(messages, _bound_tool_names(kwargs))
        yield from _chunks(message)

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        message = self._next(messages, _bound_tool_names(kwargs))
        for chunk in _chunks(message):
            yield chunk

    def bind_tools(
        self,
        tools: Sequence[Any],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable:
        return self.bind(tools=list(tools), tool_choice=tool_choice, **kwargs)

    def with_structured_output(
        self,
        schema: dict[str, Any] | type,
        *,
        include_raw: bool = False,
        **kwargs: Any,
    ) -> Runnable:
        """Mirror ChatOpenAI function calling: the reply is a tool call named after the schema."""
        if not isinstance(schema, type) or not issubclass(schema, BaseModel):
            raise TypeError("ScriptedChatModel only supports Pydantic schemas")
        tool_name = convert_to_openai_tool(schema)["function"]["name"]
        parser = PydanticToolsParser(tools=[schema], first_tool_only=True)
        bound = self.bind_tools([schema], tool_choice=tool_name)

        def _parse(message: BaseMessage) -> BaseModel:
            if include_raw:
                raise NotImplementedError("include_raw is not used by NexTrip")
            parsed = parser.invoke(message)
            if parsed is None:
                raise ValueError(f"Scripted reply did not call {tool_name}")
            return parsed

        return bound | RunnableLambda(_parse)


def _bound_tool_names(kwargs: dict[str, Any]) -> list[str]:
    names: list[str] = []
    for tool in kwargs.get("tools") or []:
        if isinstance(tool, dict):
            function = tool.get("function") or {}
            names.append(str(function.get("name") or tool.get("name") or ""))
        else:
            names.append(getattr(tool, "name", type(tool).__name__))
    return [name for name in names if name]


def _chunks(message: BaseMessage) -> Iterator[ChatGenerationChunk]:
    """Stream a reply the way a chat model does: text in pieces, tool calls intact."""
    if isinstance(message, AIMessage) and message.tool_calls:
        yield ChatGenerationChunk(
            message=AIMessageChunk(
                content=message.content,
                tool_calls=message.tool_calls,
            )
        )
        return
    text = str(message.content)
    if not text:
        yield ChatGenerationChunk(message=AIMessageChunk(content=""))
        return
    # Two pieces so the gateway sees more than one responder token.
    midpoint = max(1, len(text) // 2)
    for piece in (text[:midpoint], text[midpoint:]):
        if piece:
            yield ChatGenerationChunk(message=AIMessageChunk(content=piece))


# --- Canned external API data -------------------------------------------------

HOTELS = [
    {"place_id": 101, "title": "Memmo Alfama", "rating": 4.8, "reviews": 2100, "location": "Lisbon, Portugal", "place_type": "ACCOMMODATION"},
    {"place_id": 102, "title": "Hotel da Baixa", "rating": 4.6, "reviews": 1500, "location": "Lisbon, Portugal", "place_type": "ACCOMMODATION"},
    {"place_id": 103, "title": "Over Budget Palace", "rating": 4.9, "reviews": 800, "location": "Lisbon, Portugal", "place_type": "ACCOMMODATION"},
]

RESTAURANTS = [
    {"place_id": 201, "title": "Cervejaria Ramiro", "rating": 4.7, "reviews": 5000, "location": "Lisbon, Portugal", "place_type": "EATERY"},
    {"place_id": 202, "title": "O Velho Eurico", "rating": 4.5, "reviews": 1200, "location": "Lisbon, Portugal", "place_type": "EATERY"},
]

PLACE_PRICES = {
    101: 95.0,
    102: 88.0,
    103: 240.0,
    201: 30.0,
    202: 22.0,
}

TAVILY_RESULTS = {
    "query": "Lisbon",
    "answer": "Lisbon is best visited in spring and autumn.",
    "results": [
        {
            "title": "Lisbon travel guide",
            "url": "https://example.test/lisbon",
            "content": "Spring and autumn are the best times to visit Lisbon. A mid-range day costs about 90 EUR.",
            "score": 0.9,
        }
    ],
}


def flight_payload() -> dict[str, Any]:
    """SerpApi google_flights response with two options and a short price history."""
    return {
        "best_flights": [
            {
                "price": 45,
                "total_duration": 60,
                "type": "One way",
                "flights": [
                    {
                        "airline": "TAP Air Portugal",
                        "flight_number": "TP 123",
                        "duration": 60,
                        "departure_airport": {"id": "LIS", "name": "Lisbon", "time": "2026-05-01 08:00"},
                        "arrival_airport": {"id": "OPO", "name": "Porto", "time": "2026-05-01 09:00"},
                    }
                ],
            }
        ],
        "other_flights": [
            {
                "price": 72,
                "total_duration": 75,
                "type": "One way",
                "flights": [
                    {
                        "airline": "Ryanair",
                        "flight_number": "FR 456",
                        "duration": 75,
                        "departure_airport": {"id": "LIS", "name": "Lisbon", "time": "2026-05-01 18:00"},
                        "arrival_airport": {"id": "OPO", "name": "Porto", "time": "2026-05-01 19:15"},
                    }
                ],
            }
        ],
        "price_insights": {
            "lowest_price": 45,
            "price_level": "low",
            "typical_price_range": [40, 80],
            "price_history": [[1746057600, 60], [1746144000, 45]],
        },
    }


class ApiStub:
    """Records SerpApi and Tavily calls and returns canned payloads."""

    def __init__(self) -> None:
        self.serpapi_calls: list[dict[str, Any]] = []
        self.tavily_calls: list[dict[str, Any]] = []
        self.serpapi_error: Exception | None = None
        self.serpapi_handler: Callable[[dict[str, Any]], dict[str, Any]] | None = None

    def serpapi_get(self, params: dict[str, Any], timeout: float = 60.0) -> dict[str, Any]:
        self.serpapi_calls.append(dict(params))
        if self.serpapi_error is not None:
            raise self.serpapi_error
        if self.serpapi_handler is not None:
            return self.serpapi_handler(params)
        return default_serpapi(params)

    async def tavily_search(self, query: str, **kwargs: Any) -> dict[str, Any]:
        self.tavily_calls.append({"query": query, **kwargs})
        return {**TAVILY_RESULTS, "query": query}


def default_serpapi(params: dict[str, Any]) -> dict[str, Any]:
    engine = params.get("engine")
    if engine == "tripadvisor":
        places = HOTELS if params.get("ssrc") == "h" else RESTAURANTS
        return {"places": places}
    if engine == "tripadvisor_place":
        place_id = int(params["place_id"])
        price = PLACE_PRICES.get(place_id)
        return {
            "place_result": {
                "prices": {"offers": [{"extracted_price": price}]} if price is not None else {},
                "hotel_stars": 4,
            }
        }
    if engine == "google_flights":
        return flight_payload()
    if engine == "google_flights_deals":
        return {
            "deals": [
                {
                    "name": "Porto",
                    "country": "Portugal",
                    "price": 39,
                    "average_price": 90,
                    "discount_percentage": 57,
                    "outbound_date": "2026-06-04",
                    "return_date": "2026-06-11",
                    "departure_airport_code": "CDG",
                    "arrival_airport_code": "OPO",
                    "flight_duration": 130,
                    "stops": 0,
                    "airline": "TAP Air Portugal",
                }
            ]
        }
    raise AssertionError(f"Unexpected SerpApi engine: {engine!r}")
