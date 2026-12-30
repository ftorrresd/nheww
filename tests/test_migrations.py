"""How a database gets from the version it was found at to the version of the program.

Most tests bring migrations of their own, in a folder like the one nheww ships: what is tested
is the upgrading, not what any one migration does."""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from nheww import cli
from nheww.db import (
    FOLDER,
    Database,
    MigrationFailed,
    NotCarriedOver,
    SchemaMismatch,
    backup_now,
    load,
)

PEOPLE = "-- People.\nCREATE TABLE people (id INTEGER PRIMARY KEY, name TEXT NOT NULL);\nINSERT INTO people (name) VALUES ('Ana');\n"
CITY = "ALTER TABLE people ADD COLUMN city TEXT;\nUPDATE people SET city = 'Manaus';\n"
PETS = "CREATE TABLE pets (id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL REFERENCES people (id));\nINSERT INTO pets (owner_id) SELECT id FROM people;\n"


@pytest.fixture
def release(tmp_path: Path):
    """A version of the program: the folder with the migrations it ships."""

    def make(**migrations: str) -> Path:
        folder = tmp_path / "releases" / str(len(migrations))
        folder.mkdir(parents=True, exist_ok=True)
        for name, sql in migrations.items():
            (folder / f"{name.removeprefix('m')}.sql").write_text(sql)
        return folder

    return make


async def start(path: Path, migrations: Path | None = None) -> list[str]:
    """What a start of nheww does to its database: the names of the migrations it applied."""
    db = Database(path)
    await db.connect()
    try:
        return await db.initialize(migrations=migrations)
    finally:
        await db.close()


def dump(path: Path) -> list[str]:
    """Everything a database holds, and its version."""
    conn = sqlite3.connect(path)
    try:
        return [*conn.iterdump(), f"version {conn.execute('PRAGMA user_version').fetchone()[0]}"]
    finally:
        conn.close()


def ask(path: Path, sql: str) -> list[tuple]:
    conn = sqlite3.connect(path)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


async def test_an_empty_database_gets_every_migration_in_order(db_path, release):
    # Each one needs what the one before it made.
    program = release(m0001_people=PEOPLE, m0002_city=CITY, m0003_pets=PETS)
    assert await start(db_path, program) == ["0001_people", "0002_city", "0003_pets"]
    assert ask(db_path, "SELECT name, city, owner_id FROM people JOIN pets ON owner_id = people.id") == [("Ana", "Manaus", 1)]
    # Nothing was there to copy.
    assert not (db_path.parent / "backups").exists()


async def test_a_database_from_an_earlier_version_gets_only_what_it_is_missing_and_keeps_its_data(db_path, release):
    await start(db_path, release(m0001_people=PEOPLE))
    conn = sqlite3.connect(db_path)
    conn.execute("INSERT INTO people (name) VALUES ('Bruno')")
    conn.commit()
    conn.close()
    before = dump(db_path)

    program = release(m0001_people=PEOPLE, m0002_city=CITY, m0003_pets=PETS)
    assert await start(db_path, program) == ["0002_city", "0003_pets"]
    assert ask(db_path, "SELECT id, name, city FROM people") == [(1, "Ana", "Manaus"), (2, "Bruno", "Manaus")]

    # The copy is the database as it was before the first of the two, ready to be put back.
    [copy] = (db_path.parent / "backups").iterdir()
    assert dump(copy) == before and before[-1] == "version 1"

    # The next start has nothing to do: no migration, and no copy.
    copy.unlink()
    upgraded = dump(db_path)
    assert await start(db_path, program) == []
    assert dump(db_path) == upgraded and list(copy.parent.iterdir()) == []


async def test_the_copy_taken_before_an_upgrade_is_removed_with_the_daily_ones(db_path, release):
    await start(db_path, release(m0001_people=PEOPLE))
    await start(db_path, release(m0001_people=PEOPLE, m0002_city=CITY))
    folder = db_path.parent / "backups"
    [copy] = folder.iterdir()
    later = datetime.now(UTC) + timedelta(days=40)
    daily = await backup_now(Database(db_path), folder, 30, later)
    assert list(folder.iterdir()) == [daily] and daily != copy


@pytest.mark.parametrize(
    ("second_half", "reason"),
    [
        ("INSERT INTO people (name) VALUES (NULL);\n", "NOT NULL constraint failed: people.name"),
        # What one migration leaves pointing at nothing is found, though foreign keys are not
        # enforced while it runs.
        ("DELETE FROM people WHERE name = 'Ana';\n", "pets points at a row of people that is not there"),
        # A migration cannot end the transaction that keeps the upgrade whole.
        ("COMMIT;\nDROP TABLE pets;\n", "not authorized"),
        ("CREATE TABLE toys (", "incomplete statement"),
    ],
)
async def test_a_migration_that_fails_half_way_leaves_everything_as_it_was(db_path, release, second_half, reason):
    await start(db_path, release(m0001_people=PEOPLE))
    before = dump(db_path)
    # The first of the two missing migrations works, and so does the start of the second.
    program = release(m0001_people=PEOPLE, m0002_pets=PETS, m0003_city=CITY + second_half)
    for _ in range(2):  # a container that restarts by itself tries again and again
        with pytest.raises(MigrationFailed, match="0003_city") as failure:
            await start(db_path, program)
        assert reason in str(failure.value)
        assert dump(db_path) == before
    [copy] = (db_path.parent / "backups").iterdir()  # and does not fill the disk with copies
    assert dump(copy) == before

    # A program with the migration corrected goes on from there.
    corrected = release(m0001_people=PEOPLE, m0002_pets=PETS, m0003_city=CITY)
    assert await start(db_path, corrected) == ["0002_pets", "0003_city"]


async def test_dev_mode_upgrades_without_a_copy_and_a_failure_still_changes_nothing(db_path, release):
    await start(db_path, release(m0001_people=PEOPLE))
    before = dump(db_path)
    broken = release(m0001_people=PEOPLE, m0002_pets=PETS, m0003_city=CITY + "INSERT INTO people (name) VALUES (NULL);\n")
    db = Database(db_path)
    await db.connect()
    with pytest.raises(MigrationFailed, match="0003_city"):
        await db.initialize(migrations=broken, copy=False)
    assert dump(db_path) == before
    corrected = release(m0001_people=PEOPLE, m0002_pets=PETS, m0003_city=CITY)
    assert await db.initialize(migrations=corrected, copy=False) == ["0002_pets", "0003_city"]
    await db.close()
    assert not (db_path.parent / "backups").exists()


async def test_without_a_copy_there_is_no_upgrade(db_path, release):
    await start(db_path, release(m0001_people=PEOPLE))
    before = dump(db_path)
    (db_path.parent / "backups").write_text("a file where the folder should be")
    with pytest.raises(MigrationFailed, match="could not be copied"):
        await start(db_path, release(m0001_people=PEOPLE, m0002_city=CITY))
    assert dump(db_path) == before


async def test_a_table_others_point_at_can_be_rebuilt(db_path, release):
    """The way to change what ALTER TABLE cannot, such as removing a UNIQUE column."""
    first = """
        CREATE TABLE people (id INTEGER PRIMARY KEY, handle INTEGER NOT NULL UNIQUE, name TEXT);
        CREATE TABLE pets (owner_id INTEGER NOT NULL REFERENCES people (id) ON DELETE CASCADE);
        CREATE VIEW owners AS SELECT name FROM people JOIN pets ON owner_id = people.id;
        INSERT INTO people VALUES (7, 111, 'Ana');
        INSERT INTO pets VALUES (7);
    """
    rebuild = """
        DROP VIEW owners;
        CREATE TABLE new_people (id INTEGER PRIMARY KEY, name TEXT);
        INSERT INTO new_people (id, name) SELECT id, name FROM people;
        DROP TABLE people;
        ALTER TABLE new_people RENAME TO people;
        CREATE VIEW owners AS SELECT name FROM people JOIN pets ON owner_id = people.id;
    """
    await start(db_path, release(m0001_first=first))
    db = Database(db_path)
    await db.connect()
    await db.initialize(migrations=release(m0001_first=first, m0002_no_handle=rebuild))
    assert [tuple(r) for r in await db.fetch("SELECT * FROM owners")] == [("Ana",)]
    assert [r["name"] for r in await db.fetch("SELECT name FROM pragma_table_info('people')")] == ["id", "name"]
    # nheww runs with foreign keys enforced, right after an upgrade too.
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        await db.execute("INSERT INTO pets VALUES (99)")
    await db.close()


async def test_a_database_from_a_newer_version_is_refused_and_left_untouched(db_path, release):
    await start(db_path, release(m0001_people=PEOPLE, m0002_city=CITY))
    before = dump(db_path)
    with pytest.raises(SchemaMismatch, match="version 2.*newer.*up to version 1"):
        await start(db_path, release(m0001_people=PEOPLE))
    assert dump(db_path) == before and not (db_path.parent / "backups").exists()


def of_before(path: Path, version: int) -> None:
    """A database of the nheww that had 32 migrations, at one of them. Its numbers are also those of this one's."""
    conn = sqlite3.connect(path)
    conn.executescript(
        "PRAGMA journal_mode = WAL; CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT); INSERT INTO users (name) VALUES ('Ana');"
        f"PRAGMA user_version = {version};"
    )
    conn.close()


@pytest.mark.parametrize("version", [0, 1, 2, 32])
async def test_a_database_from_before_the_schema_began_anew_is_refused_with_what_to_do(db_path, release, version):
    of_before(db_path, version)
    before = db_path.read_bytes()
    program = release(m0001_people=PEOPLE, m0002_city=CITY)
    with pytest.raises(NotCarriedOver, match='earlier version.*not carried over.*Nothing was changed.*aside.*README, "Starting from scratch"'):
        await start(db_path, program)
    assert db_path.read_bytes() == before and not (db_path.parent / "backups").exists()


async def test_it_is_not_taken_for_an_up_to_date_one_that_a_running_nheww_upgraded(db_path):
    of_before(db_path, len(load(FOLDER)))
    db = Database(db_path)
    await db.connect()
    assert not db.up_to_date()
    await db.close()


@pytest.mark.parametrize("names", [("m0001_people", "m0003_city"), ("m0001_people", "m0001_city"), ("m0001_people", "m2_city")])
async def test_migrations_numbered_wrongly_are_found_out(db_path, release, names):
    with pytest.raises(ValueError, match="should be number 2|is named like"):
        await start(db_path, release(**dict(zip(names, (PEOPLE, CITY), strict=True))))
    assert dump(db_path)[-1] == "version 0"


def test_nheww_stops_with_a_message_that_names_the_migration(db_path, release, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # away from any .env
    monkeypatch.setenv("NHEWW_DATABASE", str(db_path))
    monkeypatch.setenv("NHEWW_BACKUP_DIR", str(tmp_path / "copies"))
    monkeypatch.setattr("sys.argv", ["nheww", "init"])
    monkeypatch.setattr("nheww.db.FOLDER", release(m0001_people=PEOPLE))
    cli.main()
    monkeypatch.setattr("nheww.db.FOLDER", release(m0001_people=PEOPLE, m0002_city="ALTER TABLE cats ADD COLUMN city;\n"))
    with pytest.raises(SystemExit) as stop:
        cli.main()
    assert str(stop.value).startswith("Cannot start: The migration 0002_city failed: no such table: cats")
    assert len(list((tmp_path / "copies").iterdir())) == 1  # where the household keeps its copies
