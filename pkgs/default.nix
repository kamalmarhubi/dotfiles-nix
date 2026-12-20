# Custom packages overlay module
{
  config,
  lib,
  ...
}: {
  options.mine.packages = lib.mkOption {
    type = lib.types.attrsOf lib.types.path;
    default = {};
    description = "Package paths to call with callPackage and expose under pkgs.mine.";
  };

  config = {
    mine.packages.jj-hunk = ./jj-hunk;
    mine.packages.pi-roam = ./pi-roam;
    nixpkgs.overlays = [
      (final: prev: {
        mine = lib.mapAttrs (_: path: final.callPackage path {}) config.mine.packages;
      })
    ];
  };
}
