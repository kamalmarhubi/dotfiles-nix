# home-manager, nix-darwin, flakes, &c

A flake that contains dotfiles managed by home-manager, either standalone or as
nix-darwin module (together with additional system config).

## Note for non-kamals

Although these instructions may work for you, I am not responsible for any damage to
your $HOME.

## bootstrap

For either method below, first [install nix].

[install nix]: https://zero-to-nix.com/start/install

### nix-darwin & home-manager

To bootstrap a nix-darwin & home-manager setup, run:

    nix run github:nix-darwin/nix-darwin/nix-darwin-26.11 -- \
      switch --impure --flake github:kamalmarhubi/dotfiles-nix#bootstrap

optionally with `--dry-run` or `--verbose` as well.

The `--impure` is needed because the bootstrap config reads the current system
environment, which is disallowed by default when using flakes.

Finally add an entry to the `darwinConfigurations` output so that

    darwin-rebuild switch --flake ~/repos/github.com/kamalmarhubi/dotfiles-nix

works.

### just home-manager

To bootstrap a standalone home-manager setup, run:

    nix run github:nix-community/home-manager/release-26.11 -- \
      switch --impure --flake github:kamalmarhubi/dotfiles-nix#bootstrap

optionally with `--dry-run` or `--verbose` as well.

The `--impure` is needed because the bootstrap config reads from the
environment, which is disallowed by default when using flakes.

Finally add an entry to the `homeConfigurations` output so that

    home-manager switch --flake ~/repos/github.com/kamalmarhubi/dotfiles-nix

works.

## config command & module

There's a `config` command that runs either `home-manager` or `darwin-rebuild` depending
on which is managing the config. It allows running these from any directory:

    config build
    config switch

There's a bit of config to allow setting which flake & config to use, and specify some
inputs to read from the local filesystem. This makes it possible to have private config
import this config, and for local file changes to be picked up.
