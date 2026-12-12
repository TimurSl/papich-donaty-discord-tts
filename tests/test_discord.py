"""Builds the bot (without connecting) and validates the slash command payloads."""

import asyncio

import discord
import pytest

from papich_tts.bot import PapichBot
from papich_tts.config import Config


@pytest.fixture
def bot(tmp_path):
    cfg = Config(data_dir=tmp_path)
    cfg.polly.backend = "streamelements"
    cfg.preload_models = False
    return PapichBot(cfg)


def test_command_tree(bot):
    async def run():
        from papich_tts.commands import AdminCommands, UserCommands

        await bot.add_cog(UserCommands(bot))
        await bot.add_cog(AdminCommands(bot))
        payload = [c.to_dict(bot.tree) for c in bot.tree.get_commands()]
        names = {c["name"]: c for c in payload}
        assert set(names) == {"tts", "ttsadmin"}
        assert names["ttsadmin"]["default_member_permissions"] in (32, "32")
        subs = {o["name"] for o in names["tts"]["options"]}
        assert {"panel", "voice", "language", "speed", "sound", "say", "preview"} <= subs
        admin_subs = {o["name"]: o for o in names["ttsadmin"]["options"]}
        assert {"panel", "set", "sound-add", "sound-remove", "voice-channel"} <= set(admin_subs)
        max_len = next(o for o in admin_subs["set"]["options"] if o["name"] == "max_length")
        assert max_len.get("min_value") == 0 and "max_value" not in max_len
        assert len(admin_subs["set"]["options"]) <= 25
        await bot.close()

    asyncio.run(run())


def test_speech_building(bot):
    gs = bot.db.guild(1)
    user = discord.Object(id=5)
    user.name = "papich_fan"  # type: ignore[attr-defined]
    user.display_name = "Папич_Фан"  # type: ignore[attr-defined]
    assert bot.build_speech(user, "привет **всем** https://x.y", gs) == "Папич Фан: привет всем ссылка"
    assert bot.build_speech(user, "😂😂😂", gs) is None
    gs.max_length = 0
    long = "а " * 3000
    assert bot.build_speech(user, long, gs).endswith("а")


def test_effective_user_settings(bot):
    assert bot.user_language(1, 5) == "ru"
    gs = bot.db.guild(1)
    gs.language = "uk"
    gs.default_speed = 1.2
    assert bot.user_language(1, 5) == "uk"
    assert bot.user_speed(1, 5) == 1.2
    us = bot.db.user(5)
    us.language, us.speed = "en", 2.0
    assert bot.user_language(1, 5) == "en"
    assert bot.user_speed(1, 5) == 2.0
    us.sounds["1"] = "none"
    assert bot.user_sound(1, 5) is None
    us.sounds["1"] = "bell"
    assert bot.user_sound(1, 5).name == "bell"
    gs.sound_enabled = False
    assert bot.user_sound(1, 5) is None
