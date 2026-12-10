"""Slow tier: the real tools the later packages drive. These fail, never skip,
when a tool is missing or will not start: the slow tier runs where they are
provided (checks.<system>.brain), and a silently skipped check proves nothing."""

from __future__ import annotations

import os
import subprocess
import unittest
from unittest import mock

from fixture import SandboxCase, load_brain, require_tools

# sockaddr_un.sun_path: 104 bytes on macOS, 108 on Linux; take the smaller.
SOCKET_PATH_MAX = 103


class RealDstask(SandboxCase):
    def test_open_tasks_through_the_reader(self):
        require_tools("dstask", "git")
        repo = self.sb.root / "dstask"
        env = self.sb.environ({"DSTASK_GIT_REPO": str(repo)})
        # Identity for dstask's own commits, in the sandbox's empty global config.
        for k, v in (("user.name", "t"), ("user.email", "t@example.invalid")):
            subprocess.run(["git", "config", "--global", k, v], env=env, check=True)
        r = subprocess.run(["dstask", "add", "example", "task", "+project-x"], input="y\n",
                           capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with mock.patch.dict(os.environ, env, clear=True):
            b = load_brain()
            read = b._dstask_read(b._default_config())
        self.assertEqual(read.state, "ok", read.detail)
        self.assertEqual([t["summary"] for t in read.tasks], ["example task"])
        self.assertEqual(read.tasks[0]["tags"], ["project-x"])


class GpgAgent(SandboxCase):
    def test_agent_starts_in_throwaway_home(self):
        require_tools("gpg", "gpgconf", "gpg-connect-agent")
        env = self.sb.environ()
        home = self.sb.gnupghome
        self.assertNotEqual(home.resolve(), (self.sb.home / ".gnupg").resolve())
        socket = home / "S.gpg-agent.browser"     # the longest socket name gpg uses
        self.assertLessEqual(len(str(socket)), SOCKET_PATH_MAX,
                             f"GNUPGHOME too long for the agent socket: {socket}")
        dirs = subprocess.run(["gpgconf", "--list-dirs", "agent-socket"], env=env,
                              capture_output=True, text=True, check=True).stdout.strip()
        self.assertLessEqual(len(dirs), SOCKET_PATH_MAX, dirs)
        subprocess.run(["gpgconf", "--launch", "gpg-agent"], env=env, check=True,
                       capture_output=True, timeout=30)
        r = subprocess.run(["gpg-connect-agent", "getinfo pid", "/bye"], env=env,
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout, r"(?m)^D \d+")
        subprocess.run(["gpgconf", "--kill", "gpg-agent"], env=env, check=True,
                       capture_output=True, timeout=30)


class GitCrypt(SandboxCase):
    def test_runs(self):
        require_tools("git-crypt")
        r = subprocess.run(["git-crypt", "--version"], capture_output=True, text=True,
                           env=self.sb.environ(), timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("git-crypt", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
