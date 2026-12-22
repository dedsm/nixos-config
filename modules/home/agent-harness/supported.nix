# plugin -> the harnesses it can be installed into. A harness name is the key
# of that harness's own module in the user config (`claude-code.enable`, ...).
# Pure data, kept apart from lib.nix so ./default.nix can declare one option
# per pair without forcing anything that depends on pkgs or config.
{
  # Claude Code doesn't need it: its Bash tool inherits the environment of
  # the shell it was started from, which direnv has already loaded for the
  # project. Antigravity's commands don't, hence the export prefix.
  direnv = [ "antigravity" ];
  # Pinax (the `pinax` input's Home Manager module, programs.pinax): the skill
  # and its SessionStart hook. The store machinery it relies on (the CLI on
  # PATH, the commit-hook refresh, the health timer) comes with it in either
  # harness. It replaced the `brain` plugin (docs/pinax.md).
  pinax = [
    "claude-code"
    "antigravity"
  ];
  # Microsoft's Playwright MCP server (nixpkgs' playwright-mcp), so the agent
  # can drive a browser. Only where `dedsm.playwright` is on as well, which
  # holds the server's environment (modules/home/playwright).
  playwright = [
    "claude-code"
    "antigravity"
  ];
}
