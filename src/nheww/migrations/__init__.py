"""The database's schema, as the numbered migrations in this folder. The first, `0001_schema.sql`, is
all of it as it was released, and each of the others changes it.

To change the schema, add the file of the next number: `NNNN_what_it_does.sql`, plain SQL statements, each
ending its line. That is all: the next start of nheww copies the database, runs what is missing
and records the new version (Database.initialize). What to know when writing one:

  - A file that was released never changes, not even a word of its SQL: databases that already
    ran it will not run it again. A correction is another migration.
  - No BEGIN, COMMIT or PRAGMA. All the missing migrations run in one transaction, which is not
    the file's to end; a file that tries fails.
  - tests/ledgers has a ledger of an earlier version and what that version showed of it: run the new one on it.
  - Foreign keys are not enforced while migrations run, and are checked after each one. So a
    table can be rebuilt, which is how SQLite changes what ALTER TABLE cannot (a column with
    UNIQUE, a CHECK, a NOT NULL). In this order: DROP VIEW the views that read the table;
    CREATE TABLE new_x; INSERT INTO new_x (...) SELECT ... FROM x; DROP TABLE x;
    ALTER TABLE new_x RENAME TO x; then create x's indexes and the views again. Never rename
    the old table out of the way instead: the tables that point at it would follow it.
    With AUTOINCREMENT, before DROP TABLE x carry over the number it had reached, or those of
    rows that are gone are given again:
      DELETE FROM sqlite_sequence WHERE name = 'new_x';
      INSERT INTO sqlite_sequence (name, seq) SELECT 'new_x', seq FROM sqlite_sequence WHERE name = 'x';
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

FOLDER = Path(__file__).parent


@dataclass(frozen=True)
class Migration:
    number: int  # the version of a database that has run it
    name: str  # the file's name, without .sql
    sql: str

    def statements(self) -> Iterator[str]:
        """The statements of the file, one at a time, as SQLite itself would split them."""
        buffer = ""
        for line in self.sql.splitlines(keepends=True):
            buffer += line
            if sqlite3.complete_statement(buffer):
                if re.sub(r"--[^\n]*", "", buffer).strip():
                    yield buffer
                buffer = ""
        if re.sub(r"--[^\n]*", "", buffer).strip():
            raise ValueError(f"incomplete statement at the end: {buffer.strip()[:80]}")


def load(folder: Path) -> list[Migration]:
    """The migrations in `folder`, in order. They are numbered 1, 2, 3... with none missing and
    none twice, so the version of a database says exactly which ones it has run."""
    found = []
    for file in sorted(folder.glob("*.sql")):
        if not re.fullmatch(r"\d{4}_\w+", file.stem):
            raise ValueError(f"{file.name}: a migration is named like 0002_what_it_does.sql")
        found.append(Migration(int(file.stem[:4]), file.stem, file.read_text(encoding="utf-8")))
    for expected, migration in enumerate(found, start=1):
        if migration.number != expected:
            raise ValueError(f"{migration.name}: the migration here should be number {expected}")
    return found
