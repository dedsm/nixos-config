# Antigravity's run_command PreToolUse hook: prefixes the agent's commands with the
# direnv export, so per-project devShells (e.g. a flake providing xelatex) are
# active for them.
{
  pkgs,
  direnv,
  direnvPkg,
}:
let
  pyStr = s: builtins.toJSON s;
in
pkgs.writeScript "antigravity-pre-tool-use" ''
  #!${pkgs.python3}/bin/python3
  import sys, json, subprocess

  DIRENV = ${if direnv then pyStr "${direnvPkg}/bin/direnv" else "None"}

  raw = sys.stdin.read()
  if not raw.strip():
      print(json.dumps({"decision": "allow"}))
      sys.exit(0)

  try:
      payload = json.loads(raw)
  except Exception:
      print(json.dumps({"decision": "allow"}))
      sys.exit(0)

  cmd = payload.get("toolCall", {}).get("args", {}).get("CommandLine", "")
  if not cmd:
      print(json.dumps({"decision": "allow"}))
      sys.exit(0)

  res = {}
  rewritten = cmd
  res.setdefault("decision", "allow")

  if DIRENV:
      prefix = f'eval "$({DIRENV} export bash)" && '
      if (
          not rewritten.startswith(prefix)
          and not rewritten.startswith('eval "$(direnv export bash)"')
          and not rewritten.startswith("direnv exec")
      ):
          res.setdefault("overwrite", {})["CommandLine"] = f"{prefix}{rewritten}"

  print(json.dumps(res))
''
