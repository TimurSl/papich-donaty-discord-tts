"""The Discord client: reads messages and feeds the per-guild players."""

from __future__ import annotations

import asyncio
import logging

import discord
from discord.ext import commands

from .config import Config
from .db import Database, GuildSettings
from .engines import TTSManager
from .player import GuildPlayer, Job, VoiceTarget
from .sounds import SoundChoice, ensure_builtins, pick_sound, sound_pool
from .text import clean_name, clean_text, has_speakable, render_template

log = logging.getLogger(__name__)


class PapichBot(commands.Bot):
    def __init__(self, cfg: Config) -> None:
        intents = discord.Intents.default()
        intents.message_content = True  # privileged: enable it in the developer portal
        intents.voice_states = True
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            help_command=None,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        self.cfg = cfg
        self.db = Database(cfg.db_path)
        self.tts = TTSManager(cfg)
        self.players: dict[int, GuildPlayer] = {}
        self._prepare_task: asyncio.Task[None] | None = None

    # -- lifecycle ------------------------------------------------------
    async def setup_hook(self) -> None:
        from .commands import AdminCommands, UserCommands

        await asyncio.to_thread(ensure_builtins, self.cfg.sounds_dir)
        await self.add_cog(UserCommands(self))
        await self.add_cog(AdminCommands(self))
        if self.cfg.dev_guild_id:
            guild = discord.Object(id=self.cfg.dev_guild_id)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
        else:
            synced = await self.tree.sync()
        log.info("Synced %d application commands", len(synced))
        if self.cfg.preload_models:
            self._prepare_task = asyncio.create_task(self.tts.prepare())

    async def on_ready(self) -> None:
        assert self.user is not None
        log.info("Logged in as %s (%s) in %d guilds", self.user, self.user.id, len(self.guilds))
        for guild in self.guilds:
            await self.join_configured(guild)

    async def close(self) -> None:
        for player in self.players.values():
            player.stop()
        await super().close()
        self.db.close()

    # -- helpers --------------------------------------------------------
    def player(self, guild: discord.Guild | int) -> GuildPlayer:
        gid = guild if isinstance(guild, int) else guild.id
        if gid not in self.players:
            self.players[gid] = GuildPlayer(self, gid)
        return self.players[gid]

    def configured_voice_channel(self, guild: discord.Guild, gs: GuildSettings) -> VoiceTarget | None:
        if not gs.voice_channel_id:
            return None
        ch = guild.get_channel(gs.voice_channel_id)
        return ch if isinstance(ch, (discord.VoiceChannel, discord.StageChannel)) else None

    async def join_configured(self, guild: discord.Guild) -> None:
        gs = self.db.guild(guild.id)
        if not (gs.enabled and gs.stay_connected):
            return
        channel = self.configured_voice_channel(guild, gs)
        if channel is None:
            return
        try:
            await self.player(guild).connect(channel)
        except Exception as exc:
            log.warning("[%s] could not join #%s: %s", guild.name, channel.name, exc)

    @staticmethod
    def can_speak(channel: VoiceTarget) -> bool:
        perms = channel.permissions_for(channel.guild.me)
        return perms.connect and perms.speak

    def resolve_target(self, message: discord.Message, gs: GuildSettings) -> VoiceTarget | None:
        """Which voice channel should this message be read in (or None to ignore it)."""
        channel = message.channel
        author = message.author
        if isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
            # The built-in text chat of a voice channel.
            if gs.read_voice_chats or channel.id in gs.text_channel_ids:
                return channel
            return None
        channel_ids = {channel.id}
        if isinstance(channel, discord.Thread) and channel.parent_id:
            channel_ids.add(channel.parent_id)
        if not channel_ids & set(gs.text_channel_ids):
            return None
        assert message.guild is not None
        target = self.configured_voice_channel(message.guild, gs)
        if target is not None:
            return target
        if gs.follow_author and isinstance(author, discord.Member) and author.voice:
            return author.voice.channel  # type: ignore[return-value]
        return None

    def build_speech(self, author: discord.abc.User, content: str, gs: GuildSettings, channel_name: str = "", guild_name: str = "") -> str | None:
        text = clean_text(content, max_length=gs.max_length)
        if not has_speakable(text):
            return None
        us = self.db.user(author.id)
        name = clean_name(us.nickname or getattr(author, "display_name", None) or author.name)
        return render_template(
            gs.template, user=name, message=text, channel=channel_name, server=guild_name
        )

    # -- effective per-user settings -------------------------------------
    def user_language(self, guild_id: int, user_id: int) -> str:
        return (
            self.db.user(user_id).language
            or self.db.guild(guild_id).language
            or self.cfg.default_language
        )

    def user_speed(self, guild_id: int, user_id: int) -> float:
        speed = self.db.user(user_id).speed
        return speed if speed else self.db.guild(guild_id).default_speed or 1.0

    def sound_pool(self, guild_id: int) -> list[SoundChoice]:
        gs = self.db.guild(guild_id)
        uploaded = [(s.name, s.path) for s in self.db.sounds(guild_id)]
        return sound_pool(self.cfg.sounds_dir, uploaded, gs.builtin_sounds)

    def user_sound(self, guild_id: int, user_id: int) -> SoundChoice | None:
        if not self.db.guild(guild_id).sound_enabled:
            return None
        choice = self.db.user(user_id).sounds.get(str(guild_id))
        return pick_sound(self.sound_pool(guild_id), choice)

    def speak(
        self,
        guild: discord.Guild,
        author: discord.abc.User,
        speech: str,
        target: VoiceTarget,
        *,
        voice: str | None = None,
        play_sound: bool = True,
        sound: SoundChoice | None = None,
        lang: str | None = None,
    ) -> bool:
        gs = self.db.guild(guild.id)
        us = self.db.user(author.id)
        if play_sound and sound is None:
            sound = self.user_sound(guild.id, author.id)
        job = Job(
            text=speech,
            voices=[voice, us.voice, gs.default_voice],
            speed=self.user_speed(guild.id, author.id),
            lang=lang or self.user_language(guild.id, author.id),
            channel_id=target.id,
            author_id=author.id,
            sound=sound.path if (play_sound and sound) else None,
        )
        return self.player(guild).enqueue(job)

    # -- events ---------------------------------------------------------
    async def on_message(self, message: discord.Message) -> None:
        if message.guild is None or self.user is None or message.author.id == self.user.id:
            return
        if message.type not in (discord.MessageType.default, discord.MessageType.reply):
            return
        gs = self.db.guild(message.guild.id)
        if not gs.enabled:
            return
        author = message.author
        if author.bot and not gs.read_bots:
            return
        if message.webhook_id and not gs.read_bots:
            return
        content = message.clean_content
        if not content or any(content.startswith(p) for p in gs.ignore_prefixes if p):
            return
        target = self.resolve_target(message, gs)
        if target is None:
            return
        if isinstance(author, discord.Member):
            if gs.require_in_voice and (author.voice is None or author.voice.channel != target):
                return
            if gs.allowed_role_id and not any(r.id == gs.allowed_role_id for r in author.roles):
                return
        if not self.db.user(author.id).enabled:
            return
        if not self.can_speak(target):
            log.warning("[%s] missing connect/speak permission in #%s", message.guild.name, target.name)
            return
        speech = self.build_speech(
            author, content, gs, getattr(message.channel, "name", ""), message.guild.name
        )
        if speech is None:
            return
        if not self.speak(message.guild, author, speech, target):
            log.info("[%s] queue full, dropping message", message.guild.name)
            try:
                await message.add_reaction("⏳")
            except discord.HTTPException:
                pass

    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
        guild = member.guild
        gs = self.db.guild(guild.id)
        if self.user and member.id == self.user.id:
            # Kicked/disconnected while we should stay: come back.
            if before.channel and after.channel is None and gs.stay_connected:
                await asyncio.sleep(5)
                if guild.voice_client is None:
                    await self.join_configured(guild)
            return
        if member.bot:
            return
        vc = guild.voice_client
        if vc is None:
            # Auto-join the configured voice channel as soon as somebody shows up there.
            if (
                gs.enabled
                and gs.voice_channel_id
                and after.channel is not None
                and after.channel.id == gs.voice_channel_id
            ):
                channel = self.configured_voice_channel(guild, gs)
                if channel and self.can_speak(channel):
                    try:
                        await self.player(guild).connect(channel)
                    except Exception as exc:
                        log.warning("[%s] auto-join failed: %s", guild.name, exc)
            return
        if gs.stay_connected:
            return
        # Leave when everybody else left.
        channel = vc.channel
        if before.channel == channel and after.channel != channel:
            if not any(not m.bot for m in channel.members):
                player = self.player(guild)
                player.clear()
                await player.disconnect()
