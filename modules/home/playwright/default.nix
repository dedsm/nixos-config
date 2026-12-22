{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.dedsm.playwright;
  isLinux = pkgs.stdenv.hostPlatform.isLinux;

  # The Chromium override is Linux only: on Darwin the one nixpkgs'
  # playwright-mcp wrapper points at works as it is.
  pw = pkgs.playwright-driver;
  chromiumRevision = pw.browsersJSON.chromium.revision;
  playwrightChromiumPath = "${pw.browsers}/chromium-${chromiumRevision}/chrome-linux64/chrome";

  # Claude Code's wrapper (pkgs.unstable) prefixes LD_LIBRARY_PATH with
  # unstable's alsa-lib, which needs a newer glibc than this nixpkgs' Chromium
  # links; every MCP server it spawns inherits it and Chromium dies with
  # "GLIBC_2.43 not found". The browser finds its own libraries without it.
  playwrightChromium = pkgs.writeShellScript "playwright-mcp-chromium" ''
    unset LD_LIBRARY_PATH
    exec ${playwrightChromiumPath} "$@"
  '';
  playwrightMcpCacheDir = "$HOME/.cache/playwright-mcp/profiles";

  mkdir = "${pkgs.coreutils}/bin/mkdir";
in
{
  options.dedsm.playwright.enable = lib.mkEnableOption "Playwright MCP's Nix-provided Chromium and persistent profile";

  config = lib.mkIf cfg.enable {
    home.sessionVariables = {
      # Without it nixpkgs' wrapper runs the server isolated, and logins are
      # lost with the session.
      PLAYWRIGHT_MCP_USER_DATA_DIR = "${playwrightMcpCacheDir}";
    }
    // lib.optionalAttrs isLinux {
      PLAYWRIGHT_BROWSERS_PATH = "${pw.browsers}";
      PLAYWRIGHT_SKIP_VALIDATE_HOST_REQUIREMENTS = "true";
      PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD = "1";
      PLAYWRIGHT_MCP_EXECUTABLE_PATH = "${playwrightChromium}";
    };

    home.activation.ensurePlaywrightCacheDir = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
      $DRY_RUN_CMD ${mkdir} -p "${playwrightMcpCacheDir}"
    '';
  };
}
