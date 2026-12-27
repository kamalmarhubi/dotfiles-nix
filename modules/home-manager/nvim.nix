{
  config,
  dotfilesNixDir,
  pkgs,
  ...
}: {
  home = {
    sessionVariables = {
      EDITOR = "nvim";
    };

    packages = with pkgs; [
      unstable.neovim
      nodejs_26
      tree-sitter
    ];
  };
  xdg.configFile."nvim".source = config.lib.file.mkOutOfStoreSymlink "${dotfilesNixDir}/files/nvim";
  xdg.configFile."lazyvim".source = config.lib.file.mkOutOfStoreSymlink "${dotfilesNixDir}/files/lazyvim";
}
