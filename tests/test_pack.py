"""The packer installs a scratch export unfrozen, whatever the environment says.

From APM 0.37 a plain `apm install` turns frozen when `CI` is set and a lockfile
exists, so the release would refuse every lockfile an older APM wrote. Only an
explicit `--no-frozen` keeps the install-then-compare check the packer relies on.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from llmctl import pack_marketplace

from .support import write


class InstallTest(unittest.TestCase):
    def test_install_opts_out_of_frozen(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            export = Path(tmp)
            write(export, "apm.yml", "name: p\nversion: 0.0.0\n")
            with mock.patch.object(pack_marketplace, "run") as run:
                pack_marketplace.install_reproducibly(export, "p")
        args = run.call_args.args[0]
        self.assertEqual(args[:2], ["apm", "install"])
        self.assertIn("--no-frozen", args)


if __name__ == "__main__":
    unittest.main()
