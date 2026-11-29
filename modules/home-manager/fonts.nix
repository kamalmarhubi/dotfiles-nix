{pkgs, ...}: {
  fonts.fontconfig.enable = true;
  home.packages = with pkgs; [
    aporetic
    (iosevka-bin.override {variant = "SGr-IosevkaFixed";})
    (iosevka-bin.override {variant = "SGr-IosevkaFixedSlab";})
    # TODO: Update once Nerd Fonts includes codicons 0.0.46 for Gemini and Kimi icons.
    unstable.nerd-fonts.symbols-only
  ];
}
