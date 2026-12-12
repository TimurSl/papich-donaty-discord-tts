# Papich TTS — донаты с озвучкой для Discord

A Discord bot that reads chat messages aloud like a streamer's donation TTS: every
message plays a **donation sound**, then the text is spoken in a voice channel,
for example in the classic **"Бот Максим"** voice.

## Features

- **Engines and voices**
  | engine | voices | needs |
  |---|---|---|
  | `polly`: Amazon Polly | **Максим** (Бот Максим), Татьяна, Brian, plus EN/DE/FR/ES/IT/PL/TR/JA voices | `STREAMELEMENTS_TOKEN` (free, see below) **or** AWS credentials for real Amazon Polly |
  | `silero`: Silero (local) | aidar, baya, kseniya, xenia, eugene | PyTorch; model downloaded automatically |
  | `piper`: Piper (local) | ru_RU irina / denis / dmitri / ruslan (+ any Piper voice) | voices downloaded automatically |
  | `edge`: Microsoft Edge | Дмитрий, Светлана, and every other Edge voice (hundreds, ~100 languages) | nothing |
  | `gtts`: **Google Translate TTS** | the Google Translate voice (normal and slow), any language | nothing |
  | `espeak`: **eSpeak NG** | robot variants (m1, m3, f2, croak, whisper, klatt…), ~100 languages | `espeak-ng` binary |
  | `yandex`: Yandex SpeechKit | Алёна, Филипп, Эрмил, Джейн, Омаж, Захар… | `YANDEX_API_KEY` |
  | `google`: Google Cloud TTS | ru-RU WaveNet A–E, … | `GOOGLE_TTS_API_KEY` |

  If a voice fails (for example the service is down), the bot falls back to the next working voice
  and says so in the chat (at most once every 30 minutes).

### Getting the real "Бот Максим"

Максим is Amazon Polly's `Maxim` voice. No other engine has it; without one of
these the bot uses a fallback voice (Edge «Дмитрий» by default):

- **StreamElements (free):** its speech endpoint answers `401 No API key was found`
  without a token. Log in at <https://streamelements.com/dashboard/account/channels>,
  click **Show secrets** and copy the **JWT Token**. Put `STREAMELEMENTS_TOKEN=<jwt>`
  into the environment file (`environmentFile` in the NixOS module).
- **Amazon Polly:** `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` (and optionally
  `AWS_DEFAULT_REGION`) of an IAM user allowed `polly:SynthesizeSpeech`. Used
  automatically when present.
- **Settings for each user:** voice, **language**, **speed** (×0.3–×3.0),
  donation sound, a name to say instead of the nickname, and whether to read
  their messages at all. Set them in the `/tts panel` (dropdowns and buttons)
  or with slash commands.
- **Donation sounds:** admins manage the server's list of sounds (upload or
  remove). Each user picks a sound, or gets a random one from the list. Five
  synthesized sounds are built in (no copyrighted audio is shipped).
- **Automatic join:**
  - a message in a voice channel's built-in text chat is read in that voice
    channel; the bot joins it on its own;
  - messages from configured text channels are read in the configured voice
    channel, or in the author's current voice channel;
  - the bot can stay in a voice channel permanently, joins the configured
    channel when someone enters it, and leaves when it's alone or idle.
- **Message length limit is configurable, `0` means no limit.**
- Links become "ссылка", code blocks become "код", spoilers become "спойлер".
  Emoji and markdown are stripped, mentions are read as names, and messages
  starting with `!` or `//` are skipped (configurable).
- One queue per server. Speech is synthesized while the previous message or the
  donation sound is still playing.
- **NixOS module** with a hardened systemd service. Models are downloaded
  automatically into `/var/lib/papich-tts`.

## Discord setup

1. Create an application at <https://discord.com/developers/applications> and add a bot.
2. Under **Bot → Privileged Gateway Intents**, enable **Message Content Intent**.
3. Invite it with the scopes `bot applications.commands` and the permissions
   *View Channels, Send Messages, Read Message History, Add Reactions, Connect, Speak*:
   `https://discord.com/oauth2/authorize?client_id=<APP_ID>&scope=bot+applications.commands&permissions=3214400`

## NixOS

```nix
# flake.nix
{
  inputs.papich-tts.url = "github:TimurSl/papich-donaty-discord-tts";

  outputs = { nixpkgs, papich-tts, ... }: {
    nixosConfigurations.myhost = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        papich-tts.nixosModules.default
        {
          services.papich-tts = {
            enable = true;
            discordTokenFile = "/run/secrets/papich-tts-token"; # agenix / sops-nix / plain root-only file
            # environmentFile = "/run/secrets/papich-tts.env"; # AWS_*, YANDEX_API_KEY, GOOGLE_TTS_API_KEY…
            # withSilero = false;                               # skip PyTorch (much smaller closure)
            settings = {
              default_voice = "polly:Maxim";
              piper.voices = [ "ru_RU-irina-medium" "ru_RU-denis-medium" ];
            };
          };
        }
      ];
    };
  };
}
```

The service runs as a `DynamicUser` with state in `/var/lib/papich-tts`
(database, uploaded sounds, models). Piper voices and the Silero model are
downloaded on first start. Logs: `journalctl -u papich-tts -f`.

Other outputs: `packages.<system>.papich-tts` (all engines),
`packages.<system>.papich-tts-lite` (without Silero/PyTorch), `overlays.default`,
`devShells.default`.

## Running without Nix

Needs Python ≥ 3.11, `ffmpeg`, `libopus`, and optionally `espeak-ng`.

```sh
pip install '.[all]'          # or '.[polly,piper]' etc.; the core includes Edge + Google Translate
export DISCORD_TOKEN=...
papich-tts --config config.example.toml
papich-tts --download-models  # optional: download Piper/Silero models up front
```

## Commands

**Everyone (`/tts …`):**

| command | |
|---|---|
| `/tts panel` | settings panel: language, voice, sound, speed, preview |
| `/tts voice [voice]` | choose a voice (autocomplete, every engine) |
| `/tts language [language]` | language of the speech |
| `/tts speed [0.3–3.0]` | speaking speed |
| `/tts sound <sound \| random \| none>` · `/tts sounds` · `/tts sound-preview` | donation sound |
| `/tts voices [language]` | list voices and engines |
| `/tts preview [voice] [text]` · `/tts say <text>` | listen to a voice / say something |
| `/tts nickname [name]` · `/tts reading <on/off>` · `/tts reset` · `/tts settings` | |
| `/tts skip` · `/tts clear` · `/tts join` · `/tts leave` | playback control |

**Admins (`/ttsadmin …`, needs *Manage Server*):**

| command | |
|---|---|
| `/ttsadmin panel` | admin panel: text channels, voice channel, switches, limits/volume/template, default language |
| `/ttsadmin set …` | every option: `max_length` (0 = unlimited), volumes, default speed, template, idle timeout, ignore prefixes, switches |
| `/ttsadmin channel-add / channel-remove` | text channels to read |
| `/ttsadmin voice-channel [channel] [stay]` | voice channel to speak in (empty = author's channel) |
| `/ttsadmin sound-add <name> <file>` · `/ttsadmin sound-remove <name>` | the server's donation sound list (files trimmed to 15 s) |
| `/ttsadmin default-voice` · `/ttsadmin language` · `/ttsadmin role` · `/ttsadmin show` | |

The template supports `{user}`, `{message}`, `{channel}` and `{server}`, for
example `{user} задонатил сто рублей: {message}`.

## Notes

- **Бот Максим without AWS:** the `streamelements` backend uses StreamElements'
  public speech endpoint. If it starts asking for authorization, set
  `STREAMELEMENTS_TOKEN` (your StreamElements JWT), or use real Polly with AWS
  credentials (`polly.backend = "aws"`). When neither works, the bot falls back
  to the configured fallback voices.
- discord.py 2.7 with DAVE (Discord's voice end-to-end encryption) is required
  for voice. The flake builds `davey` from source using the pinned
  `nix/davey-Cargo.lock`.
- Mirrors: `piper.base_url` and `silero.url` can point to a mirror if
  Hugging Face or models.silero.ai are blocked where you host.

## Development

```sh
nix develop            # or a venv with pip install -e '.[test]'
pytest
nix build .#papich-tts-lite   # runs the tests inside the Nix build too
```
