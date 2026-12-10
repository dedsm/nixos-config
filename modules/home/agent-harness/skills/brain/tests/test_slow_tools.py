"""Slow tier: the real tools the later packages drive. These fail, never skip,
when a tool is missing or will not start: the slow tier runs where they are
provided (checks.<system>.brain), and a silently skipped check proves nothing."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from fixture import SandboxCase, budget, load_brain, require_tools

# sockaddr_un.sun_path: 104 bytes on macOS, 108 on Linux; take the smaller.
SOCKET_PATH_MAX = 103


class RealDstask(SandboxCase):
    def test_open_tasks_through_the_reader(self):
        require_tools("dstask", "git")
        repo = self.sb.root / "dstask"
        env = self.sb.environ({"DSTASK_GIT_REPO": str(repo)})
        # Identity for dstask's own commits, in the sandbox's empty global config.
        for k, v in (("user.name", "t"), ("user.email", "t@example.invalid")):
            self.sb.run(["git", "config", "--global", k, v], check=True)
        r = self.sb.run(["dstask", "add", "example", "task", "+project-x"], input_text="y\n",
                        extra={"DSTASK_GIT_REPO": str(repo)})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with mock.patch.dict(os.environ, env, clear=True):
            b = load_brain()
            read = b._dstask_read(b._default_config())
        self.assertEqual(read.state, "ok", read.detail)
        self.assertEqual([t["summary"] for t in read.tasks], ["example task"])
        self.assertEqual(read.tasks[0]["tags"], ["project-x"])


@budget(2, "starts and stops a real gpg-agent")
class GpgAgent(SandboxCase):
    def test_agent_starts_in_throwaway_home(self):
        require_tools("gpg", "gpgconf", "gpg-connect-agent")
        home = self.sb.gnupghome
        self.assertNotEqual(home.resolve(), (self.sb.home / ".gnupg").resolve())
        socket = home / "S.gpg-agent.browser"     # the longest socket name gpg uses
        self.assertLessEqual(len(str(socket)), SOCKET_PATH_MAX,
                             f"GNUPGHOME too long for the agent socket: {socket}")
        dirs = self.sb.run(["gpgconf", "--list-dirs", "agent-socket"], check=True).stdout.strip()
        self.assertLessEqual(len(dirs), SOCKET_PATH_MAX, dirs)
        self.assertTrue(self.sb.used_gpg)        # so close() kills the agent even if we fail below
        self.sb.run(["gpgconf", "--launch", "gpg-agent"], check=True, timeout=30)
        r = self.sb.run(["gpg-connect-agent", "getinfo pid", "/bye"], timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout, r"(?m)^D \d+")
        self.sb.run(["gpgconf", "--kill", "gpg-agent"], check=True, timeout=30)


class GitCrypt(SandboxCase):
    def test_runs(self):
        require_tools("git-crypt")
        r = self.sb.run(["git-crypt", "--version"], timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("git-crypt", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
