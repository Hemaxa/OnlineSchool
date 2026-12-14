from tests.cli_case import CliCase


class BackupTests(CliCase):
    def test_round_trip_and_no_overwrite(self) -> None:
        self.cli("submit", "data/submissions.jsonl")
        self.cli("analyze", "sub-003", "--key", "work")
        self.cli("decide", "--key", "work", "--teacher-id", "teacher", "--outcome", "no_issue")
        snapshot = self.path.with_name("copy.sqlite3")
        restored = self.path.with_name("new.sqlite3")
        self.cli("backup", str(snapshot))
        self.cli("restore", str(snapshot), database=restored)
        for command in ("report", "history", "status"):
            self.assertEqual(self.cli(command, "--key", "work", database=restored), self.cli(command, "--key", "work"))
        self.assertEqual(self.cli("diagnostics", database=restored), self.cli("diagnostics"))
        self.assertEqual(self.cli("backup", str(snapshot), expected=1)["code"], "conflict")
        self.assertEqual(self.cli("restore", str(snapshot), expected=1)["code"], "conflict")

    def test_missing_and_invalid_source_leave_no_target(self) -> None:
        source = self.path.with_name("missing.sqlite3")
        self.cli("restore", str(source), expected=1)
        self.assertFalse(source.exists())
        self.assertFalse(self.path.exists())
        source.write_text("invalid", encoding="utf-8")
        self.cli("restore", str(source), expected=1)
        self.assertFalse(self.path.exists())
