{
  lib,
  python3,
  fetchurl,
  rustPlatform,
  ffmpeg-headless,
  libopus,
  espeak-ng,
  piper-tts,
  # Optional engines. Silero pulls in PyTorch (large closure).
  withSilero ? true,
  withPiper ? true,
  withEspeak ? true,
  withPolly ? true,
}:

let
  python = python3.override {
    self = python;
    packageOverrides = final: prev: {
      # DAVE (Discord audio/video end-to-end encryption), required for voice by discord.py >= 2.7.
      # Keep this on 0.1.x: since davey 0.2.0, process_commit()/process_welcome() no longer
      # install keys (prepare_transition()/execute_transition() must be called), which
      # discord.py 2.7.1 does not do. With 0.2.x the bot "plays" audio nobody can decrypt.
      davey = final.buildPythonPackage rec {
        pname = "davey";
        version = "0.1.7";
        pyproject = true;
        src = fetchurl {
          url = "https://files.pythonhosted.org/packages/source/d/davey/davey-${version}.tar.gz";
          hash = "sha256-Daxoxrqhy/0QSLh1JtKckYT+t9gXX13CQd80jEMHqMA=";
        };
        # Cargo.lock copied from the sdist: every crate is pinned by its checksum.
        cargoDeps = rustPlatform.importCargoLock { lockFile = ./davey-Cargo.lock; };
        nativeBuildInputs = [
          rustPlatform.cargoSetupHook
          rustPlatform.maturinBuildHook
        ];
        pythonImportsCheck = [ "davey" ];
        meta.license = lib.licenses.mit;
      };

      discordpy = (prev.discordpy.override { ffmpeg = ffmpeg-headless; }).overridePythonAttrs (old: rec {
        version = "2.7.1";
        src = fetchurl {
          url = "https://files.pythonhosted.org/packages/source/d/discord.py/discord_py-${version}.tar.gz";
          hash = "sha256-JNXmpFU1FS5LmBSKnda1UNJdwsn7QbbWcDGUEWQSSdo=";
        };
        dependencies = old.dependencies ++ [ final.davey ];
        meta = old.meta // { changelog = null; };
      });
    };
  };

  piper = piper-tts.override {
    withAlignment = false;
    withHTTP = false;
    withJapanese = false;
    withTrain = false;
  };

  runtimeBins = [ ffmpeg-headless ] ++ lib.optional withEspeak espeak-ng ++ lib.optional withPiper piper;
in
python.pkgs.buildPythonApplication {
  pname = "papich-tts";
  version = "0.1.0";
  pyproject = true;

  src = lib.fileset.toSource {
    root = ../.;
    fileset = lib.fileset.unions [
      ../pyproject.toml
      ../README.md
      ../src
      ../tests
    ];
  };

  build-system = [ python.pkgs.setuptools ];

  dependencies =
    with python.pkgs;
    [
      discordpy
      pynacl
      aiohttp
      edge-tts
      gtts
    ]
    ++ lib.optional withPolly boto3
    ++ lib.optionals withSilero [
      torch
      numpy
    ];

  pythonRelaxDeps = true;

  nativeCheckInputs = [ python.pkgs.pytestCheckHook ] ++ runtimeBins;

  makeWrapperArgs = [
    "--prefix"
    "PATH"
    ":"
    (lib.makeBinPath runtimeBins)
    "--set-default"
    "OPUS_LIBRARY"
    "${libopus}/lib/libopus.so.0"
    "--set-default"
    "FFMPEG_BINARY"
    (lib.getExe ffmpeg-headless)
  ];

  pythonImportsCheck = [ "papich_tts.bot" ];

  passthru = { inherit python; };

  meta = {
    description = "Discord bot that reads chat aloud like a streamer donation TTS";
    license = lib.licenses.mit;
    mainProgram = "papich-tts";
    platforms = lib.platforms.linux;
  };
}
