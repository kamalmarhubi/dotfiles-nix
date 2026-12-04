{
  config,
  dotfilesNixDir,
  pkgs,
  ...
}: let
  emacs =
    if pkgs.stdenv.hostPlatform.isDarwin
    then pkgs.emacs-macport
    else pkgs.emacs;
in {
  home.packages = [
    ((pkgs.emacsPackagesFor emacs).emacsWithPackages (epkgs: [
      epkgs.treesit-grammars.with-all-grammars
    ]))
  ];
  xdg.configFile."emacs".source = config.lib.file.mkOutOfStoreSymlink "${dotfilesNixDir}/files/emacs";
}
