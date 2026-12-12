"""Slash commands: ``/tts ...`` for everyone, ``/ttsadmin ...`` for server managers."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from .engines import LANGUAGES
from .sounds import BUILTINS, NONE, RANDOM
from .ui import (
    SPEED_MAX,
    SPEED_MIN,
    PREVIEW_TEXT,
    AdminPanel,
    UserPanel,
    admin_embed,
    clamp_speed,
    sound_label,
    user_embed,
    voice_target,
)

if TYPE_CHECKING:
    from .bot import PapichBot

log = logging.getLogger(__name__)

MAX_SOUND_BYTES = 8 * 1024 * 1024
MAX_SOUND_SECONDS = 15
SOUND_EXTS = (".mp3", ".wav", ".ogg", ".opus", ".m4a", ".flac", ".aac", ".webm")


def _member(interaction: discord.Interaction) -> discord.Member:
    assert isinstance(interaction.user, discord.Member)
    return interaction.user


# ----------------------------------------------------------------------------
# autocompletes (shared)
# ----------------------------------------------------------------------------
async def voice_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    bot: PapichBot = interaction.client  # type: ignore[assignment]
    lang = bot.user_language(interaction.guild_id or 0, interaction.user.id)
    q = current.lower().strip()
    voices = bot.tts.voices()
    # Current language first, then language-specific before multilingual.
    voices.sort(key=lambda v: (not v.supports(lang), v.languages is None))
    out = []
    for v in voices:
        title = bot.tts.engines[v.engine].title
        langs = "/".join(v.languages) if v.languages else "любой язык"
        label = f"{v.name} — {title} [{langs}]"
        if q and q not in label.lower() and q not in v.key.lower() and q not in v.description.lower():
            continue
        out.append(app_commands.Choice(name=label[:100], value=v.key[:100]))
        if len(out) >= 25:
            break
    return out


async def language_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    bot: PapichBot = interaction.client  # type: ignore[assignment]
    q = current.lower()
    return [
        app_commands.Choice(name=f"{name} ({code})", value=code)
        for code, name in bot.tts.languages().items()
        if q in code or q in name.lower()
    ][:25]


async def sound_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    bot: PapichBot = interaction.client  # type: ignore[assignment]
    q = current.lower()
    out = [
        app_commands.Choice(name="🎲 Случайный", value=RANDOM),
        app_commands.Choice(name="🔇 Без звука", value=NONE),
    ]
    for s in bot.sound_pool(interaction.guild_id or 0):
        label = sound_label(s.name)
        if q in label.lower():
            out.append(app_commands.Choice(name=label[:100], value=s.name[:100]))
    return [c for c in out if q in c.name.lower() or q in c.value][:25]


async def uploaded_sound_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    bot: PapichBot = interaction.client  # type: ignore[assignment]
    q = current.lower()
    return [
        app_commands.Choice(name=s.name[:100], value=s.name[:100])
        for s in bot.db.sounds(interaction.guild_id or 0)
        if q in s.name.lower()
    ][:25]


# ----------------------------------------------------------------------------
# /tts
# ----------------------------------------------------------------------------
@app_commands.guild_only()
class UserCommands(commands.GroupCog, group_name="tts", group_description="Озвучка сообщений (TTS) — личные настройки"):
    def __init__(self, bot: "PapichBot") -> None:
        self.bot = bot
        super().__init__()

    def _save(self, user_id: int, **changes) -> None:
        us = self.bot.db.user(user_id)
        for k, v in changes.items():
            setattr(us, k, v)
        self.bot.db.save_user(user_id, us)

    async def _show(self, interaction: discord.Interaction, note: str | None = None) -> None:
        assert interaction.guild is not None
        await interaction.response.send_message(
            note, embed=user_embed(self.bot, interaction.guild, interaction.user), ephemeral=True
        )

    @app_commands.command(name="panel", description="Панель настроек: язык, голос, звук, скорость")
    async def panel(self, interaction: discord.Interaction) -> None:
        assert interaction.guild is not None
        await interaction.response.send_message(
            embed=user_embed(self.bot, interaction.guild, interaction.user),
            view=UserPanel(self.bot, interaction.user, interaction.guild),
            ephemeral=True,
        )

    @app_commands.command(name="settings", description="Показать мои настройки")
    async def settings(self, interaction: discord.Interaction) -> None:
        await self._show(interaction)

    @app_commands.command(name="voice", description="Выбрать голос (Максим, Silero, Piper, Edge, Google, eSpeak…)")
    @app_commands.describe(voice="Голос; пусто — по умолчанию")
    @app_commands.autocomplete(voice=voice_autocomplete)
    async def voice(self, interaction: discord.Interaction, voice: str | None = None) -> None:
        if voice is None:
            self._save(interaction.user.id, voice=None)
            return await self._show(interaction, "Голос сброшен на стандартный.")
        v = self.bot.tts.find_voice(voice)
        if v is None:
            return await interaction.response.send_message("Нет такого голоса. Список: `/tts voices`", ephemeral=True)
        changes: dict = {"voice": v.key}
        lang = self.bot.user_language(interaction.guild_id or 0, interaction.user.id)
        note = f"Голос: **{self.bot.tts.describe(v)}**"
        if not v.supports(lang) and v.languages:
            changes["language"] = v.languages[0]
            note += f" · язык переключён на **{LANGUAGES.get(v.languages[0], v.languages[0])}**"
        self._save(interaction.user.id, **changes)
        await self._show(interaction, note)

    @app_commands.command(name="language", description="Выбрать язык озвучки")
    @app_commands.describe(language="Язык; пусто — по умолчанию сервера")
    @app_commands.autocomplete(language=language_autocomplete)
    async def language(self, interaction: discord.Interaction, language: str | None = None) -> None:
        if language is not None:
            language = language.lower().strip()
            if language not in LANGUAGES:
                return await interaction.response.send_message("Неизвестный язык.", ephemeral=True)
        us = self.bot.db.user(interaction.user.id)
        us.language = language
        voice = self.bot.tts.find_voice(us.voice)
        note = "Язык обновлён."
        if language and voice and not voice.supports(language):
            us.voice = None
            note += f" Голос {voice.name} не говорит на этом языке — выбран стандартный."
        self.bot.db.save_user(interaction.user.id, us)
        await self._show(interaction, note)

    @app_commands.command(name="speed", description=f"Скорость речи ({SPEED_MIN}–{SPEED_MAX}, 1 — обычная)")
    @app_commands.describe(speed="Множитель скорости; пусто — по умолчанию сервера")
    async def speed(
        self,
        interaction: discord.Interaction,
        speed: app_commands.Range[float, SPEED_MIN, SPEED_MAX] | None = None,
    ) -> None:
        self._save(interaction.user.id, speed=clamp_speed(speed) if speed else None)
        await self._show(interaction)

    @app_commands.command(name="sound", description="Звук перед сообщением (или случайный)")
    @app_commands.autocomplete(sound=sound_autocomplete)
    async def sound(self, interaction: discord.Interaction, sound: str) -> None:
        names = {s.name.lower(): s.name for s in self.bot.sound_pool(interaction.guild_id or 0)}
        if sound not in (RANDOM, NONE) and sound.lower() not in names:
            return await interaction.response.send_message("Нет такого звука. Список: `/tts sounds`", ephemeral=True)
        us = self.bot.db.user(interaction.user.id)
        us.sounds[str(interaction.guild_id)] = names.get(sound.lower(), sound)
        self.bot.db.save_user(interaction.user.id, us)
        await self._show(interaction)

    @app_commands.command(name="sounds", description="Список звуков доната на сервере")
    async def sounds(self, interaction: discord.Interaction) -> None:
        pool = self.bot.sound_pool(interaction.guild_id or 0)
        lines = [f"• {sound_label(s.name)}" + (" *(встроенный)*" if s.builtin else "") for s in pool]
        e = discord.Embed(title="🔔 Звуки доната", description="\n".join(lines) or "—", color=discord.Color.gold())
        e.set_footer(text="Выбрать: /tts sound · без выбора — случайный")
        await interaction.response.send_message(embed=e, ephemeral=True)

    @app_commands.command(name="sound-preview", description="Прослушать звук доната")
    @app_commands.autocomplete(sound=sound_autocomplete)
    async def sound_preview(self, interaction: discord.Interaction, sound: str) -> None:
        member = _member(interaction)
        target = voice_target(self.bot, member)
        if target is None:
            return await interaction.response.send_message("Зайди в голосовой канал 🙂", ephemeral=True)
        pool = self.bot.sound_pool(member.guild.id)
        chosen = next((s for s in pool if s.name.lower() == sound.lower()), None)
        if chosen is None:
            return await interaction.response.send_message("Нет такого звука.", ephemeral=True)
        ok = self.bot.speak(member.guild, member, "", target, sound=chosen)
        await interaction.response.send_message(
            f"▶️ {sound_label(chosen.name)}" if ok else "Очередь переполнена", ephemeral=True
        )

    @app_commands.command(name="voices", description="Все доступные голоса и языки")
    @app_commands.describe(language="Показать голоса только для этого языка")
    @app_commands.autocomplete(language=language_autocomplete)
    async def voices(self, interaction: discord.Interaction, language: str | None = None) -> None:
        e = discord.Embed(title="🗣️ Голоса", color=discord.Color.green())
        for engine in self.bot.tts.engines.values():
            reason = engine.check()
            if reason:
                e.add_field(name=f"~~{engine.title}~~", value=f"недоступен: {reason}", inline=False)
                continue
            vs = [v for v in engine.voices() if v.supports(language)]
            if not vs:
                continue
            text = ", ".join(f"`{v.id}` {v.name}" for v in vs)
            if len(text) > 1000:
                text = text[:990] + f"… (всего {len(vs)})"
            spoken = engine.languages()
            langs = "любые" if spoken is None else ", ".join(sorted(spoken))
            e.add_field(name=f"{engine.title} · языки: {langs}", value=text, inline=False)
        await interaction.response.send_message(embed=e, ephemeral=True)

    @app_commands.command(name="reading", description="Читать ли мои сообщения")
    async def reading(self, interaction: discord.Interaction, enabled: bool) -> None:
        self._save(interaction.user.id, enabled=enabled)
        await self._show(interaction)

    @app_commands.command(name="nickname", description="Имя, которое бот произносит вместо ника")
    @app_commands.describe(name="Пусто — использовать ник")
    async def nickname(self, interaction: discord.Interaction, name: app_commands.Range[str, 1, 64] | None = None) -> None:
        self._save(interaction.user.id, nickname=name)
        await self._show(interaction)

    @app_commands.command(name="reset", description="Сбросить все мои настройки")
    async def reset(self, interaction: discord.Interaction) -> None:
        from .db import UserSettings

        self.bot.db.save_user(interaction.user.id, UserSettings())
        await self._show(interaction, "Настройки сброшены.")

    @app_commands.command(name="say", description="Озвучить текст в голосовом канале")
    async def say(self, interaction: discord.Interaction, text: str) -> None:
        member = _member(interaction)
        target = voice_target(self.bot, member)
        if target is None:
            return await interaction.response.send_message("Зайди в голосовой канал 🙂", ephemeral=True)
        speech = self.bot.build_speech(member, text, self.bot.db.guild(member.guild.id))
        if speech is None:
            return await interaction.response.send_message("Тут нечего читать 🤔", ephemeral=True)
        ok = self.bot.speak(member.guild, member, speech, target)
        await interaction.response.send_message("🔊 В очереди" if ok else "Очередь переполнена", ephemeral=True)

    @app_commands.command(name="preview", description="Прослушать голос")
    @app_commands.autocomplete(voice=voice_autocomplete)
    async def preview(self, interaction: discord.Interaction, voice: str | None = None, text: str | None = None) -> None:
        member = _member(interaction)
        target = voice_target(self.bot, member)
        if target is None:
            return await interaction.response.send_message("Зайди в голосовой канал 🙂", ephemeral=True)
        v = self.bot.tts.find_voice(voice) if voice else None
        lang = self.bot.user_language(member.guild.id, member.id)
        if v and not v.supports(lang) and v.languages:
            lang = v.languages[0]
        name = self.bot.db.user(member.id).nickname or member.display_name
        speech = text or PREVIEW_TEXT.get(lang, PREVIEW_TEXT["en"]).format(user=name)
        ok = self.bot.speak(member.guild, member, speech, target, voice=v.key if v else None, lang=lang)
        await interaction.response.send_message("▶️ Играю" if ok else "Очередь переполнена", ephemeral=True)

    @app_commands.command(name="skip", description="Пропустить текущее сообщение")
    async def skip(self, interaction: discord.Interaction) -> None:
        ok = self.bot.player(interaction.guild_id or 0).skip()
        await interaction.response.send_message("⏭️ Пропущено" if ok else "Сейчас ничего не играет", ephemeral=True)

    @app_commands.command(name="clear", description="Очистить очередь")
    async def clear(self, interaction: discord.Interaction) -> None:
        n = self.bot.player(interaction.guild_id or 0).clear()
        await interaction.response.send_message(f"🧹 Убрано из очереди: {n}", ephemeral=True)

    @app_commands.command(name="join", description="Позвать бота в мой голосовой канал")
    async def join(self, interaction: discord.Interaction) -> None:
        member = _member(interaction)
        target = voice_target(self.bot, member)
        if target is None:
            return await interaction.response.send_message("Зайди в голосовой канал 🙂", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        await self.bot.player(member.guild).connect(target)
        await interaction.followup.send(f"Подключился к {target.mention}", ephemeral=True)

    @app_commands.command(name="leave", description="Выгнать бота из голосового канала")
    async def leave(self, interaction: discord.Interaction) -> None:
        player = self.bot.player(interaction.guild_id or 0)
        player.clear()
        await player.disconnect()
        await interaction.response.send_message("👋", ephemeral=True)


# ----------------------------------------------------------------------------
# /ttsadmin
# ----------------------------------------------------------------------------
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
class AdminCommands(commands.GroupCog, group_name="ttsadmin", group_description="Настройки TTS сервера"):
    def __init__(self, bot: "PapichBot") -> None:
        self.bot = bot
        super().__init__()

    async def _show(self, interaction: discord.Interaction, note: str | None = None) -> None:
        assert interaction.guild is not None
        if interaction.response.is_done():
            await interaction.followup.send(note, embed=admin_embed(self.bot, interaction.guild), ephemeral=True)
        else:
            await interaction.response.send_message(note, embed=admin_embed(self.bot, interaction.guild), ephemeral=True)

    @app_commands.command(name="panel", description="Админ-панель TTS")
    async def panel(self, interaction: discord.Interaction) -> None:
        assert interaction.guild is not None
        await interaction.response.send_message(
            embed=admin_embed(self.bot, interaction.guild),
            view=AdminPanel(self.bot, interaction.user, interaction.guild),
            ephemeral=True,
        )

    @app_commands.command(name="show", description="Показать настройки сервера")
    async def show(self, interaction: discord.Interaction) -> None:
        await self._show(interaction)

    @app_commands.command(name="set", description="Изменить настройки (укажи только нужные)")
    @app_commands.describe(
        enabled="Бот включён",
        read_voice_chats="Читать текстовые чаты голосовых каналов",
        follow_author="Если голосовой канал не задан — идти в канал автора",
        stay_connected="Постоянно сидеть в заданном голосовом канале",
        require_in_voice="Читать только тех, кто в голосовом канале",
        read_bots="Читать сообщения ботов",
        sound_enabled="Проигрывать звук доната перед сообщением",
        builtin_sounds="Добавить встроенные звуки к загруженным",
        max_length="Лимит символов на сообщение, 0 — без ограничений",
        tts_volume="Громкость голоса, %",
        sound_volume="Громкость звука доната, %",
        default_speed="Скорость речи по умолчанию",
        idle_timeout="Выходить из канала после N секунд тишины (0 — никогда)",
        template="Шаблон фразы: {user}, {message}, {channel}, {server}",
        ignore_prefixes="Не читать сообщения с этими префиксами (через пробел)",
    )
    async def set_(
        self,
        interaction: discord.Interaction,
        enabled: bool | None = None,
        read_voice_chats: bool | None = None,
        follow_author: bool | None = None,
        stay_connected: bool | None = None,
        require_in_voice: bool | None = None,
        read_bots: bool | None = None,
        sound_enabled: bool | None = None,
        builtin_sounds: bool | None = None,
        max_length: app_commands.Range[int, 0] | None = None,
        tts_volume: app_commands.Range[int, 0, 400] | None = None,
        sound_volume: app_commands.Range[int, 0, 400] | None = None,
        default_speed: app_commands.Range[float, SPEED_MIN, SPEED_MAX] | None = None,
        idle_timeout: app_commands.Range[int, 0] | None = None,
        template: str | None = None,
        ignore_prefixes: str | None = None,
    ) -> None:
        if template is not None and "{message}" not in template:
            return await interaction.response.send_message("В шаблоне должен быть `{message}`", ephemeral=True)
        gs = self.bot.db.guild(interaction.guild_id or 0)
        values = dict(
            enabled=enabled, read_voice_chats=read_voice_chats, follow_author=follow_author,
            stay_connected=stay_connected, require_in_voice=require_in_voice, read_bots=read_bots,
            sound_enabled=sound_enabled, builtin_sounds=builtin_sounds, max_length=max_length,
            tts_volume=tts_volume, sound_volume=sound_volume,
            default_speed=clamp_speed(default_speed) if default_speed else None,
            idle_timeout=idle_timeout, template=template,
            ignore_prefixes=ignore_prefixes.split() if ignore_prefixes is not None else None,
        )
        for key, value in values.items():
            if value is not None:
                setattr(gs, key, value)
        self.bot.db.save_guild(interaction.guild_id or 0, gs)
        await self._show(interaction, "Сохранено.")
        if interaction.guild and (stay_connected or enabled):
            await self.bot.join_configured(interaction.guild)

    @app_commands.command(name="channel-add", description="Читать сообщения из этого канала")
    async def channel_add(
        self, interaction: discord.Interaction,
        channel: discord.TextChannel | discord.VoiceChannel | discord.StageChannel,
    ) -> None:
        gs = self.bot.db.guild(interaction.guild_id or 0)
        if channel.id not in gs.text_channel_ids:
            gs.text_channel_ids.append(channel.id)
            self.bot.db.save_guild(interaction.guild_id or 0, gs)
        await self._show(interaction)

    @app_commands.command(name="channel-remove", description="Перестать читать канал")
    async def channel_remove(
        self, interaction: discord.Interaction,
        channel: discord.TextChannel | discord.VoiceChannel | discord.StageChannel,
    ) -> None:
        gs = self.bot.db.guild(interaction.guild_id or 0)
        gs.text_channel_ids = [c for c in gs.text_channel_ids if c != channel.id]
        self.bot.db.save_guild(interaction.guild_id or 0, gs)
        await self._show(interaction)

    @app_commands.command(name="voice-channel", description="Голосовой канал для озвучки (пусто — канал автора)")
    async def voice_channel(
        self, interaction: discord.Interaction,
        channel: discord.VoiceChannel | discord.StageChannel | None = None,
        stay: bool | None = None,
    ) -> None:
        gs = self.bot.db.guild(interaction.guild_id or 0)
        gs.voice_channel_id = channel.id if channel else None
        if stay is not None:
            gs.stay_connected = stay
        self.bot.db.save_guild(interaction.guild_id or 0, gs)
        await self._show(interaction)
        if interaction.guild:
            await self.bot.join_configured(interaction.guild)

    @app_commands.command(name="default-voice", description="Голос по умолчанию на сервере")
    @app_commands.autocomplete(voice=voice_autocomplete)
    async def default_voice(self, interaction: discord.Interaction, voice: str | None = None) -> None:
        v = self.bot.tts.find_voice(voice) if voice else None
        if voice and v is None:
            return await interaction.response.send_message("Нет такого голоса.", ephemeral=True)
        gs = self.bot.db.guild(interaction.guild_id or 0)
        gs.default_voice = v.key if v else None
        self.bot.db.save_guild(interaction.guild_id or 0, gs)
        await self._show(interaction)

    @app_commands.command(name="language", description="Язык по умолчанию на сервере")
    @app_commands.autocomplete(language=language_autocomplete)
    async def language(self, interaction: discord.Interaction, language: str | None = None) -> None:
        if language and language not in LANGUAGES:
            return await interaction.response.send_message("Неизвестный язык.", ephemeral=True)
        gs = self.bot.db.guild(interaction.guild_id or 0)
        gs.language = language
        self.bot.db.save_guild(interaction.guild_id or 0, gs)
        await self._show(interaction)

    @app_commands.command(name="role", description="Читать только участников с ролью (пусто — всех)")
    async def role(self, interaction: discord.Interaction, role: discord.Role | None = None) -> None:
        gs = self.bot.db.guild(interaction.guild_id or 0)
        gs.allowed_role_id = role.id if role else None
        self.bot.db.save_guild(interaction.guild_id or 0, gs)
        await self._show(interaction)

    # -- sounds ---------------------------------------------------------------
    @app_commands.command(name="sound-add", description="Добавить звук доната в список сервера")
    @app_commands.describe(name="Название звука", file="Аудиофайл (mp3/wav/ogg…, до 8 МБ; обрезается до 15 с)")
    async def sound_add(
        self, interaction: discord.Interaction, name: app_commands.Range[str, 1, 32], file: discord.Attachment
    ) -> None:
        name = name.strip()
        if name.lower() in (RANDOM, NONE) or not re.fullmatch(r"[\w\- ]+", name):
            return await interaction.response.send_message(
                "Название: буквы, цифры, пробел, `-`, `_` (и не `random`/`none`).", ephemeral=True
            )
        is_audio = (file.content_type or "").startswith(("audio/", "video/ogg", "video/webm"))
        if not is_audio and not file.filename.lower().endswith(SOUND_EXTS):
            return await interaction.response.send_message("Это не похоже на аудиофайл.", ephemeral=True)
        if file.size > MAX_SOUND_BYTES:
            return await interaction.response.send_message("Файл больше 8 МБ.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        gid = interaction.guild_id or 0
        folder = self.bot.cfg.sounds_dir / f"guild_{gid}"
        folder.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^\w\-]+", "_", name.lower())
        raw = folder / f".upload_{slug}"
        dest = folder / f"{slug}.ogg"
        await file.save(raw)
        try:
            proc = await asyncio.create_subprocess_exec(
                self.bot.cfg.ffmpeg, "-nostdin", "-y", "-v", "error", "-i", str(raw),
                "-t", str(MAX_SOUND_SECONDS), "-vn", "-ac", "2", "-ar", "48000",
                "-c:a", "libopus", "-b:a", "128k", str(dest),
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
            )
            _, err = await proc.communicate()
        finally:
            raw.unlink(missing_ok=True)
        if proc.returncode != 0 or not dest.exists():
            log.warning("sound upload failed: %s", err.decode(errors="replace"))
            return await interaction.followup.send("Не удалось обработать файл 😢", ephemeral=True)
        self.bot.db.add_sound(gid, name, str(dest))
        await self._show(interaction, f"Добавлен звук **{name}**.")

    @app_commands.command(name="sound-remove", description="Удалить загруженный звук")
    @app_commands.autocomplete(name=uploaded_sound_autocomplete)
    async def sound_remove(self, interaction: discord.Interaction, name: str) -> None:
        removed = self.bot.db.remove_sound(interaction.guild_id or 0, name)
        if removed is None:
            hint = " Встроенные звуки отключаются через `/ttsadmin set builtin_sounds:False`." if name in BUILTINS else ""
            return await interaction.response.send_message("Нет такого загруженного звука." + hint, ephemeral=True)
        from pathlib import Path

        Path(removed.path).unlink(missing_ok=True)
        await self._show(interaction, f"Удалён звук **{removed.name}**.")
