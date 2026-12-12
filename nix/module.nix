self:
{
  config,
  lib,
  pkgs,
  ...
}:

let
  cfg = config.services.papich-tts;
  inherit (lib)
    mkEnableOption
    mkIf
    mkOption
    types
    ;
  toml = pkgs.formats.toml { };
  configFile = toml.generate "papich-tts.toml" cfg.settings;
in
{
  options.services.papich-tts = {
    enable = mkEnableOption "Papich TTS Discord bot";

    package = mkOption {
      type = types.package;
      default = self.packages.${pkgs.stdenv.hostPlatform.system}.papich-tts.override {
        inherit (cfg) withSilero;
      };
      defaultText = lib.literalExpression "papich-tts from the flake";
      description = "The papich-tts package to run.";
    };

    withSilero = mkOption {
      type = types.bool;
      default = true;
      description = "Include the Silero engine (pulls in PyTorch, a large closure).";
    };

    discordTokenFile = mkOption {
      type = types.path;
      example = "/run/secrets/papich-tts-discord-token";
      description = ''
        File containing the Discord bot token. Passed to the service with
        systemd's LoadCredential, so it may be readable by root only
        (works with agenix / sops-nix).
      '';
    };

    environmentFile = mkOption {
      type = types.nullOr types.path;
      default = null;
      example = "/run/secrets/papich-tts.env";
      description = ''
        Optional environment file for further secrets, for example
        `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY` (real Amazon Polly for "Бот Максим"),
        `STREAMELEMENTS_TOKEN` (StreamElements JWT, needed for Polly voices without AWS), `YANDEX_API_KEY`, `YANDEX_FOLDER_ID`, `GOOGLE_TTS_API_KEY`.
      '';
    };

    settings = mkOption {
      type = toml.type;
      default = { };
      example = lib.literalExpression ''
        {
          default_language = "ru";
          default_voice = "polly:Maxim";
          fallback_voices = [ "edge:ru-RU-DmitryNeural" "gtts:translate" "espeak:m1" ];
          piper.voices = [ "ru_RU-irina-medium" "ru_RU-denis-medium" ];
          silero.model = "v4_ru";
          polly.backend = "auto";
        }
      '';
      description = ''
        Bot configuration, written to a TOML file. See `config.example.toml`
        in the repository for all keys. Do not put secrets here — they end up
        in the world-readable Nix store; use `environmentFile` instead.
      '';
    };

    stateDir = mkOption {
      type = types.str;
      default = "papich-tts";
      description = ''
        Directory name under /var/lib for the database, uploaded sounds and the
        automatically downloaded models (Piper voices, Silero).
      '';
    };
  };

  config = mkIf cfg.enable {
    systemd.services.papich-tts = {
      description = "Papich TTS Discord bot";
      wantedBy = [ "multi-user.target" ];
      wants = [ "network-online.target" ];
      after = [ "network-online.target" ];

      environment = {
        PAPICH_TTS_CONFIG = toString configFile;
        HOME = "/var/lib/${cfg.stateDir}";
        # Python / torch caches go into the state directory as well.
        XDG_CACHE_HOME = "/var/lib/${cfg.stateDir}/xdg-cache";
      };

      serviceConfig = {
        ExecStart = lib.getExe cfg.package;
        Restart = "always";
        RestartSec = 10;

        DynamicUser = true;
        StateDirectory = cfg.stateDir;
        WorkingDirectory = "/var/lib/${cfg.stateDir}";
        LoadCredential = [ "discord-token:${cfg.discordTokenFile}" ];
        EnvironmentFile = lib.optional (cfg.environmentFile != null) cfg.environmentFile;

        # Hardening
        CapabilityBoundingSet = "";
        LockPersonality = true;
        NoNewPrivileges = true;
        PrivateDevices = true;
        PrivateTmp = true;
        ProtectClock = true;
        ProtectControlGroups = true;
        ProtectHome = true;
        ProtectHostname = true;
        ProtectKernelLogs = true;
        ProtectKernelModules = true;
        ProtectKernelTunables = true;
        ProtectProc = "invisible";
        ProtectSystem = "strict";
        RestrictAddressFamilies = [
          "AF_INET"
          "AF_INET6"
          "AF_UNIX"
        ];
        RestrictNamespaces = true;
        RestrictRealtime = true;
        RestrictSUIDSGID = true;
        SystemCallArchitectures = "native";
        UMask = "0077";
      };
    };
  };
}
