# каждая команда выполняется в новом процессе с общей временной базой

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class CliCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "school.sqlite3"

    def cli(self, *args: str, expected: int = 0, database: Path | None = None) -> dict:
        command = [sys.executable, "-m", "online_school", "--db", str(database or self.path), *args]
        result = subprocess.run(command, capture_output=True, timeout=20, text=True)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        if expected == 75:
            self.assertFalse(result.stdout)
            return {}
        return json.loads(result.stdout)
