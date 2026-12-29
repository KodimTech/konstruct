"""What the `teardown` of a worktree gets: its PATH and its time."""
import json
import os
import unittest
from unittest import mock

from support.base import CLI
from test_clean import CLOCK, CleanBase


class Teardown(CleanBase):
    def setUp(self):
        super().setUp()
        self.github(shop="MERGED")

    def program(self, folder, says):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "drop").write_text(f"#!/bin/sh\necho {says} >> {self.tmp}/ran\n")
        (folder / "drop").chmod(0o755)

    def test_a_project_is_found_however_the_path_names_it(self):
        self.program(self.repo / "bin", "project")
        self.program(self.tmp / "tools", "machine")
        other_case = self.tmp / self.repo.name.upper()  # the same folder in macOS, and none in Linux
        relative = os.path.relpath(self.repo / "bin", self.wt)
        (self.tmp / "loop").symlink_to(self.tmp / "loop")  # it leads nowhere, and that stops nobody
        self.env["PATH"] = f"{other_case}/bin:{relative}:bin::{self.tmp}/loop/bin:{self.env['PATH']}"
        self.program(self.wt / "bin", "worktree")  # `bin` alone counts from there
        self.git("add", "bin", cwd=self.wt)
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "bin", cwd=self.wt)
        self.contract(self.repo, "drop; bin/drop")
        self.assertEqual(self.sweep(), (False, None))
        self.assertEqual((self.tmp / "ran").read_text().split(), ["machine", "worktree"])

    def test_no_folder_of_the_path_depends_on_where_the_teardown_stands(self):
        """From the worktree `../tools-x` is nothing; after a `cd` it is the folder of another project."""
        self.program(self.tmp / "tools", "machine")
        self.program(self.wt / "tools-x", "project")
        (self.wt / "service").mkdir()
        (self.wt / "service/keep").touch()
        self.git("add", ".", cwd=self.wt)
        self.git("commit", "-qm", "service", cwd=self.wt)
        self.env["PATH"] = f"../tools-x:{self.env['PATH']}"
        self.contract(self.repo, "cd service && drop")
        self.assertEqual(self.sweep(), (False, None))
        self.assertEqual((self.tmp / "ran").read_text().split(), ["machine"])

    def test_a_repo_without_a_limit_has_five_minutes_too(self):
        self.state["config"]["limits"]["command_timeout"] = 0
        (self.run_dir / "state.json").write_text(json.dumps(self.state))
        self.contract(self.repo, "true # takes=301")
        clock = self.tmp / "clock.py"
        clock.write_text(CLOCK.format(scripts=str(CLI.parent), cli=str(CLI)))
        with mock.patch("support.base.CLI", clock):
            self.assertStays("300 s")
            self.k("clean")  # by hand it has none
        self.assertFalse(self.wt.exists())


if __name__ == "__main__":
    unittest.main()
