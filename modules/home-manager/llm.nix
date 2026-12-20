{
  config,
  dotfilesNixDir,
  lib,
  pkgs,
  ...
}: {
  home.packages =
    (with pkgs; [
      unstable.codex
      # zig and e2fsprogs for https://github.com/earendil-works/gondolin
      e2fsprogs
      zig
      brewCasks.voiceink
      terminal-notifier # for herdr system notifications
    ])
    ++ (with pkgs.llm-agents; [
      amp
      chainlink
      claude-code
      claude-agent-acp
      herdr
      mcporter
      opencode
      pi
      tuicr
    ])
    ++ lib.optional (pkgs.stdenv.hostPlatform.system == "aarch64-darwin") pkgs.mine.pi-roam;

  unfree.allowedPackages =
    [pkgs.llm-agents.claude-code]
    ++ lib.optional (pkgs.stdenv.hostPlatform.system == "aarch64-darwin") pkgs.mine.pi-roam;

  xdg.dataFile."skills".source = config.lib.file.mkOutOfStoreSymlink "${config.home.profileDirectory}/share/skills";

  xdg.configFile."amp/settings.json".source = config.lib.file.mkOutOfStoreSymlink "${dotfilesNixDir}/files/amp/settings.json";
  xdg.configFile."herdr/config.toml".source = config.lib.file.mkOutOfStoreSymlink "${dotfilesNixDir}/files/herdr/config.toml";
}
