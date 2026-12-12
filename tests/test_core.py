import asyncio
import random
import shutil
import subprocess
import wave
from pathlib import Path

import pytest

from papich_tts.config import Config, load_config
from papich_tts.db import Database, GuildSettings, UserSettings
from papich_tts.engines import TTSManager
from papich_tts.engines.base import split_text
from papich_tts.engines.piper import voice_url
from papich_tts.player import atempo_filter
from papich_tts.sounds import BUILTINS, NONE, RANDOM, builtin_path, pick_sound, sound_pool
from papich_tts.text import clean_name, clean_text, render_template, transliterate_latin


def make_cfg(tmp_path: Path) -> Config:
    cfg = Config(data_dir=tmp_path)
    cfg.polly.backend = "streamelements"
    cfg.edge.all_voices = False
    return cfg


# -- text -----------------------------------------------------------------
def test_clean_text_basic():
    assert clean_text("привет https://example.com/x?y=1 как дела") == "привет ссылка как дела"
    assert clean_text("**жирный** _курсив_ ~~зачёркнутый~~") == "жирный курсив зачёркнутый"
    assert clean_text("смотри <:pepe:123456> 😂😂") == "смотри"
    assert clean_text("||секрет|| тут") == "спойлер тут"
    assert clean_text("```py\nprint(1)\n```") == "код"
    assert clean_text("аааааааааааааааааааа") == "а" * 10


def test_clean_text_length_limit_and_unlimited():
    long = "слово " * 1000
    assert len(clean_text(long, max_length=50)) <= 51
    assert clean_text(long, max_length=0) == long.strip()


def test_names_and_template():
    assert clean_name("xX_Papich_Xx 🔥") == "xX Papich Xx"
    assert clean_name("🔥🔥") == "Аноним"
    assert render_template("{user}: {message}", user="Тимур", message="привет") == "Тимур: привет"
    assert render_template("{broken", user="a", message="b") == "a: b"


def test_transliterate():
    assert transliterate_latin("privet Shrek") == "привет Шрек"


def test_split_text():
    text = "Первое предложение. " * 100
    chunks = split_text(text, 120)
    assert all(len(c) <= 120 for c in chunks)
    assert " ".join(chunks).split() == text.split()
    assert split_text("x" * 300, 100) == ["x" * 100] * 3


def test_atempo():
    assert atempo_filter(1.5) == "atempo=1.500"
    assert atempo_filter(3.0) == "atempo=2.0,atempo=1.500"
    assert atempo_filter(0.3) == "atempo=0.5,atempo=0.600"


def test_piper_url():
    assert voice_url("https://hf/x/resolve/main", "ru_RU-irina-medium") == (
        "https://hf/x/resolve/main/ru/ru_RU/irina/medium/ru_RU-irina-medium.onnx"
    )


# -- db ---------------------------------------------------------------------
def test_db_roundtrip(tmp_path):
    db = Database(tmp_path / "x.sqlite3")
    gs = db.guild(1)
    assert gs == GuildSettings()
    gs.text_channel_ids.append(42)
    gs.max_length = 0
    db.save_guild(1, gs)
    us = UserSettings(voice="polly:Maxim", speed=1.5, language="uk", sounds={"1": "bell"})
    db.save_user(7, us)
    db.add_sound(1, "Airhorn", "/x/airhorn.ogg")
    db.close()

    db = Database(tmp_path / "x.sqlite3")
    assert db.guild(1).text_channel_ids == [42]
    assert db.guild(1).max_length == 0
    assert db.user(7) == us
    assert [s.name for s in db.sounds(1)] == ["Airhorn"]
    assert db.remove_sound(1, "airhorn").name == "Airhorn"
    assert db.sounds(1) == []


def test_db_ignores_unknown_fields(tmp_path):
    db = Database(tmp_path / "x.sqlite3")
    with db._conn:
        db._conn.execute("INSERT INTO user_settings VALUES (1, '{\"voice\": \"a:b\", \"old\": 1}')")
    assert db.user(1).voice == "a:b"


# -- sounds -----------------------------------------------------------------
def test_builtin_sounds_and_pick(tmp_path):
    for name in BUILTINS:
        p = builtin_path(tmp_path, name)
        with wave.open(str(p)) as w:
            assert w.getframerate() == 48000 and w.getnframes() > 1000
    up = tmp_path / "horn.ogg"
    up.write_bytes(b"x")
    pool = sound_pool(tmp_path, [("horn", str(up))], include_builtin=False)
    assert [s.name for s in pool] == ["horn"]
    pool = sound_pool(tmp_path, [("horn", str(up))], include_builtin=True)
    assert len(pool) == 1 + len(BUILTINS)
    # nothing uploaded -> built-ins even if disabled
    assert len(sound_pool(tmp_path, [], include_builtin=False)) == len(BUILTINS)

    rng = random.Random(1)
    assert pick_sound(pool, NONE) is None
    assert pick_sound(pool, "HORN").name == "horn"
    picks = {pick_sound(pool, RANDOM, rng).name for _ in range(200)}
    assert len(picks) > 3
    assert pick_sound(pool, "deleted-sound", rng) is not None  # falls back to random


# -- engines ----------------------------------------------------------------
def test_voice_resolution(tmp_path):
    m = TTSManager(make_cfg(tmp_path))
    assert m.find_voice("polly:Maxim").name == "Максим"
    assert m.find_voice("polly:maxim").id == "Maxim"
    assert m.find_voice("nope:x") is None
    ru = m.candidates([None], "ru")
    assert ru[0].key == "polly:Maxim"
    # Maxim does not speak English: skipped for an English user
    en = m.candidates(["polly:Maxim"], "en")
    assert all(v.supports("en") for v in en)
    assert en[0].key == "polly:Brian"
    assert "ru" in m.languages() and "en" in m.languages()


@pytest.mark.skipif(shutil.which("espeak-ng") is None, reason="espeak-ng not installed")
def test_espeak_synthesis(tmp_path):
    cfg = make_cfg(tmp_path)
    m = TTSManager(cfg)
    res = asyncio.run(m.synthesize("Привет, это донат!", ["espeak:m3"], 1.3, "ru"))
    assert res.voice.key == "espeak:m3"
    assert res.playback_speed == 1.0  # native speed
    with wave.open(str(res.path)) as w:
        assert w.getnframes() > 1000


def test_fallback_when_voice_fails(tmp_path, monkeypatch):
    cfg = make_cfg(tmp_path)
    m = TTSManager(cfg)

    async def boom(*a, **k):
        raise RuntimeError("offline")

    async def ok(text, voice, speed, lang, out_dir):
        p = out_dir / "ok.wav"
        out_dir.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"RIFF")
        return p

    monkeypatch.setattr(m.engines["polly"], "synthesize", boom)
    monkeypatch.setattr(m.engines["edge"], "synthesize", ok)
    res = asyncio.run(m.synthesize("тест", ["polly:Maxim"], 1.5, "ru"))
    assert res.voice.key == "edge:ru-RU-DmitryNeural"
    assert res.playback_speed == 1.0
    assert len(res.failed) == 1 and res.failed[0].startswith("polly:Maxim: ")


def test_streamelements_token_normalized():
    from papich_tts.engines.polly import normalize_token

    assert normalize_token(None) is None
    assert normalize_token("  ") is None
    assert normalize_token("eyJ.abc") == "eyJ.abc"
    assert normalize_token(' "Bearer eyJ.abc" ') == "eyJ.abc"
    assert normalize_token("STREAMELEMENTS_TOKEN='eyJ.abc'") == "eyJ.abc"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_ffmpeg_reads_builtin(tmp_path):
    p = builtin_path(tmp_path, "coin")
    out = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(p), "-filter:a", atempo_filter(1.7), "-f", "s16le", "-"],
        capture_output=True, check=True,
    )
    assert len(out.stdout) > 10000


def test_config_file_and_env(tmp_path, monkeypatch):
    conf = tmp_path / "c.toml"
    conf.write_text(
        'default_language = "uk"\n'
        '[default_voices]\nuk = "edge:uk-UA-PolinaNeural"\n'
        '[piper]\nvoices = ["ru_RU-denis-medium"]\n'
        '[polly]\nbackend = "streamelements"\n'
    )
    monkeypatch.setenv("DISCORD_TOKEN", "abc")
    monkeypatch.setenv("PAPICH_TTS_DATA_DIR", str(tmp_path / "d"))
    token_file = tmp_path / "y"
    token_file.write_text("ykey\n")
    monkeypatch.setenv("YANDEX_API_KEY_FILE", str(token_file))
    cfg = load_config(conf)
    assert cfg.token == "abc"
    assert cfg.default_language == "uk"
    assert cfg.default_voices == {"uk": "edge:uk-UA-PolinaNeural"}
    assert cfg.piper.voices == ["ru_RU-denis-medium"]
    assert cfg.yandex.api_key == "ykey"
    assert cfg.data_dir == tmp_path / "d"
