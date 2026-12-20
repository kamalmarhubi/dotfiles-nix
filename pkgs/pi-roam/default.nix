{
  lib,
  stdenvNoCC,
  fetchurl,
  undmg,
}:
stdenvNoCC.mkDerivation (finalAttrs: {
  pname = "pi-roam";
  version = "202612180409";

  src = fetchurl {
    # TODO: Automate version and hash updates from the nightly appcast:
    # https://dl.earendil.com/pi-mac-dev/nightly/appcast.xml
    url = "https://dl.earendil.com/pi-mac-dev/nightly/files/Pi-Roam-${finalAttrs.version}.dmg";
    hash = "sha256-Z8mVO1w/Hk8SGvPH5ivQAEX/qRR2LnA1cOuw1cUzJvE=";
  };

  nativeBuildInputs = [undmg];
  sourceRoot = ".";
  dontBuild = true;
  # Preserve the upstream code signature.
  dontFixup = true;

  installPhase = ''
    runHook preInstall
    mkdir -p "$out/Applications"
    cp -R "Pi Roam.app" "$out/Applications/"
    runHook postInstall
  '';

  meta = {
    description = "Pi Roam Mac nightly";
    license = lib.licenses.unfree;
    platforms = ["aarch64-darwin"];
    sourceProvenance = [lib.sourceTypes.binaryNativeCode];
  };
})
