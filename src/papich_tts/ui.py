"""Interactive panels (Discord components) for users and admins."""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord

from .engines import LANGUAGES
from .sounds import BUILTINS, NONE, RANDOM

if TYPE_CHECKING:
    from .bot import PapichBot

SPEED_MIN = 0.3
SPEED_MAX = 3.0


def clamp_speed(value: float) -> float:
    return round(max(SPEED_MIN, min(SPEED_MAX, value)), 2)


def sound_label(name: str) -> str:
    if name in BUILTINS:
        return f"{BUILTINS[name][0]} [{name}]"
    return name


def voice_target(bot: "PapichBot", member: discord.Member) -> discord.VoiceChannel | discord.StageChannel | None:
    """Voice channel to use for previews / ``/tts say``."""
    if member.voice and member.voice.channel:
        return member.voice.channel  # type: ignore[return-value]
    gs = bot.db.guild(member.guild.id)
    return bot.configured_voice_channel(member.guild, gs)


# ----------------------------------------------------------------------------
# embeds
# ----------------------------------------------------------------------------
def user_embed(bot: "PapichBot", guild: discord.Guild, user: discord.abc.User) -> discord.Embed:
    us = bot.db.user(user.id)
    gs = bot.db.guild(guild.id)
    lang = bot.user_language(guild.id, user.id)
    cands = bot.tts.candidates([us.voice, gs.default_voice], lang)
    effective = bot.tts.describe(cands[0]) if cands else "нет доступных голосов"
    chosen = bot.tts.find_voice(us.voice)
    sound = us.sounds.get(str(guild.id)) or RANDOM
    e = discord.Embed(title="🔊 Мои настройки TTS", color=discord.Color.gold())
    e.add_field(
        name="Голос",
        value=(bot.tts.describe(chosen) if chosen else f"по умолчанию → {effective}")
        + (f"\n⚠️ сейчас звучит: {effective}" if chosen and cands and cands[0].key != chosen.key else ""),
        inline=False,
    )
    e.add_field(name="Язык", value=f"{LANGUAGES.get(lang, lang)} (`{lang}`)" + ("" if us.language else " — по умолчанию"))
    e.add_field(name="Скорость", value=f"×{bot.user_speed(guild.id, user.id):.2f}" + ("" if us.speed else " — по умолчанию"))
    sound_text = {RANDOM: "🎲 случайный", NONE: "🔇 без звука"}.get(sound, sound_label(sound))
    if not gs.sound_enabled:
        sound_text += " (звуки выключены на сервере)"
    e.add_field(name="Звук доната", value=sound_text)
    e.add_field(name="Читать мои сообщения", value="✅ да" if us.enabled else "❌ нет")
    if us.nickname:
        e.add_field(name="Имя для озвучки", value=us.nickname)
    return e


def admin_embed(bot: "PapichBot", guild: discord.Guild) -> discord.Embed:
    gs = bot.db.guild(guild.id)
    yn = lambda b: "✅" if b else "❌"  # noqa: E731
    vc = bot.configured_voice_channel(guild, gs)
    chans = [guild.get_channel(cid) for cid in gs.text_channel_ids]
    chan_text = ", ".join(c.mention for c in chans if c) or "—"
    dv = bot.tts.find_voice(gs.default_voice)
    lang = gs.language or bot.cfg.default_language
    sounds = bot.sound_pool(guild.id)
    e = discord.Embed(title="🛠️ Настройки TTS сервера", color=discord.Color.blurple())
    e.add_field(
        name="Чтение",
        value=(
            f"{yn(gs.enabled)} бот включён\n"
            f"{yn(gs.read_voice_chats)} читать текстовые чаты голосовых каналов\n"
            f"{yn(gs.follow_author)} идти в канал автора, если голосовой не задан\n"
            f"{yn(gs.require_in_voice)} только тех, кто в голосовом\n"
            f"{yn(gs.read_bots)} читать ботов"
        ),
        inline=False,
    )
    e.add_field(name="Текстовые каналы", value=chan_text, inline=False)
    e.add_field(
        name="Голосовой канал",
        value=(vc.mention if vc else "— (канал автора / чата)")
        + (f"\n{yn(gs.stay_connected)} сидеть в нём постоянно"),
        inline=False,
    )
    e.add_field(name="Язык по умолчанию", value=f"{LANGUAGES.get(lang, lang)} (`{lang}`)")
    e.add_field(name="Голос по умолчанию", value=bot.tts.describe(dv) if dv else "из конфига хоста")
    e.add_field(name="Скорость по умолчанию", value=f"×{gs.default_speed:.2f}")
    e.add_field(
        name="Лимит сообщения",
        value="без ограничений" if gs.max_length <= 0 else f"{gs.max_length} символов",
    )
    e.add_field(name="Громкость", value=f"TTS {gs.tts_volume}% · звук {gs.sound_volume}%")
    e.add_field(name="Шаблон", value=f"`{gs.template}`")
    e.add_field(
        name=f"Звуки доната ({len(sounds)})",
        value=(
            f"{yn(gs.sound_enabled)} проигрывать звук · {yn(gs.builtin_sounds)} встроенные\n"
            + ", ".join(sound_label(s.name) for s in sounds)[:900]
        ),
        inline=False,
    )
    if gs.allowed_role_id:
        role = guild.get_role(gs.allowed_role_id)
        e.add_field(name="Только для роли", value=role.mention if role else str(gs.allowed_role_id))
    e.set_footer(text="Префиксы-игнор: " + " ".join(gs.ignore_prefixes or ["—"]))
    return e


# ----------------------------------------------------------------------------
# user panel
# ----------------------------------------------------------------------------
class _OwnedView(discord.ui.View):
    def __init__(self, bot: "PapichBot", owner_id: int, guild: discord.Guild) -> None:
        super().__init__(timeout=600)
        self.bot = bot
        self.owner_id = owner_id
        self.guild = guild

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("Это не твоя панель 🙂", ephemeral=True)
            return False
        return True


class UserPanel(_OwnedView):
    def __init__(self, bot: "PapichBot", user: discord.abc.User, guild: discord.Guild) -> None:
        super().__init__(bot, user.id, guild)
        self.user = user
        self._build()

    def _build(self) -> None:
        self.clear_items()
        us = self.bot.db.user(self.user.id)
        lang = self.bot.user_language(self.guild.id, self.user.id)

        langs = list(self.bot.tts.languages().items())[:25]
        lang_select = discord.ui.Select(placeholder="🌐 Язык", row=0, options=[
            discord.SelectOption(label=name, value=code, description=code, default=code == lang)
            for code, name in langs
        ] or [discord.SelectOption(label="—", value="-")])
        lang_select.callback = self._on_lang
        self.add_item(lang_select)

        voices = self.bot.tts.voices(lang)
        # Prefer language-specific voices; multilingual ones afterwards.
        voices.sort(key=lambda v: v.languages is None)
        opts = [discord.SelectOption(label="По умолчанию", value="-", description="Голос по умолчанию для языка", default=us.voice is None)]
        for v in voices[:24]:
            opts.append(discord.SelectOption(
                label=v.name[:100],
                value=v.key[:100],
                description=f"{self.bot.tts.engines[v.engine].title} · {v.description}"[:100],
                default=v.key == us.voice,
            ))
        voice_select = discord.ui.Select(placeholder="🗣️ Голос (все голоса — /tts voice)", row=1, options=opts)
        voice_select.callback = self._on_voice
        self.add_item(voice_select)

        current = us.sounds.get(str(self.guild.id)) or RANDOM
        sopts = [
            discord.SelectOption(label="🎲 Случайный", value=RANDOM, default=current == RANDOM),
            discord.SelectOption(label="🔇 Без звука", value=NONE, default=current == NONE),
        ]
        for s in self.bot.sound_pool(self.guild.id)[:23]:
            sopts.append(discord.SelectOption(label=sound_label(s.name)[:100], value=s.name[:100], default=s.name == current))
        sound_select = discord.ui.Select(placeholder="🔔 Звук доната", row=2, options=sopts)
        sound_select.callback = self._on_sound
        self.add_item(sound_select)

        for label, delta in (("🐢 −0.1", -0.1), ("🐇 +0.1", 0.1)):
            b = discord.ui.Button(label=label, style=discord.ButtonStyle.secondary, row=3)
            b.callback = self._speed_cb(delta)
            self.add_item(b)
        reset = discord.ui.Button(label="×1.0", style=discord.ButtonStyle.secondary, row=3)
        reset.callback = self._speed_cb(None)
        self.add_item(reset)

        toggle = discord.ui.Button(
            label="Читать меня: да" if us.enabled else "Читать меня: нет",
            style=discord.ButtonStyle.success if us.enabled else discord.ButtonStyle.danger,
            row=4,
        )
        toggle.callback = self._on_toggle
        self.add_item(toggle)
        preview = discord.ui.Button(label="▶️ Прослушать", style=discord.ButtonStyle.primary, row=4)
        preview.callback = self._on_preview
        self.add_item(preview)

    async def _refresh(self, interaction: discord.Interaction) -> None:
        self._build()
        await interaction.response.edit_message(
            embed=user_embed(self.bot, self.guild, self.user), view=self
        )

    def _value(self, interaction: discord.Interaction) -> str:
        return (interaction.data or {}).get("values", ["-"])[0]  # type: ignore[union-attr]

    async def _on_lang(self, interaction: discord.Interaction) -> None:
        value = self._value(interaction)
        us = self.bot.db.user(self.user.id)
        if value in LANGUAGES:
            us.language = value
            voice = self.bot.tts.find_voice(us.voice)
            if voice and not voice.supports(value):
                us.voice = None
            self.bot.db.save_user(self.user.id, us)
        await self._refresh(interaction)

    async def _on_voice(self, interaction: discord.Interaction) -> None:
        value = self._value(interaction)
        us = self.bot.db.user(self.user.id)
        us.voice = None if value == "-" else value
        self.bot.db.save_user(self.user.id, us)
        await self._refresh(interaction)

    async def _on_sound(self, interaction: discord.Interaction) -> None:
        us = self.bot.db.user(self.user.id)
        us.sounds[str(self.guild.id)] = self._value(interaction)
        self.bot.db.save_user(self.user.id, us)
        await self._refresh(interaction)

    def _speed_cb(self, delta: float | None):
        async def cb(interaction: discord.Interaction) -> None:
            us = self.bot.db.user(self.user.id)
            if delta is None:
                us.speed = None
            else:
                us.speed = clamp_speed(self.bot.user_speed(self.guild.id, self.user.id) + delta)
            self.bot.db.save_user(self.user.id, us)
            await self._refresh(interaction)

        return cb

    async def _on_toggle(self, interaction: discord.Interaction) -> None:
        us = self.bot.db.user(self.user.id)
        us.enabled = not us.enabled
        self.bot.db.save_user(self.user.id, us)
        await self._refresh(interaction)

    async def _on_preview(self, interaction: discord.Interaction) -> None:
        member = interaction.user
        assert isinstance(member, discord.Member)
        target = voice_target(self.bot, member)
        if target is None:
            await interaction.response.send_message("Зайди в голосовой канал 🙂", ephemeral=True)
            return
        name = self.bot.db.user(member.id).nickname or member.display_name
        lang = self.bot.user_language(self.guild.id, member.id)
        text = PREVIEW_TEXT.get(lang, PREVIEW_TEXT["en"]).format(user=name)
        ok = self.bot.speak(self.guild, member, text, target)
        await interaction.response.send_message(
            "▶️ Играю в " + target.mention if ok else "Очередь переполнена", ephemeral=True
        )


PREVIEW_TEXT = {
    "ru": "{user} задонатил сто рублей! Привет, это мой новый голос.",
    "uk": "{user} задонатив сто гривень! Привіт, це мій новий голос.",
    "be": "{user} задонаціў сто рублёў! Прывітанне, гэта мой новы голас.",
    "kk": "{user} жүз теңге жіберді! Сәлем, бұл менің жаңа дауысым.",
    "en": "{user} donated five dollars! Hi, this is my new voice.",
    "de": "{user} hat fünf Euro gespendet! Hallo, das ist meine neue Stimme.",
    "fr": "{user} a fait un don de cinq euros ! Salut, c'est ma nouvelle voix.",
    "es": "¡{user} donó cinco euros! Hola, esta es mi nueva voz.",
    "pl": "{user} wpłacił pięć złotych! Cześć, to mój nowy głos.",
}


# ----------------------------------------------------------------------------
# admin panel
# ----------------------------------------------------------------------------
TOGGLES = [
    ("enabled", "Бот"),
    ("read_voice_chats", "Чаты войсов"),
    ("stay_connected", "Сидеть в войсе"),
    ("follow_author", "За автором"),
    ("require_in_voice", "Только из войса"),
    ("sound_enabled", "Звук доната"),
    ("builtin_sounds", "Встроенные звуки"),
    ("read_bots", "Читать ботов"),
]


class NumbersModal(discord.ui.Modal, title="Настройки TTS"):
    def __init__(self, bot: "PapichBot", guild: discord.Guild, panel: "AdminPanel") -> None:
        super().__init__()
        self.bot = bot
        self.guild = guild
        self.panel = panel
        gs = bot.db.guild(guild.id)
        self.max_length = discord.ui.TextInput(label="Лимит символов (0 = без ограничений)", default=str(gs.max_length), max_length=10)
        self.volumes = discord.ui.TextInput(label="Громкость TTS и звука, % (напр. 100 60)", default=f"{gs.tts_volume} {gs.sound_volume}", max_length=15)
        self.speed = discord.ui.TextInput(label="Скорость по умолчанию (0.3–3.0)", default=f"{gs.default_speed:g}", max_length=6)
        self.template = discord.ui.TextInput(label="Шаблон ({user}, {message}, {channel})", default=gs.template, max_length=300)
        self.prefixes = discord.ui.TextInput(label="Не читать сообщения с префиксами", default=" ".join(gs.ignore_prefixes), required=False, max_length=100)
        for item in (self.max_length, self.volumes, self.speed, self.template, self.prefixes):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        gs = self.bot.db.guild(self.guild.id)
        try:
            gs.max_length = max(0, int(self.max_length.value))
            vols = self.volumes.value.replace("%", " ").split()
            gs.tts_volume = max(0, min(400, int(vols[0])))
            if len(vols) > 1:
                gs.sound_volume = max(0, min(400, int(vols[1])))
            gs.default_speed = clamp_speed(float(self.speed.value.replace(",", ".")))
        except (ValueError, IndexError):
            await interaction.response.send_message("Не получилось разобрать числа 🤔", ephemeral=True)
            return
        if "{message}" not in self.template.value:
            await interaction.response.send_message("В шаблоне должен быть `{message}`", ephemeral=True)
            return
        gs.template = self.template.value
        gs.ignore_prefixes = self.prefixes.value.split()
        self.bot.db.save_guild(self.guild.id, gs)
        self.panel._build()
        await interaction.response.edit_message(embed=admin_embed(self.bot, self.guild), view=self.panel)


class AdminPanel(_OwnedView):
    def __init__(self, bot: "PapichBot", user: discord.abc.User, guild: discord.Guild) -> None:
        super().__init__(bot, user.id, guild)
        self._build()

    def _build(self) -> None:
        self.clear_items()
        gs = self.bot.db.guild(self.guild.id)

        text_select = discord.ui.ChannelSelect(
            placeholder="💬 Текстовые каналы для чтения",
            channel_types=[discord.ChannelType.text, discord.ChannelType.news, discord.ChannelType.voice],
            min_values=0,
            max_values=25,
            row=0,
            default_values=[ch for ch in map(self.guild.get_channel, gs.text_channel_ids) if ch][:25],
        )
        text_select.callback = self._on_text_channels
        self.add_item(text_select)

        vc = self.bot.configured_voice_channel(self.guild, gs)
        voice_select = discord.ui.ChannelSelect(
            placeholder="🔊 Голосовой канал (пусто = канал автора)",
            channel_types=[discord.ChannelType.voice, discord.ChannelType.stage_voice],
            min_values=0,
            max_values=1,
            row=1,
            default_values=[vc] if vc else [],
        )
        voice_select.callback = self._on_voice_channel
        self.add_item(voice_select)

        for i, (attr, label) in enumerate(TOGGLES):
            on = getattr(gs, attr)
            b = discord.ui.Button(
                label=label,
                style=discord.ButtonStyle.success if on else discord.ButtonStyle.secondary,
                emoji="✅" if on else "✖️",
                row=2 + i // 5,
            )
            b.callback = self._toggle_cb(attr)
            self.add_item(b)
        numbers = discord.ui.Button(label="Лимиты, громкость, шаблон…", emoji="⚙️", style=discord.ButtonStyle.primary, row=3)
        numbers.callback = self._on_numbers
        self.add_item(numbers)

        lang = gs.language or self.bot.cfg.default_language
        lang_select = discord.ui.Select(placeholder="🌐 Язык по умолчанию", row=4, options=[
            discord.SelectOption(label=name, value=code, default=code == lang)
            for code, name in list(self.bot.tts.languages().items())[:25]
        ] or [discord.SelectOption(label="—", value="-")])
        lang_select.callback = self._on_lang
        self.add_item(lang_select)

    async def _refresh(self, interaction: discord.Interaction) -> None:
        self._build()
        await interaction.response.edit_message(embed=admin_embed(self.bot, self.guild), view=self)

    async def _on_text_channels(self, interaction: discord.Interaction) -> None:
        gs = self.bot.db.guild(self.guild.id)
        gs.text_channel_ids = [int(v) for v in (interaction.data or {}).get("values", [])]  # type: ignore[union-attr]
        self.bot.db.save_guild(self.guild.id, gs)
        await self._refresh(interaction)

    async def _on_voice_channel(self, interaction: discord.Interaction) -> None:
        gs = self.bot.db.guild(self.guild.id)
        values = (interaction.data or {}).get("values", [])  # type: ignore[union-attr]
        gs.voice_channel_id = int(values[0]) if values else None
        self.bot.db.save_guild(self.guild.id, gs)
        await self._refresh(interaction)
        await self.bot.join_configured(self.guild)

    def _toggle_cb(self, attr: str):
        async def cb(interaction: discord.Interaction) -> None:
            gs = self.bot.db.guild(self.guild.id)
            setattr(gs, attr, not getattr(gs, attr))
            self.bot.db.save_guild(self.guild.id, gs)
            await self._refresh(interaction)
            if attr in ("stay_connected", "enabled"):
                await self.bot.join_configured(self.guild)

        return cb

    async def _on_numbers(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(NumbersModal(self.bot, self.guild, self))

    async def _on_lang(self, interaction: discord.Interaction) -> None:
        value = (interaction.data or {}).get("values", ["-"])[0]  # type: ignore[union-attr]
        if value in LANGUAGES:
            gs = self.bot.db.guild(self.guild.id)
            gs.language = value
            self.bot.db.save_guild(self.guild.id, gs)
        await self._refresh(interaction)
