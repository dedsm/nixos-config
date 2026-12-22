# Playwright MCP

Module: [`modules/home/playwright/`](../modules/home/playwright/) · toggle: `dedsm.playwright.enable` (on in `users/david/shared.nix`).

The server is Microsoft's [`playwright-mcp`](https://github.com/microsoft/playwright-mcp), from nixpkgs. The [agent-harness](./agent-harness.md#playwright) module registers it in Claude Code and Antigravity (`dedsm.agent-harness.playwright.<harness>`); this module sets the environment it runs in.

nixpkgs' wrapper already points the server at nixpkgs' `playwright-driver.browsers`, so nothing is downloaded on either platform. The module adds, via `home.sessionVariables`:

**On both platforms**, `PLAYWRIGHT_MCP_USER_DATA_DIR` = `~/.cache/playwright-mcp/profiles`, a persistent browser profile (cookies and logins survive across sessions), created by a `home.activation` step. Without it the wrapper runs the server isolated. A profile can be open in one browser at a time, so a second session that uses the browser concurrently is refused.

**On Linux only**, the following, which also serve a Playwright MCP or library started some other way (a project's `npx`):

| Variable | Purpose |
|---|---|
| `PLAYWRIGHT_BROWSERS_PATH` | Points Playwright at the Nix store path containing prefetched browsers instead of `~/.cache/ms-playwright`. |
| `PLAYWRIGHT_SKIP_VALIDATE_HOST_REQUIREMENTS` | Skips a host-dependency check that doesn't understand NixOS. |
| `PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD` | Never let Playwright fetch its own browser binaries. |
| `PLAYWRIGHT_MCP_EXECUTABLE_PATH` | A small launcher that unsets `LD_LIBRARY_PATH` and execs the exact Chromium build the pinned `playwright-driver` ships (revision resolved at eval time from `playwright-driver.browsersJSON.chromium.revision`). The unset matters because Claude Code's wrapper (built from `pkgs.unstable`) prefixes `LD_LIBRARY_PATH` with unstable's `alsa-lib`, which needs a newer glibc than this nixpkgs' Chromium; every MCP server Claude Code spawns inherits it, and Chromium would otherwise fail with `GLIBC_2.43 not found`. |

A shell or app started before the switch that introduced a variable doesn't have it: log in again (or open a new terminal) before relying on the profile.

A project can still register its own server in `.mcp.json` (gitignored — see [`claude-code.md`](./claude-code.md#mcp-servers)).
