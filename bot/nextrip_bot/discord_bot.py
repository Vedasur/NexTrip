"""Discord adapter: mentions and DMs → POST /v1/chat/completions (SSE)."""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator
from typing import Literal

import discord
import httpx
from loguru import logger

from nextrip_bot.config import BotSettings, get_settings

_DISCORD_CHUNK_LIMIT = 1900
_STATUS_MAX_LINES = 8
_CURSOR = "▌"
_APOLOGY = "Sorry, something went wrong while planning your trip."
_INTERRUPT_NOTE = "\n\n_(Reply interrupted — try again.)_"

StreamEventKind = Literal["progress", "token"]
StreamEvent = tuple[StreamEventKind, str]


def _chunk_reply(text: str, limit: int = _DISCORD_CHUNK_LIMIT) -> list[str]:
    """Split a reply into Discord-safe chunks on paragraph, then line, boundaries."""
    cleaned = (text or "").strip()
    if not cleaned:
        return ["I couldn't produce a response."]
    if len(cleaned) <= limit:
        return [cleaned]

    chunks: list[str] = []
    remaining = cleaned
    while remaining:
        if len(remaining) <= limit:
            chunks.append(remaining)
            break
        window = remaining[:limit]
        split_at = window.rfind("\n\n")
        if split_at < limit // 3:
            split_at = window.rfind("\n")
        if split_at < limit // 3:
            split_at = window.rfind(" ")
        if split_at < limit // 3:
            split_at = limit
        part = remaining[:split_at].rstrip()
        if not part:
            part = remaining[:limit]
            split_at = limit
        chunks.append(part)
        remaining = remaining[split_at:].lstrip()
    return chunks


def _split_at_limit(text: str, limit: int = _DISCORD_CHUNK_LIMIT) -> tuple[str, str]:
    """Split overflowing text into a finalized chunk and the remainder."""
    if len(text) <= limit:
        return text, ""
    window = text[:limit]
    split_at = window.rfind("\n\n")
    if split_at < limit // 3:
        split_at = window.rfind("\n")
    if split_at < limit // 3:
        split_at = window.rfind(" ")
    if split_at < limit // 3:
        split_at = limit
    head = text[:split_at].rstrip()
    if not head:
        head = text[:limit]
        split_at = limit
    return head, text[split_at:].lstrip()


def _thread_name(prompt: str) -> str:
    first_line = prompt.strip().splitlines()[0] if prompt.strip() else "NexTrip"
    name = first_line[:90].strip() or "NexTrip"
    return name


def _strip_bot_mention(content: str, bot_id: int) -> str:
    return re.sub(rf"<@!?{bot_id}>", "", content).strip()


def _normalize_progress_line(content: str) -> str | None:
    """Turn a think-block progress chunk into a clean status line."""
    line = content.strip()
    if not line:
        return None
    if line.startswith("- "):
        line = line[2:].strip()
    return line or None


class GatewayClient:
    """Thin HTTP client for the OpenAI-compatible /v1 gateway."""

    def __init__(self, settings: BotSettings) -> None:
        self._settings = settings
        self._client = httpx.AsyncClient(
            base_url=settings.gateway_base_url.rstrip("/"),
            timeout=httpx.Timeout(settings.discord_request_timeout, connect=10.0),
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    def _auth_headers(self, *, chat_id: str, user_id: str) -> dict[str, str]:
        api_key = self._settings.backend_api_key.get_secret_value()
        return {
            "Authorization": f"Bearer {api_key}",
            "x-chat-id": chat_id,
            "x-user-id": user_id,
            "x-source": "discord",
        }

    async def chat(
        self,
        *,
        text: str,
        chat_id: str,
        user_id: str,
    ) -> str:
        response = await self._client.post(
            "/v1/chat/completions",
            headers=self._auth_headers(chat_id=chat_id, user_id=user_id),
            json={
                "model": "nextrip",
                "stream": False,
                "messages": [{"role": "user", "content": text}],
            },
        )
        response.raise_for_status()
        payload = response.json()
        choices = payload.get("choices") or []
        if not choices:
            return "I couldn't produce a response."
        message = choices[0].get("message") or {}
        content = message.get("content")
        if isinstance(content, str) and content.strip():
            return content
        return "I couldn't produce a response."

    async def chat_stream(
        self,
        *,
        text: str,
        chat_id: str,
        user_id: str,
    ) -> AsyncIterator[StreamEvent]:
        """Yield (`progress`|`token`, text) from gateway SSE."""
        in_think = False
        async with self._client.stream(
            "POST",
            "/v1/chat/completions",
            headers=self._auth_headers(chat_id=chat_id, user_id=user_id),
            json={
                "model": "nextrip",
                "stream": True,
                "messages": [{"role": "user", "content": text}],
            },
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line:
                    continue
                if not line.startswith("data: "):
                    continue
                payload = line[6:].strip()
                if payload == "[DONE]":
                    break
                try:
                    data = json.loads(payload)
                except json.JSONDecodeError:
                    logger.warning("Skipping malformed SSE payload")
                    continue
                choices = data.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                content = delta.get("content")
                if not isinstance(content, str) or not content:
                    continue

                stripped = content.strip()
                if stripped == "<think>":
                    in_think = True
                    continue
                if "</think>" in content:
                    in_think = False
                    continue

                if in_think:
                    progress = _normalize_progress_line(content)
                    if progress:
                        yield ("progress", progress)
                    continue

                yield ("token", content)


class _DiscordReplyStreamer:
    """Live status message + throttled answer edits while the gateway streams."""

    def __init__(
        self,
        *,
        target: discord.abc.Messageable,
        edit_interval: float,
    ) -> None:
        self._target = target
        self._edit_interval = edit_interval
        self._started = time.monotonic()
        self._progress_lines: list[str] = []
        self._status_msg: discord.Message | None = None
        self._answer_msg: discord.Message | None = None
        self._answer_buf = ""
        self._saw_answer = False
        self._last_status_edit = 0.0
        self._last_answer_edit = 0.0
        self._status_dirty = False
        self._answer_dirty = False

    async def start(self) -> None:
        self._status_msg = await self._target.send(
            self._status_content(header="Working on it…"),
            allowed_mentions=discord.AllowedMentions.none(),
        )
        self._last_status_edit = time.monotonic()

    async def on_progress(self, line: str) -> None:
        self._progress_lines.append(line)
        self._status_dirty = True
        await self._flush_status(force=False)

    async def on_token(self, token: str) -> None:
        if not self._saw_answer:
            self._saw_answer = True
            # Finalize status once answer starts so the typing indicator can stop.
            await self._flush_status(force=True)

        self._answer_buf += token
        while len(self._answer_buf) > _DISCORD_CHUNK_LIMIT:
            head, rest = _split_at_limit(self._answer_buf)
            await self._finalize_answer_message(head)
            self._answer_buf = rest

        self._answer_dirty = True
        await self._flush_answer(force=False)

    async def finish(self) -> None:
        if not self._saw_answer and not self._answer_buf:
            self._answer_buf = "I couldn't produce a response."
            self._answer_dirty = True
            self._saw_answer = True
        await self._flush_answer(force=True, with_cursor=False)
        elapsed = max(0, int(round(time.monotonic() - self._started)))
        await self._edit_status(
            self._status_content(header=f"Done in {elapsed}s"),
            force=True,
        )

    async def fail(self) -> None:
        if self._saw_answer:
            note = _INTERRUPT_NOTE
            if self._answer_buf.endswith(note):
                body = self._answer_buf
            else:
                body = (self._answer_buf + note).strip() or _APOLOGY
            self._answer_buf = body
            self._answer_dirty = True
            await self._flush_answer(force=True, with_cursor=False)
            elapsed = max(0, int(round(time.monotonic() - self._started)))
            await self._edit_status(
                self._status_content(header=f"Interrupted after {elapsed}s"),
                force=True,
            )
            return

        if self._status_msg is not None:
            try:
                await self._status_msg.edit(
                    content=_APOLOGY,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                return
            except Exception:
                logger.exception("Failed to edit Discord status with apology")
        await self._target.send(
            _APOLOGY,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    def _status_content(self, *, header: str) -> str:
        lines = self._progress_lines[-_STATUS_MAX_LINES:]
        if not lines:
            return header
        body = "\n".join(f"• {line}" for line in lines)
        return f"{header}\n{body}"

    async def _flush_status(self, *, force: bool) -> None:
        if not self._status_dirty and not force:
            return
        now = time.monotonic()
        if not force and (now - self._last_status_edit) < self._edit_interval:
            return
        await self._edit_status(
            self._status_content(header="Working on it…"),
            force=force,
        )

    async def _edit_status(self, content: str, *, force: bool) -> None:
        if self._status_msg is None:
            return
        now = time.monotonic()
        if not force and (now - self._last_status_edit) < self._edit_interval:
            self._status_dirty = True
            return
        try:
            await self._status_msg.edit(
                content=content[:_DISCORD_CHUNK_LIMIT],
                allowed_mentions=discord.AllowedMentions.none(),
            )
            self._last_status_edit = time.monotonic()
            self._status_dirty = False
        except Exception:
            logger.exception("Failed to edit Discord status message")

    async def _flush_answer(self, *, force: bool, with_cursor: bool = True) -> None:
        if not self._answer_buf and self._answer_msg is None:
            return
        if not self._answer_dirty and not force:
            return
        now = time.monotonic()
        if not force and (now - self._last_answer_edit) < self._edit_interval:
            return

        if force:
            display = self._answer_buf or "I couldn't produce a response."
        elif with_cursor:
            display = f"{self._answer_buf}{_CURSOR}"
        else:
            display = self._answer_buf or _CURSOR

        if self._answer_msg is None:
            self._answer_msg = await self._target.send(
                display[:_DISCORD_CHUNK_LIMIT] or _CURSOR,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            self._last_answer_edit = time.monotonic()
            self._answer_dirty = False
            return

        try:
            await self._answer_msg.edit(
                content=display[:_DISCORD_CHUNK_LIMIT],
                allowed_mentions=discord.AllowedMentions.none(),
            )
            self._last_answer_edit = time.monotonic()
            self._answer_dirty = False
        except Exception:
            logger.exception("Failed to edit Discord answer message")

    async def _finalize_answer_message(self, text: str) -> None:
        """Commit a full chunk without cursor and start a fresh message."""
        body = text or "…"
        if self._answer_msg is None:
            await self._target.send(
                body[:_DISCORD_CHUNK_LIMIT],
                allowed_mentions=discord.AllowedMentions.none(),
            )
        else:
            try:
                await self._answer_msg.edit(
                    content=body[:_DISCORD_CHUNK_LIMIT],
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except Exception:
                logger.exception("Failed to finalize Discord answer chunk")
        self._answer_msg = None
        self._answer_dirty = False
        self._last_answer_edit = time.monotonic()


class NexTripDiscordClient(discord.Client):
    """Mention / DM / bot-owned-thread adapter for NexTrip."""

    def __init__(self, settings: BotSettings) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(intents=intents)
        self.settings = settings
        self.gateway = GatewayClient(settings)
        self._locks: dict[str, asyncio.Lock] = {}
        self._locks_guard = asyncio.Lock()

    async def setup_hook(self) -> None:
        logger.info("Discord client setup complete")

    async def close(self) -> None:
        await self.gateway.aclose()
        await super().close()

    async def on_ready(self) -> None:
        logger.info("Discord logged in as {} ({})", self.user, self.user and self.user.id)

    async def _lock_for(self, chat_id: str) -> asyncio.Lock:
        async with self._locks_guard:
            lock = self._locks.get(chat_id)
            if lock is None:
                lock = asyncio.Lock()
                self._locks[chat_id] = lock
            return lock

    def _allowed(self, message: discord.Message) -> bool:
        guild_allow = self.settings.discord_guild_allowlist
        channel_allow = self.settings.discord_channel_allowlist

        if isinstance(message.channel, discord.DMChannel):
            return True

        if message.guild is not None and guild_allow:
            if message.guild.id not in guild_allow:
                return False

        parent_id: int | None = None
        if isinstance(message.channel, discord.Thread):
            parent_id = message.channel.parent_id
        elif isinstance(message.channel, discord.abc.GuildChannel):
            parent_id = message.channel.id

        if channel_allow and parent_id is not None and parent_id not in channel_allow:
            return False
        return True

    def _should_respond(self, message: discord.Message) -> bool:
        if self.user is None:
            return False
        if message.author.bot or message.author.id == self.user.id:
            return False
        if isinstance(message.channel, discord.DMChannel):
            return True
        if self.user in message.mentions:
            return True
        if isinstance(message.channel, discord.Thread):
            return message.channel.owner_id == self.user.id
        return False

    async def on_message(self, message: discord.Message) -> None:
        if not self._should_respond(message):
            return
        if not self._allowed(message):
            logger.debug(
                "Ignoring Discord message outside allowlist guild={} channel={}",
                getattr(message.guild, "id", None),
                message.channel.id,
            )
            return
        if self.user is None:
            return

        prompt = _strip_bot_mention(message.content or "", self.user.id)
        if not prompt:
            return

        try:
            target = await self._resolve_target(message)
        except Exception:
            logger.exception("Failed to resolve Discord reply target")
            try:
                await message.channel.send(_APOLOGY)
            except Exception:
                logger.exception("Failed to send Discord apology")
            return

        chat_id = str(target.id)
        lock = await self._lock_for(chat_id)
        async with lock:
            streamer = _DiscordReplyStreamer(
                target=target,
                edit_interval=self.settings.discord_stream_edit_interval,
            )
            try:
                await streamer.start()
            except Exception:
                logger.exception("Failed to send Discord status message")
                try:
                    await target.send(_APOLOGY)
                except Exception:
                    logger.exception("Failed to send Discord apology")
                return

            typing_cm = target.typing()
            await typing_cm.__aenter__()
            typing_active = True
            try:
                async for kind, payload in self.gateway.chat_stream(
                    text=prompt,
                    chat_id=chat_id,
                    user_id=str(message.author.id),
                ):
                    if kind == "progress":
                        await streamer.on_progress(payload)
                        continue
                    if typing_active:
                        await typing_cm.__aexit__(None, None, None)
                        typing_active = False
                    await streamer.on_token(payload)
                await streamer.finish()
            except Exception:
                logger.exception(
                    "Discord gateway stream failed chat_id={} user_id={}",
                    chat_id,
                    message.author.id,
                )
                await streamer.fail()
            finally:
                if typing_active:
                    try:
                        await typing_cm.__aexit__(None, None, None)
                    except Exception:
                        logger.exception("Failed to stop Discord typing indicator")

    async def _resolve_target(
        self, message: discord.Message
    ) -> discord.abc.Messageable:
        if isinstance(message.channel, (discord.DMChannel, discord.Thread)):
            return message.channel

        if (
            self.settings.discord_reply_in_threads
            and isinstance(message.channel, discord.TextChannel)
            and self.user is not None
            and self.user in message.mentions
        ):
            prompt = _strip_bot_mention(message.content or "", self.user.id)
            return await message.create_thread(name=_thread_name(prompt))

        return message.channel

    async def _send_chunks(
        self,
        target: discord.abc.Messageable,
        text: str,
    ) -> None:
        chunks = _chunk_reply(text)
        for chunk in chunks:
            await target.send(
                chunk,
                allowed_mentions=discord.AllowedMentions.none(),
            )


def run(settings: BotSettings | None = None) -> None:
    """Start the Discord bot process."""
    cfg = settings or get_settings()

    from nextrip_bot.logging import setup_logging

    setup_logging(cfg.log_level)

    if not cfg.discord_enabled:
        logger.info(
            "DISCORD_ENABLED is false; Discord bot exiting (set true + token to enable)"
        )
        raise SystemExit(0)
    token = cfg.discord_bot_token.get_secret_value() if cfg.discord_bot_token else ""
    if not token:
        raise SystemExit("DISCORD_BOT_TOKEN is required when DISCORD_ENABLED=true")
    logger.info(
        "Starting Discord bot gateway_base_url={} timeout={}s edit_interval={}s",
        cfg.gateway_base_url,
        cfg.discord_request_timeout,
        cfg.discord_stream_edit_interval,
    )
    client = NexTripDiscordClient(cfg)
    client.run(token)


__all__ = [
    "GatewayClient",
    "NexTripDiscordClient",
    "run",
    "_chunk_reply",
]
