{
  lib,
  stdenvNoCC,
  fetchurl,
  undmg,
}:
stdenvNoCC.mkDerivation (finalAttrs: {
  pname = "pi-mac";
  version = "202612151547";

  src = fetchurl {
    # TODO: Automate version and hash updates from the nightly appcast:
    # https://dl.earendil.com/pi-mac-dev/nightly/appcast.xml
    url = "https://dl.earendil.com/pi-mac-dev/nightly/files/Pi-${finalAttrs.version}.dmg";
    hash = "sha256-Un3WfouQDzNvgnEic/k/iPPbIlU0AT4tfOJteYHgX4k=";
  };

  nativeBuildInputs = [undmg];
  sourceRoot = ".";
  dontBuild = true;
  # Preserve the upstream code signature.
  dontFixup = true;

  installPhase = ''
    runHook preInstall
    mkdir -p "$out/Applications"
    cp -R Pi.app "$out/Applications/"
    runHook postInstall
  '';

  meta = {
    description = "Pi Mac nightly";
    license = lib.licenses.unfree;
    platforms = ["aarch64-darwin"];
    sourceProvenance = [lib.sourceTypes.binaryNativeCode];
  };
})
