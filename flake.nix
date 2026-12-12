{
  description = "Papich TTS — Discord bot that reads chat like a streamer donation TTS (Бот Максим & co)";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
      ];
      forAll = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      packages = forAll (pkgs: rec {
        papich-tts = pkgs.callPackage ./nix/package.nix { };
        # Without PyTorch/Silero: much smaller closure.
        papich-tts-lite = pkgs.callPackage ./nix/package.nix { withSilero = false; };
        default = papich-tts;
      });

      overlays.default = final: prev: {
        papich-tts = final.callPackage ./nix/package.nix { };
      };

      nixosModules.default = import ./nix/module.nix self;
      nixosModules.papich-tts = self.nixosModules.default;

      devShells = forAll (pkgs: {
        default = pkgs.mkShell {
          inputsFrom = [ self.packages.${pkgs.stdenv.hostPlatform.system}.papich-tts-lite ];
          packages = [
            pkgs.ffmpeg-headless
            pkgs.espeak-ng
          ];
        };
      });

      checks = forAll (pkgs: {
        package = self.packages.${pkgs.stdenv.hostPlatform.system}.papich-tts-lite;
      });
    };
}
