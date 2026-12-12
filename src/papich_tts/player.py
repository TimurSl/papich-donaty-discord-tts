"""Per-guild playback queue: donation sound -> TTS, one message after another."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import discord

from .engines import SynthResult

if TYPE_CHECKING:
    from .bot import PapichBot

log = logging.getLogger(__name__)

#: how often (seconds) a guild is told in chat that a fallback voice is speaking
FALLBACK_NOTICE_INTERVAL = 30 * 60

VoiceTarget = discord.VoiceChannel | discord.StageChannel


def atempo_filter(speed: float) -> str:
    """ffmpeg ``atempo`` only accepts 0.5..2.0 per instance (older builds); chain it."""
    parts = []
    while speed > 2.0:
        parts.append("atempo=2.0")
        speed /= 2.0
    while speed < 0.5:
        parts.append("atempo=0.5")
        speed /= 0.5
    parts.append(f"atempo={speed:.3f}")
    return ",".join(parts)


@dataclass
class Job:
    text: str
    voices: list[str | None]
    speed: float
    lang: str
    channel_id: int
    author_id: int
    #: notification sound to play first (None = no sound)
    sound: Path | None = None
    synth: asyncio.Task[SynthResult] | None = field(default=None, repr=False)


class GuildPlayer:
    def __init__(self, bot: "PapichBot", guild_id: int) -> None:
        self.bot = bot
        self.guild_id = guild_id
        self.queue: asyncio.Queue[Job] = asyncio.Queue()
        self.current: Job | None = None
        self._skip = asyncio.Event()
        self._worker: asyncio.Task[None] | None = None
        self._connect_lock = asyncio.Lock()
        self._fallback_noticed = 0.0

    # -- public API ---------------------------------------------------
    @property
    def guild(self) -> discord.Guild | None:
        return self.bot.get_guild(self.guild_id)

    @property
    def settings(self):
        return self.bot.db.guild(self.guild_id)

    def enqueue(self, job: Job) -> bool:
        if self.queue.qsize() >= self.bot.cfg.max_queue:
            return False
        # Start synthesizing immediately so it overlaps with the notification sound
        # and with whatever is playing right now.
        if job.text:  # empty text = only the notification sound (previews)
            job.synth = asyncio.create_task(
                self.bot.tts.synthesize(job.text, job.voices, job.speed, job.lang)
            )
        self.queue.put_nowait(job)
        self._ensure_worker()
        return True

    def skip(self) -> bool:
        guild = self.guild
        vc = guild.voice_client if guild else None
        if vc and isinstance(vc, discord.VoiceClient) and (vc.is_playing() or vc.is_paused()):
            self._skip.set()
            vc.stop()
            return True
        return False

    def clear(self) -> int:
        n = 0
        while not self.queue.empty():
            job = self.queue.get_nowait()
            self._discard(job)
            n += 1
        self.skip()
        return n

    async def connect(self, channel: VoiceTarget) -> discord.VoiceClient:
        async with self._connect_lock:
            guild = channel.guild
            vc = guild.voice_client
            if isinstance(vc, discord.VoiceClient) and vc.is_connected():
                if vc.channel.id != channel.id:
                    log.info("[%s] moving to #%s", guild.name, channel.name)
                    await vc.move_to(channel)
                return vc
            if vc is not None:  # stale client
                with contextlib.suppress(Exception):
                    await vc.disconnect(force=True)
            log.info("[%s] joining #%s", guild.name, channel.name)
            vc = await channel.connect(timeout=30, reconnect=True, self_deaf=True)
            if isinstance(channel, discord.StageChannel):
                with contextlib.suppress(discord.HTTPException):
                    await guild.me.edit(suppress=False)
            return vc  # type: ignore[return-value]

    async def disconnect(self) -> None:
        guild = self.guild
        if guild and guild.voice_client:
            log.info("[%s] leaving voice", guild.name)
            await guild.voice_client.disconnect(force=False)

    def stop(self) -> None:
        self.clear()
        if self._worker:
            self._worker.cancel()

    # -- internals ----------------------------------------------------
    def _ensure_worker(self) -> None:
        if self._worker is None or self._worker.done():
            self._worker = asyncio.create_task(self._run(), name=f"player-{self.guild_id}")

    @staticmethod
    def _discard(job: Job) -> None:
        if job.synth is None:
            return
        if not job.synth.done():
            job.synth.cancel()
        elif not job.synth.cancelled() and job.synth.exception() is None:
            job.synth.result().path.unlink(missing_ok=True)

    async def _run(self) -> None:
        while True:
            timeout = self.settings.idle_timeout or None
            try:
                job = await asyncio.wait_for(self.queue.get(), timeout=timeout)
            except asyncio.TimeoutError:
                await self._idle()
                continue
            self.current = job
            try:
                await self._handle(job)
            except asyncio.CancelledError:
                self._discard(job)
                raise
            except Exception:
                log.exception("[%s] failed to play message", self.guild_id)
                self._discard(job)
            finally:
                self.current = None

    async def _idle(self) -> None:
        settings = self.settings
        guild = self.guild
        if guild is None or guild.voice_client is None:
            return
        if settings.stay_connected and settings.voice_channel_id:
            return
        await self.disconnect()

    async def _handle(self, job: Job) -> None:
        guild = self.guild
        if guild is None:
            self._discard(job)
            return
        channel = guild.get_channel(job.channel_id)
        if not isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
            self._discard(job)
            return
        vc = await self.connect(channel)
        settings = self.settings
        self._skip.clear()

        if job.sound is not None and job.sound.exists():
            await self._play(vc, job.sound, settings.sound_volume)
            if self._skip.is_set():
                self._discard(job)
                return

        if job.synth is None:
            return
        try:
            result = await job.synth
        except Exception as exc:
            log.error("[%s] TTS failed: %s", guild.name, exc)
            return
        if result.failed:
            await self._notice_fallback(channel, result)
        try:
            if not vc.is_connected():
                vc = await self.connect(channel)
            await self._play(vc, result.path, settings.tts_volume, result.playback_speed)
        finally:
            result.path.unlink(missing_ok=True)

    async def _notice_fallback(self, channel: VoiceTarget, result: SynthResult) -> None:
        """Say in chat that the chosen voice failed, instead of silently swapping it."""
        now = time.monotonic()
        if self._fallback_noticed and now - self._fallback_noticed < FALLBACK_NOTICE_INTERVAL:
            return
        self._fallback_noticed = now
        tts = self.bot.tts
        first = result.failed[0]
        failed_voice = tts.find_voice(first.split(": ", 1)[0])
        name = failed_voice.name if failed_voice else first.split(": ", 1)[0]
        reason = first.split(": ", 1)[1] if ": " in first else first
        text = (
            f"⚠️ Голос **{name}** сейчас не работает, читаю голосом "
            f"**{tts.describe(result.voice)}**.\n-# {reason[:300]}"
        )
        with contextlib.suppress(discord.HTTPException, AttributeError):
            await channel.send(text, silent=True)

    async def _play(
        self, vc: discord.VoiceClient, path: Path, volume: int, speed: float = 1.0
    ) -> None:
        options = "-vn"
        if abs(speed - 1.0) > 0.01:
            options += f' -filter:a "{atempo_filter(speed)}"'
        source = discord.PCMVolumeTransformer(
            discord.FFmpegPCMAudio(
                str(path),
                executable=self.bot.cfg.ffmpeg,
                before_options="-nostdin",
                options=options,
            ),
            volume=max(0, volume) / 100,
        )
        loop = asyncio.get_running_loop()
        done: asyncio.Future[Exception | None] = loop.create_future()

        def after(err: Exception | None) -> None:
            loop.call_soon_threadsafe(lambda: done.done() or done.set_result(err))

        while vc.is_playing():  # e.g. a previous source being stopped
            await asyncio.sleep(0.05)
        vc.play(source, after=after)
        err = await done
        if err:
            log.warning("playback error: %s", err)
