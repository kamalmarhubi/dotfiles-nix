{
  description = "Kamal pretends to use nix?";

  inputs = {
    # TODO(26.11): Use nixpkgs-26.11, dropping the -darwin suffix.
    # Separate darwin-tested checks were removed: "We are now using the same
    # channel blockers for stable and unstable".
    # https://github.com/NixOS/nixpkgs/commit/eeff447d8eab1bf4668ae5b50db21210158bd8cd
    # New channel name: https://github.com/NixOS/infra/pull/1316/files
    nixpkgs.url = "github:nixos/nixpkgs/nixpkgs-26.05-darwin";
    unstable.url = "github:nixos/nixpkgs/nixpkgs-unstable";
    master.url = "github:nixos/nixpkgs/master";
    llm-agents = {
      url = "github:numtide/llm-agents.nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    fenix = {
      url = "github:nix-community/fenix";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    brew-api = {
      url = "github:BatteredBunny/brew-api";
      flake = false;
    };
    brew-nix = {
      url = "github:BatteredBunny/brew-nix";
      inputs.nixpkgs.follows = "nixpkgs";
      inputs.nix-darwin.follows = "nix-darwin";
      inputs.brew-api.follows = "brew-api";
    };

    nur = {
      url = "github:nix-community/NUR";
      inputs.nixpkgs.follows = "unstable";
    };
    home-manager = {
      # TODO(26.11): Upgrade when release-26.11 is available.
      # https://github.com/nix-community/home-manager/issues/10232
      url = "github:nix-community/home-manager/release-26.05";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    nix-darwin = {
      # TODO(26.11): Upgrade when nix-darwin-26.11 is available.
      url = "github:nix-darwin/nix-darwin/nix-darwin-26.05";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    # Hack because I just need neovim to work.
    nixpkgs-for-neovim.url = "github:nixos/nixpkgs/nixpkgs-24.05-darwin";
    neovim = {
      # Switch this to use upstream neovim flake after 0.9.0 is released?
      # url = "github:neovim/neovim?dir=contrib";
      url = "github:nix-community/neovim-nightly-overlay/ef968b8411938ee11ed8a3a5c5b46cba4bdbe142";
      inputs.nixpkgs.follows = "nixpkgs-for-neovim";
    };
  };

  outputs = {
    nixpkgs,
    unstable,
    master,
    home-manager,
    nix-darwin,
    nur,
    llm-agents,
    brew-nix,
    fenix,
    ...
  } @ inputs: let
    mkOverlayModule = overlay: {
      nixpkgs.overlays = [overlay];
    };
    unstableOverlayModule = mkOverlayModule (
      final: prev: {
        unstable = import unstable {
          system = prev.stdenv.hostPlatform.system;
          config = prev.config;
        };
      }
    );
    masterOverlayModule = mkOverlayModule (
      final: prev: {
        master = import master {
          system = prev.stdenv.hostPlatform.system;
          config = prev.config;
        };
      }
    );
    # Helper to make it easy to replace specific packges from a different
    # nixpkgs; useful for catching unmerged PRs or other branches. The
    # packageInputMap argument is an attrSet like
    #     with inputs; { some-package-name = some-input-name; }
    # which would result in using some-package-name from the referenced input.
    mkPackageReplacementOverlayModule = packageInputMap:
      mkOverlayModule (
        final: prev:
          builtins.foldl'
          (
            acc: packageName: let
              nixpkgsInput = packageInputMap.${packageName};
              pkgs = import nixpkgsInput {
                system = prev.stdenv.hostPlatform.system;
                config = prev.config;
              };
            in
              acc // {${packageName} = pkgs.${packageName};}
          )
          {}
          (builtins.attrNames packageInputMap)
      );
    # A module to use lix instead of CppNix. Adapated from
    #   https://lix.systems/add-to-config/#advanced-change
    # This should not be included in standalone home-manager configs.
    lixModule = {pkgs, ...}: {
      nixpkgs.overlays = [
        (final: prev: {
          inherit
            (final.lixPackageSets.stable)
            nixpkgs-review
            nix-direnv
            nix-eval-jobs
            nix-fast-build
            colmena
            ;
        })
      ];
      nix.package = pkgs.lixPackageSets.stable.lix;
    };
    myPackagesOverlayModule = ./pkgs;

    # Common overlays used by both darwin and standalone home-manager configs
    commonOverlayModules = [
      unstableOverlayModule
      masterOverlayModule
      myPackagesOverlayModule
      (mkOverlayModule brew-nix.overlays.default)
      (mkOverlayModule fenix.overlays.default)
      # Required by herdr, but missing in 26.05.
      # TODO(26.11): Remove this overlay.
      (mkPackageReplacementOverlayModule {
        installAgentSkills = unstable;
      })
      # Need an aarch64 build of terminal-notifier to run on macOS 27.
      # TODO(NixOS/nixpkgs#555789): Delete this overlay and pull terminal-notifier via unstable or master.
      (mkOverlayModule (final: prev: {
        terminal-notifier = final.callPackage (builtins.fetchurl {
          url = "https://raw.githubusercontent.com/NixOS/nixpkgs/d67c6f2090750e686c66054cd74960d1de935561/pkgs/by-name/te/terminal-notifier/package.nix";
          sha256 = "1kb0c48abhag1837pwrqdcrlsrgpqifni8d3gyll9fvd72pp6s3i";
        }) {};
      }))
      # For more up-to-date claude-code{-acp} &c than from nixpkgs.
      # Overlays for llm-agents stuff.
      {
        nixpkgs.overlays = [
          llm-agents.overlays.shared-nixpkgs
        ];
      }
    ];

    # Common modules used by both darwin and standalone home-manager configs
    commonModules =
      commonOverlayModules
      ++ [
        registryConfig
      ];

    systems = [
      "aarch64-darwin"
      "aarch64-linux"
      "x86_64-darwin"
      "x86_64-linux"
    ];
    eachSystem = nixpkgs.lib.genAttrs systems;
    isDarwin = system: builtins.elem system inputs.nixpkgs.lib.platforms.darwin;
    homePrefix = system:
      if isDarwin system
      then "/Users"
      else "/home";

    registryConfig = {
      nix.registry.nixpkgs.flake = inputs.nixpkgs;
      nix.registry.unstable.flake = inputs.unstable;
      nix.registry.master.flake = inputs.master;
    };
    mkDarwinConfig = configurationName: {
      system ? "aarch64-darwin",
      extraModules ? [],
      extraHomeModules ? [],
    }:
      nix-darwin.lib.darwinSystem {
        inherit system;
        modules =
          commonModules
          ++ [
            lixModule
            nur.modules.darwin.default
            home-manager.darwinModules.home-manager
            ./modules/darwin
          ]
          ++ nixpkgs.lib.optional (configurationName != "bootstrap") ./modules/darwin/config-command.nix
          ++ extraModules;
        specialArgs = {inherit inputs system extraHomeModules configurationName;};
      };

    mkHomeConfig = configurationName: {
      username ? "kamal",
      system,
      homeDirectory ? "${homePrefix system}/${username}",
      extraModules ? [],
      ...
    }: let
      pkgs = nixpkgs.legacyPackages.${system};
    in
      home-manager.lib.homeManagerConfiguration {
        inherit pkgs;

        extraSpecialArgs = {inherit inputs system configurationName;};
        modules =
          commonModules
          ++ [
            nur.modules.homeManager.default
            (import ./modules/home-manager {})
            {
              programs.home-manager.enable = true;
              home = {
                inherit username homeDirectory;
              };
            }
          ]
          ++ nixpkgs.lib.optional (configurationName != "bootstrap") ./modules/home-manager/config-command.nix
          ++ extraModules;
      };
  in
    {
      darwinConfigurations = builtins.mapAttrs mkDarwinConfig {
        "bootstrap" = {
          system = builtins.currentSystem;
        };

        "kamal-FL932PQ21V" = {
          system = "aarch64-darwin";
          # Error message is confusing since I don't think I did any of these:
          #   Possible causes include setting up a new Nix installation with an
          #   existing nix-darwin configuration, setting up a new nix-darwin
          #   installation with an existing Nix installation, or manually increasing
          #   your `system.stateVersion` setting.
          extraModules = [
            {ids.gids.nixbld = 30000;} # New default is 350.
          ];
        };
        # Huh? Logging in to the kamal-personal account seems to change the hostname?
        "kamal-personal-FL932PQ21V" = {
          system = "aarch64-darwin";
        };
        "mimolette" = {
          system = "aarch64-darwin";
        };
      };
      homeConfigurations = builtins.mapAttrs mkHomeConfig {
        # For bootstrapping systems that aren't aleady in the homeConfigurations output.
        # NB This reads env vars and so requires --impure.
        "bootstrap" = {
          system = builtins.currentSystem;
          username = builtins.getEnv "USER";
          homeDirectory = builtins.getEnv "HOME";
        };

        "kamal@kx7" = {
          system = "x86_64-linux";
        };
        "kamal@mimolette" = {
          system = "aarch64-darwin";
          extraModules = [./modules/home-manager/personal.nix];
        };
        "kamal@kamal-FL932PQ21V" = {
          system = "aarch64-darwin";
        };
        # Huh? Logging in to the kamal-personal account seems to change the hostname?
        "kamal@kamal-personal-FL932PQ21V" = {
          system = "aarch64-darwin";
        };
      };
    }
    // {
      homeManagerModules.checkouts = ./modules/home-manager/checkouts.nix;
      formatter = eachSystem (system: nixpkgs.legacyPackages.${system}.alejandra);
    };
}
