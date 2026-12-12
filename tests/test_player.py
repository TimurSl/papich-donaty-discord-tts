"""Runs the guild player against a fake voice client (real ffmpeg decoding)."""

import asyncio
import shutil
import threading
from unittest.mock import MagicMock

import discord
import pytest

from papich_tts.bot import PapichBot
from papich_tts.config import Config
from papich_tts.engines import SynthResult
from papich_tts.player import Job
from papich_tts.sounds import builtin_path


class FakeVC:
    def __init__(self):
        self.played = []
        self._playing = False
        self.channel = MagicMock(id=10)

    def is_connected(self):
        return True

    def is_playing(self):
        return self._playing

    def is_paused(self):
        return False

    def stop(self):
        self._playing = False

    def play(self, source, after):
        self._playing = True

        def run():
            frames = 0
            while self._playing and source.read():
                frames += 1
            source.cleanup()
            self.played.append(frames)
            self._playing = False
            after(None)

        threading.Thread(target=run, daemon=True).start()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg missing")
def test_sound_then_tts(tmp_path, monkeypatch):
    cfg = Config(data_dir=tmp_path)
    cfg.polly.backend = "streamelements"
    bot = PapichBot(cfg)
    vc = FakeVC()
    channel = MagicMock(spec=discord.VoiceChannel)
    channel.id = 10
    guild = MagicMock()
    guild.get_channel.return_value = channel
    guild.voice_client = vc
    monkeypatch.setattr(PapichBot, "get_guild", lambda self, gid: guild)

    tts_file = tmp_path / "cache" / "speech.wav"
    tts_file.parent.mkdir(parents=True)
    shutil.copy(builtin_path(tmp_path, "blip"), tts_file)

    async def fake_synth(text, voices, speed, lang):
        assert lang == "ru" and speed == 1.0
        return SynthResult(tts_file, bot.tts.find_voice("polly:Maxim"), 1.0)

    monkeypatch.setattr(bot.tts, "synthesize", fake_synth)

    async def run():
        player = bot.player(1)

        async def connect(ch):
            return vc

        monkeypatch.setattr(player, "connect", connect)
        sound = builtin_path(tmp_path, "coin")
        assert player.enqueue(Job("привет", [None], 1.0, "ru", 10, 5, sound=sound))
        # sound-only job (sound preview): no synthesis at all
        assert player.enqueue(Job("", [None], 1.0, "ru", 10, 5, sound=builtin_path(tmp_path, "blip")))
        for _ in range(200):
            await asyncio.sleep(0.05)
            if len(vc.played) == 3:
                break
        player.stop()

    asyncio.run(run())
    # coin is 1.6 s (= 80 x 20 ms frames), blip 0.5 s (25 frames)
    assert len(vc.played) == 3
    assert vc.played[0] >= 79 and 24 <= vc.played[1] <= 27 and 24 <= vc.played[2] <= 27
    assert not tts_file.exists()  # temp speech file removed after playback


def test_fallback_notice_once(tmp_path):
    from unittest.mock import AsyncMock

    cfg = Config(data_dir=tmp_path)
    cfg.polly.backend = "streamelements"
    cfg.edge.all_voices = False
    bot = PapichBot(cfg)
    channel = MagicMock(spec=discord.VoiceChannel)
    channel.send = AsyncMock()
    result = SynthResult(
        tmp_path / "x.mp3",
        bot.tts.find_voice("edge:ru-RU-DmitryNeural"),
        1.0,
        ("polly:Maxim: RuntimeError('StreamElements TTS: HTTP 401, STREAMELEMENTS_TOKEN is not set')",),
    )

    async def run():
        player = bot.player(1)
        await player._notice_fallback(channel, result)
        await player._notice_fallback(channel, result)  # rate-limited

    asyncio.run(run())
    channel.send.assert_called_once()
    text = channel.send.call_args.args[0]
    assert "Максим" in text and "Дмитрий" in text and "401" in text
