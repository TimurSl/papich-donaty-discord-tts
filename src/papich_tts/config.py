"""Global (host-level) configuration.

Loaded from a TOML file (``--config`` / ``PAPICH_TTS_CONFIG``) and environment
variables. Secrets should come from the environment or from files, never from
the TOML file that may end up in the Nix store.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_PIPER_VOICES = [
    "ru_RU-irina-medium",
    "ru_RU-denis-medium",
    "ru_RU-dmitri-medium",
    "ru_RU-ruslan-medium",
]


@dataclass
class PollyConfig:
    enabled: bool = True
    # auto: AWS if credentials are present, otherwise the StreamElements proxy
    backend: str = "auto"  # auto | aws | streamelements
    region: str = "eu-central-1"
    streamelements_url: str = "https://api.streamelements.com/kappa/v2/speech"
    streamelements_token: str | None = None


@dataclass
class SileroConfig:
    enabled: bool = True
    model: str = "v4_ru"
    url: str = "https://models.silero.ai/models/tts/ru/{model}.pt"
    device: str = "cpu"
    threads: int = 4
    sample_rate: int = 48000


@dataclass
class PiperConfig:
    enabled: bool = True
    base_url: str = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
    voices: list[str] = field(default_factory=lambda: list(DEFAULT_PIPER_VOICES))
    binary: str = "piper"


@dataclass
class EdgeConfig:
    enabled: bool = True
    # Also offer every voice the Edge service lists (hundreds), not just the curated ones.
    all_voices: bool = True


@dataclass
class EspeakConfig:
    enabled: bool = True
    binary: str = "espeak-ng"


@dataclass
class GoogleCloudConfig:
    enabled: bool = True
    api_key: str | None = None
    url: str = "https://texttospeech.googleapis.com/v1/text:synthesize"


@dataclass
class GttsConfig:
    enabled: bool = True
    tld: str = "com"


@dataclass
class YandexConfig:
    enabled: bool = True
    api_key: str | None = None
    folder_id: str | None = None
    url: str = "https://tts.api.cloud.yandex.net/speech/v1/tts:synthesize"


@dataclass
class Config:
    token: str | None = None
    data_dir: Path = Path("./data")
    default_language: str = "ru"
    #: global default voice (used when the language matches)
    default_voice: str = "polly:Maxim"
    #: preferred default voice per language
    default_voices: dict[str, str] = field(
        default_factory=lambda: {
            "ru": "polly:Maxim",
            "uk": "edge:uk-UA-OstapNeural",
            "en": "polly:Brian",
            "de": "polly:Hans",
        }
    )
    #: tried in order when the chosen voice fails or does not speak the language
    fallback_voices: list[str] = field(
        default_factory=lambda: [
            "edge:ru-RU-DmitryNeural",
            "piper:ru_RU-irina-medium",
            "gtts:translate",
            "espeak:m1",
        ]
    )
    # Download all configured models at startup (instead of on first use).
    preload_models: bool = True
    max_queue: int = 25
    # Sync slash commands to this guild only (instant) instead of globally.
    dev_guild_id: int | None = None
    log_level: str = "INFO"
    ffmpeg: str = "ffmpeg"
    opus_library: str | None = None
    polly: PollyConfig = field(default_factory=PollyConfig)
    silero: SileroConfig = field(default_factory=SileroConfig)
    piper: PiperConfig = field(default_factory=PiperConfig)
    edge: EdgeConfig = field(default_factory=EdgeConfig)
    gtts: GttsConfig = field(default_factory=GttsConfig)
    yandex: YandexConfig = field(default_factory=YandexConfig)
    espeak: EspeakConfig = field(default_factory=EspeakConfig)
    google: GoogleCloudConfig = field(default_factory=GoogleCloudConfig)

    @property
    def models_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def sounds_dir(self) -> Path:
        return self.data_dir / "sounds"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "papich_tts.sqlite3"


def _apply(obj: Any, values: dict[str, Any]) -> None:
    for key, value in values.items():
        key = key.replace("-", "_")
        if not hasattr(obj, key):
            raise ValueError(f"unknown config key: {key}")
        current = getattr(obj, key)
        if hasattr(current, "__dataclass_fields__") and isinstance(value, dict) and not isinstance(current, dict):
            _apply(current, value)
        elif isinstance(current, Path) or key == "data_dir":
            setattr(obj, key, Path(value))
        else:
            setattr(obj, key, value)


def _read_secret(env: str) -> str | None:
    """Read ``ENV`` or the file named by ``ENV_FILE``; also systemd credentials."""
    value = os.environ.get(env)
    if value:
        return value.strip()
    path = os.environ.get(f"{env}_FILE")
    if not path:
        cred_dir = os.environ.get("CREDENTIALS_DIRECTORY")
        if cred_dir:
            candidate = Path(cred_dir) / env.lower().replace("_", "-")
            if candidate.exists():
                path = str(candidate)
    if path:
        return Path(path).read_text().strip()
    return None


def load_config(path: str | os.PathLike[str] | None = None) -> Config:
    cfg = Config()
    path = path or os.environ.get("PAPICH_TTS_CONFIG")
    if path:
        with open(path, "rb") as fh:
            _apply(cfg, tomllib.load(fh))

    if os.environ.get("PAPICH_TTS_DATA_DIR"):
        cfg.data_dir = Path(os.environ["PAPICH_TTS_DATA_DIR"])
    elif os.environ.get("STATE_DIRECTORY"):  # systemd StateDirectory=
        cfg.data_dir = Path(os.environ["STATE_DIRECTORY"].split(":")[0])

    cfg.token = _read_secret("DISCORD_TOKEN") or cfg.token
    cfg.polly.streamelements_token = (
        _read_secret("STREAMELEMENTS_TOKEN") or cfg.polly.streamelements_token
    )
    cfg.yandex.api_key = _read_secret("YANDEX_API_KEY") or cfg.yandex.api_key
    cfg.google.api_key = _read_secret("GOOGLE_TTS_API_KEY") or cfg.google.api_key
    cfg.yandex.folder_id = os.environ.get("YANDEX_FOLDER_ID") or cfg.yandex.folder_id
    cfg.opus_library = os.environ.get("OPUS_LIBRARY") or cfg.opus_library
    cfg.ffmpeg = os.environ.get("FFMPEG_BINARY") or cfg.ffmpeg
    cfg.piper.binary = os.environ.get("PIPER_BINARY") or cfg.piper.binary
    cfg.espeak.binary = os.environ.get("ESPEAK_BINARY") or cfg.espeak.binary
    if os.environ.get("PAPICH_TTS_LOG_LEVEL"):
        cfg.log_level = os.environ["PAPICH_TTS_LOG_LEVEL"]
    if cfg.dev_guild_id is None and os.environ.get("PAPICH_TTS_DEV_GUILD"):
        cfg.dev_guild_id = int(os.environ["PAPICH_TTS_DEV_GUILD"])
    return cfg
