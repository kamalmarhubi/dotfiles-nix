{
  lib,
  stdenvNoCC,
  fetchurl,
  undmg,
}:
stdenvNoCC.mkDerivation {
  pname = "pi-roam";
  version = "1.10.0";

  src = fetchurl {
    # TODO: Automate version, build URL, and hash updates from the stable appcast:
    # https://dl.earendil.com/pi-roam-mac/stable/appcast.xml
    url = "https://dl.earendil.com/pi-roam-mac/stable/files/Pi-Roam-202612211633.dmg";
    hash = "sha256-CjGYgeAxNHQANMXBHCnsHPdT3+MhGTal+jBEogMcK9w=";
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
    description = "Pi Roam for macOS";
    license = lib.licenses.unfree;
    platforms = ["aarch64-darwin"];
    sourceProvenance = [lib.sourceTypes.binaryNativeCode];
  };
}
