from __future__ import annotations

import argparse
import asyncio
import ctypes.util
import logging
import shutil
import sys

import discord

from . import __version__
from .config import Config, load_config


def load_opus(cfg: Config) -> None:
    if discord.opus.is_loaded():
        return
    candidates = [cfg.opus_library, ctypes.util.find_library("opus"), "libopus.so.0", "libopus.so"]
    for name in candidates:
        if not name:
            continue
        try:
            discord.opus.load_opus(name)
            logging.info("Loaded opus from %s", name)
            return
        except OSError:
            continue
    logging.warning("libopus not found — voice playback will not work (set OPUS_LIBRARY)")


def clean_cache(cfg: Config) -> None:
    if cfg.cache_dir.exists():
        shutil.rmtree(cfg.cache_dir, ignore_errors=True)
    cfg.cache_dir.mkdir(parents=True, exist_ok=True)


async def download_only(cfg: Config) -> None:
    from .engines import TTSManager

    tts = TTSManager(cfg)
    await tts.prepare()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="papich-tts", description=__doc__)
    parser.add_argument("-c", "--config", help="path to config.toml (or $PAPICH_TTS_CONFIG)")
    parser.add_argument("--download-models", action="store_true", help="download all models and exit")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    logging.basicConfig(
        level=getattr(logging, cfg.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    logging.getLogger("discord.gateway").setLevel(logging.WARNING)
    cfg.data_dir.mkdir(parents=True, exist_ok=True)

    if args.download_models:
        asyncio.run(download_only(cfg))
        return

    if not cfg.token:
        sys.exit("DISCORD_TOKEN is not set (env DISCORD_TOKEN, DISCORD_TOKEN_FILE or systemd credential)")

    load_opus(cfg)
    clean_cache(cfg)

    from .bot import PapichBot

    bot = PapichBot(cfg)
    bot.run(cfg.token, log_handler=None)


if __name__ == "__main__":
    main()
