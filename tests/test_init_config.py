# Copyright (c) 2026 the Tumaloop authors. Licensed under the Business Source License 1.1: see LICENSE.
import argparse
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import init_config


class ConfigTests(unittest.TestCase):
    def test_fresh_tokens_and_existing_configuration_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.object(init_config, "HERE", root), patch("sys.argv", ["init_config.py"]), patch("builtins.print"):
                init_config.main()
                original = (root / "token.txt").read_text()
                self.assertGreaterEqual(len(original.strip()), 32)
                self.assertNotEqual(original, (root / "voice_control_token.txt").read_text())
                (root / "env").write_text("existing configuration\n")
                init_config.main()
                self.assertEqual(original, (root / "token.txt").read_text())
                self.assertEqual("existing configuration\n", (root / "env").read_text())

    def test_credentials_and_line_breaks_rejected_in_wda_url(self):
        for value in ("http://name:password@phone:8100", "http://phone:8100\nPHONE_RECORD_ENABLED=1"):
            with patch("sys.argv", ["init_config.py", "--wda-url", value]), patch("sys.stderr"):
                with self.assertRaises(SystemExit):
                    init_config.main()
