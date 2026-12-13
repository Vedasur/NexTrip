"""Pydantic schemas for OpenAI-compatible and flight APIs."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str | list[Any] | None = None
    name: str | None = None


class ChatCompletionRequest(BaseModel):
    model: str = "nextrip"
    messages: list[ChatMessage]
    stream: bool = False
    temperature: float | None = None
    max_tokens: int | None = None
    chat_id: str | None = None


class ChatCompletionChoice(BaseModel):
    index: int = 0
    message: ChatMessage
    finish_reason: str = "stop"


class ChatCompletionResponse(BaseModel):
    id: str
    object: str = "chat.completion"
    created: int
    model: str
    choices: list[ChatCompletionChoice]


class ModelCard(BaseModel):
    id: str
    object: str = "model"
    owned_by: str = "nextrip"


class ModelList(BaseModel):
    object: str = "list"
    data: list[ModelCard]


class TrackedFlightOut(BaseModel):
    id: int
    thread_id: str | None
    origin: str
    destination: str
    depart_date: date
    return_date: date | None
    trip_type: str
    seat: str
    adults: int
    children: int
    max_stops: int | None
    currency: str
    is_active: bool
    last_scouted_at: datetime | None

    model_config = {"from_attributes": True}


class FlightSnapshotOut(BaseModel):
    id: int
    tracked_flight_id: int
    captured_on: date
    airline: str
    price: float
    duration_minutes: int | None
    stops: int | None
    departure_time: str
    arrival_time: str | None
    is_best: bool

    model_config = {"from_attributes": True}


class HealthOut(BaseModel):
    status: str = "ok"
    app: str = Field(default="NexTrip")
