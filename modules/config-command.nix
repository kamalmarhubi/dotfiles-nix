{
  lib,
  pkgs,
  manager,
  managerCmd,
  dotfilesNixDir,
}: {
  options = {
    flake = lib.mkOption {
      type = lib.types.str;
      description = "Absolute local checkout path followed by #configuration-name.";
    };
    localGitInputs = lib.mkOption {
      type = lib.types.attrsOf (lib.types.addCheck lib.types.str (lib.hasPrefix "/"));
      default = {};
      description = ''
        Top-level flake inputs overridden with absolute local Git checkout paths.
        Each generates --override-input NAME git+file://PATH. Before build or
        switch, compare the outer lockfile's dependencies for that input with
        the checkout's lockfile. This advisory compares configured on-disk
        graphs only, without interpreting extraArgs or command-line arguments.
      '';
    };
    extraArgs = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [];
      description = "Additional arguments passed to the configuration command.";
    };
  };

  package = cfg: let
    localInputArgs = lib.concatLists (lib.mapAttrsToList (name: path: [
        "--override-input"
        name
        "git+file://${lib.concatMapStringsSep "/" lib.escapeURL (lib.splitString "/" path)}"
      ])
      cfg.localGitInputs);
    manifest = pkgs.writeText "config-local-git-inputs.json" (builtins.toJSON cfg.localGitInputs);
  in
    pkgs.writeShellApplication {
      name = "config";
      runtimeInputs = [pkgs.coreutils];
      extraShellCheckFlags = ["--external-sources"];
      text = ''
        manager=${lib.escapeShellArg manager}
        manager_cmd=${lib.escapeShellArg managerCmd}
        flake=${lib.escapeShellArg cfg.flake}
        extra_args=(${lib.escapeShellArgs cfg.extraArgs})
        local_input_args=(${lib.escapeShellArgs localInputArgs})
        lock_checker=()
        ${lib.optionalString (cfg.localGitInputs != {}) ''
          lock_checker=(${lib.escapeShellArgs ["${pkgs.python3}/bin/python3" "${dotfilesNixDir}/files/libexec/config-check-locks.py" manifest]})
        ''}
        implementation=${lib.escapeShellArg "${dotfilesNixDir}/files/libexec/config"}

        if [[ ! -r "$implementation" ]]; then
          printf 'config: live implementation not found or unreadable: %s\n' "$implementation" >&2
          exit 1
        fi

        # Check the build-time snapshot, but run the live checkout copy.
        # shellcheck source=${../files/libexec/config}
        source "$implementation"
      '';
    };
}
