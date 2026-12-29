"""How a database gets from the version it was found at to the version of the program.

Most tests bring migrations of their own, in a folder like the one nheww ships: what is tested
is the upgrading, not what any one migration does."""

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from nheww import cli, exclusion
from nheww.cartoes import Cartoes
from nheww.db import FOLDER, Database, MigrationFailed, SchemaMismatch, backup_now
from nheww.models import Attachment, Inbound, User
from nheww.places import Place
from nheww.store import Store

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


async def test_a_database_made_before_migrations_is_refused_with_what_to_do(db_path):
    conn = sqlite3.connect(db_path)
    conn.executescript("CREATE TABLE schema_info (fingerprint TEXT); CREATE TABLE users (id INTEGER); INSERT INTO users VALUES (1);")
    conn.close()
    before = dump(db_path)
    with pytest.raises(SchemaMismatch, match='before.*cannot be upgraded.*erase it.*README, "Starting from scratch"'):
        await start(db_path)
    assert dump(db_path) == before and not (db_path.parent / "backups").exists()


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


async def test_private_chats_become_one_conversa(db_path, release):
    """0003 (#6), on a database with the people, messages and entries of the version before it."""
    before = {f"m{file.stem}": file.read_text() for file in sorted(FOLDER.glob("*.sql"))[:2]}
    await start(db_path, release(**before))
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        INSERT INTO users (telegram_id, chat_id, name, name_key, status) VALUES
            (111, 111, 'Ana', 'ana', 'active'), (333, 333, NULL, NULL, 'awaiting_name'), (222, 222, 'Bruno', 'bruno', 'active');
        INSERT INTO threads (user_id, chat_id, status) VALUES (1, 111, 'cleared'), (3, 222, 'open');
        INSERT INTO messages (thread_id, chat_id, tg_message_id, direction, user_id, kind, text) VALUES
            (1, 111, 10, 'in', 1, 'media', 'o almoço'), (1, 111, 11, 'out', NULL, 'text', '✅ Registrei.'),
            (2, 222, 10, 'in', 3, 'text', 'paguei o mercado'), (2, 222, 11, 'out', NULL, 'question', 'Quanto foi?'),
            (1, 111, 12, 'out', NULL, 'chart', 'Gastos');
        INSERT INTO questions (thread_id, message_id, text) VALUES (2, 4, 'Quanto foi?');
        INSERT INTO attachments (message_id, kind, file_id, file_unique_id, extracted) VALUES (1, 'image', 'f1', 'u1', 'TOTAL: 45');
        INSERT INTO counterparties (name, slug) VALUES ('Sabor Mineiro', 'sabor mineiro');
        INSERT INTO transactions (kind, amount_cents, occurred_at, occurred_on, input_at, description, counterparty_id,
                                  user_id, search, thread_id, attachment_id)
            VALUES ('expense', 4500, '2026-12-01 12:00:00', '2026-12-01', '2026-12-01 12:00:00', 'Almoço', 1, 1, 'almoco', 1, 1);
        INSERT INTO inbox (user_id, chat_id, tg_message_id, payload, status, thread_id, message_id) VALUES
            (1, 111, 10, '{}', 'done', 1, 1), (3, 222, 12, '{"text": "250"}', 'queued', NULL, NULL);
        INSERT INTO authorizations (thread_id, user_id, operations, expires_at) VALUES (1, 1, '[]', '2026-12-01 12:10:00.000000');
    """)
    conn.close()

    db = Database(db_path)
    await db.connect()
    assert "0003_one_conversa" in await db.initialize()
    store = Store(db)
    # Who had an account is a person of the casa, under the same number; the entries are theirs.
    assert await store.people() == [User(1, "Ana"), User(3, "Bruno")]
    lunch = await store.get_transaction(1)
    assert (lunch["person"], lunch["amount"], lunch["receipt"]) == ("Ana", "45.00", 1)
    assert (await db.query_readonly("SELECT person, amount FROM ledger"))["rows"] == [["Ana", 45.0]]
    # What was said is in one sequence, and it goes on from there.
    assert [(i["id"], i["changed"], i["person"], i["kind"], i["text"]) for i in await store.conversa()] == [
        (1, 1, "Ana", "media", "o almoço"), (2, 2, "Ana", "text", "✅ Registrei."),
        (3, 3, "Bruno", "text", "paguei o mercado"), (4, 4, "Bruno", "question", "Quanto foi?"), (5, 5, "Ana", "notice", "Gastos"),
    ]
    assert await store.add_message(kind="text", text="Bom dia.") == 6
    assert [q["text"] for q in await store.open_questions(2)] == ["Quanto foi?"]
    assert await store.transactions_for_file("u1", 6) == [1]
    # What was waiting in the queue of the old chats is not worked on.
    assert await store.queued_count() == 0
    # New people do not take the number of one who never finished logging in.
    assert (await store.add_person("Carla")).id == 4
    await db.close()


async def test_a_queue_goes_on_when_nheww_comes_into_the_conversa(db_path, release):
    """0005 (#9), on a database with a message in the queue and one that was handled."""
    before = {f"m{file.stem}": file.read_text() for file in sorted(FOLDER.glob("*.sql"))[:4]}
    await start(db_path, release(**before))
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        INSERT INTO users (name, name_key) VALUES ('Ana', 'ana');
        INSERT INTO threads (user_id, status) VALUES (1, 'cleared');
        INSERT INTO messages (id, changed, turn, thread_id, direction, user_id, kind, text, standing) VALUES
            (1, 1, 1, 1, 'in', 1, 'text', 'oi', NULL), (2, 2, 2, 1, 'out', 1, 'text', 'Bom dia.', 'Assunto 1 resolvido.'),
            (3, 3, 3, NULL, 'in', 1, 'text', 'paguei 45', NULL);
        INSERT INTO inbox (user_id, message_id, payload, status, thread_id, route, routed_by) VALUES
            (1, 1, '{}', 'done', 1, 'new', 'no-waiting-thread'), (1, 3, '{"text": "paguei 45"}', 'queued', NULL, NULL, NULL);
    """)
    conn.close()
    db = Database(db_path)
    await db.connect()
    assert "0005_nheww_in_the_conversa" in await db.initialize()
    store = Store(db)
    assert [i["text"] for i in await store.conversa()] == ["oi", "Bom dia.", "paguei 45"]
    queued = await store.next_queued(1)
    assert (queued["id"], queued["message_id"], await store.queued_count()) == (2, 3, 1)
    await store.leave(2, "model", db.clock(), (900, 10))
    assert await store.queued_count() == 0
    await db.close()


async def test_what_is_known_of_older_entries_is_their_history(db_path, release):
    """0006 (#11), on a casa with an entry that was corrected, one that was excluded, and the
    lines of a long PDF."""
    before = {f"m{file.stem}": file.read_text() for file in sorted(FOLDER.glob("*.sql"))[:5]}
    await start(db_path, release(**before))
    conn = sqlite3.connect(db_path)
    entry = "'expense', 4500, '2026-11-20 12:00:00', '2026-11-20', '2026-11-20 12:00:00', 'Almoço', 1, 1, 'almoco'"
    conn.executescript(f"""
        INSERT INTO users (name, name_key) VALUES ('Ana', 'ana'), ('Bruno', 'bruno');
        INSERT INTO counterparties (name, slug) VALUES ('Sabor Mineiro', 'sabor-mineiro');
        INSERT INTO threads (user_id, status, created_at) VALUES (1, 'cleared', '2026-11-20 15:00:00.000000'), (2, 'cleared', '2026-11-21 15:00:00.000000');
        INSERT INTO transactions (kind, amount_cents, occurred_at, occurred_on, input_at, description, counterparty_id, created_by, search, thread_id, status) VALUES
            ({entry}, 1, 'confirmed'), ({entry}, 1, 'void'), ({entry}, NULL, 'confirmed');
        INSERT INTO audit_log (thread_id, user_id, tool, args, ok, created_at) VALUES
            (2, 2, 'update_transaction', '{{"transaction_id": 1, "amount": 45}}', 1, '2026-11-21 15:00:00.000000'),
            (2, 2, 'update_transaction', '{{"transaction_id": 1, "amount": -1}}', 0, '2026-11-21 15:01:00.000000'),
            (2, 2, 'update_transaction', 'not json at all', 0, '2026-11-21 15:01:00.000000'),
            (2, 2, 'restore_transaction', '{{"transaction_id": 1}}', 1, '2026-11-21 15:02:00.000000');
        INSERT INTO messages (id, changed, turn, thread_id, direction, kind) VALUES (1, 1, 1, 1, 'in', 'media');
        INSERT INTO attachments (message_id, kind, file, extracted) VALUES (1, 'pdf', 'fatura', 'linhas');
        INSERT INTO documents (attachment_id, pages) VALUES (1, 4);
        INSERT INTO document_lines (attachment_id, line, page, text, outcome, transaction_id) VALUES (1, 1, 1, 'Almoço', 'recorded', 1), (1, 2, 1, 'Total', 'nothing', NULL);
    """)
    conn.close()
    db = Database(db_path)
    await db.connect()
    assert "0006_exclusion" in await db.initialize()
    store = Store(db)
    happened = [(h["done"], h["person"], h["by_nheww"], f"{h['at']:%d/%m %H:%M}") for h in await store.history(1)]
    assert happened == [("registrado", "Ana", True, "20/11 15:00"), ("atualizado", "Bruno", True, "21/11 15:00"), ("restaurado", "Bruno", True, "21/11 15:02")]
    assert [(h["done"], h["person"]) for h in await store.history(2)] == [("registrado", "Ana"), ("excluído", None)]
    assert len(await store.history(3)) == 1
    # Nobody had been told of 30 days: they begin now, and it can still be brought back.
    marks = await store.marks([1, 2, 3])
    assert db.clock() - marks[2]["excluded_at"] < timedelta(minutes=1) and marks[1]["excluded_at"] is None
    assert exclusion.erase_final(store, db.clock()) is not None
    assert (await store.restore_transaction(2))["status"] == "confirmed"
    [document] = await store.documents(message_id=1)
    assert [(line.text, line.outcome, line.entry) for line in document.lines] == [("Almoço", "recorded", 1), ("Total", "nothing", None)]
    await db.close()


async def test_what_waited_for_an_answer_goes_on_waiting_as_a_pending_entry(db_path, release):
    """0007 (#10), on a database in which nheww had asked about two entries and about a recorded one."""
    before = {f"m{file.stem}": file.read_text() for file in sorted(FOLDER.glob("*.sql"))[:6]}
    await start(db_path, release(**before))
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        INSERT INTO users (name, name_key) VALUES ('Ana', 'ana');
        INSERT INTO threads (user_id, status, waiting_until) VALUES
            (1, 'open', '2026-12-01 12:10:00.000000'), (1, 'expired', '2026-12-01 11:00:00.000000'), (1, 'open', '2026-12-01 12:20:00.000000');
        INSERT INTO messages (id, changed, turn, thread_id, direction, user_id, kind, text) VALUES
            (1, 1, 1, 1, 'in', 1, 'text', 'pix de 150 pra Ronalda'), (2, 2, 2, 1, 'out', 1, 'question', 'Foi o quê?'),
            (3, 3, 3, 2, 'out', 1, 'question', 'Onde foi?'), (4, 4, 4, 3, 'out', 1, 'question', 'Pix ou cartão?');
        INSERT INTO questions (thread_id, message_id, text, options, status, draft, asked_at) VALUES
            (1, 2, 'Foi o quê?', '["Diarista"]', 'open', '{"kind": "expense", "amount": "150.00", "counterparty": "Ronalda", "date": "2026-12-01"}', '2026-12-01 12:00:00.000000'),
            (2, 3, 'Onde foi?', '[]', 'expired', '{"amount": "45.00", "date": "2026-12-01"}', '2026-12-01 10:50:00.000000'),
            (3, 4, 'Pix ou cartão?', '["Pix"]', 'open', NULL, '2026-12-01 12:10:00.000000');
    """)
    conn.close()
    db = Database(db_path)
    await db.connect()
    assert "0007_pending_entries" in await db.initialize()
    store = Store(db)
    [waits] = await store.pending_entries()
    assert (waits["message_id"], waits["person"], waits["question"], waits["draft"]["counterparty"]) == (2, "Ana", "Foi o quê?", "Ronalda")
    assert waits["told_at"] == datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    lines = [(i["id"], i["pending"] is not None, i["question"]["status"]) for i in await store.conversa() if i["question"]]
    assert lines == [(2, True, "open"), (3, False, "expired"), (4, False, "open")]
    # The other question still expires; this one no longer does.
    assert [gone["thread_id"] for gone in await store.expire_threads(datetime(2027, 1, 1, tzinfo=UTC))] == [3]
    assert len(await store.pending_entries()) == 1
    await db.close()


@pytest.mark.parametrize("spelled", [(), ("Lanches", "LANCHES", "Café", "Cafe ", "Saúde")])
async def test_a_casa_keeps_its_categories_and_two_spellings_become_one(db_path, release, spelled):
    """0012 (#23), on a new database and on a casa with categories, some of them twice. The second
    spelling has the most entries."""
    before = {f"m{file.stem}": file.read_text() for file in sorted(FOLDER.glob("*.sql"))[:11]}
    await start(db_path, release(**before))
    conn = sqlite3.connect(db_path)
    for number, name in enumerate(spelled, 1):
        conn.execute("INSERT INTO categories (id, name, slug) VALUES (?, ?, ?)", (number, name, f"older-{number}"))
    if spelled:
        conn.execute("INSERT INTO users (name, name_key) VALUES ('Ana', 'ana')")
        conn.execute("INSERT INTO counterparties (name, slug) VALUES ('Sabor Mineiro', 'sabor mineiro')")
        for category in (1, 2, 2, 3, 5):
            conn.execute(
                "INSERT INTO transactions (kind, amount_cents, occurred_at, occurred_on, input_at, description, counterparty_id, created_by, search, category_id) "
                "VALUES ('expense', 4500, '2026-11-20 12:00:00', '2026-11-20', '2026-11-20 12:00:00', 'Almoço', 1, 1, 'almoco', ?)", (category,),
            )
    conn.commit()
    conn.close()
    db = Database(db_path)
    await db.connect()
    assert "0012_categories" in await db.initialize()
    store = Store(db)
    listed = {category["name"]: category["uses"] for category in await store.list_categories()}
    if spelled:
        assert listed == {"LANCHES": 3, "Café": 1, "Saúde": 1}
        assert store.find_category("lanches")["name"] == "LANCHES"
        assert store.find_category("cafe")["name"] == "Café"
    else:
        assert list(listed) == [
            "Mercado", "Restaurantes", "Delivery", "Casa", "Contas", "Transporte", "Saúde", "Educação",
            "Diversão com a criança", "Assinaturas", "Outros",
        ]
        assert all(category["description"] for category in await store.list_categories())
    await db.close()


async def test_the_words_of_the_audios_of_before_go_to_their_messages(db_path, release):
    """0013 (#13)."""
    before = {f"m{file.stem}": file.read_text() for file in sorted(FOLDER.glob("*.sql"))[:12]}
    await start(db_path, release(**before))
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        INSERT INTO users (name, name_key) VALUES ('Ana', 'ana');
        INSERT INTO messages (id, changed, turn, user_id, direction, kind, text) VALUES
            (1, 1, 1, 1, 'in', 'media', NULL), (2, 2, 2, 1, 'in', 'media', NULL), (3, 3, 3, 1, 'in', 'media', NULL);
        INSERT INTO attachments (message_id, kind, file, extracted) VALUES
            (1, 'voice', 'a', 'paguei a luz'), (2, 'voice', 'b', NULL), (3, 'image', 'c', 'TOTAL 45');
    """)
    conn.close()
    db = Database(db_path)
    await db.connect()
    assert "0013_audio" in await db.initialize()
    store = Store(db)
    assert [(item["text"], item["files"][0]["heard"]) for item in await store.conversa()] == [("paguei a luz", "heard"), (None, "failed"), (None, None)]
    assert [a["extracted"] for n in (1, 2, 3) for a in await store.attachments(n)] == [None, None, "TOTAL 45"]
    await db.close()


async def test_lancamentos_with_a_number_of_parcelas_stay_whole_and_keep_their_history(db_path, release):
    """0014 (#25): what people saw in each month does not change by itself."""
    before = {f"m{file.stem}": file.read_text() for file in sorted(FOLDER.glob("*.sql"))[:13]}
    await start(db_path, release(**before))
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        INSERT INTO users (name, name_key) VALUES ('Ana', 'ana');
        INSERT INTO counterparties (name, slug) VALUES ('Loja Azul', 'loja azul');
        INSERT INTO transactions (kind, amount_cents, occurred_at, occurred_on, input_at, description, search, counterparty_id, method, installments, user_id)
            VALUES ('expense', 300000, '2026-10-10 12:00:00', '2026-10-10', '2026-10-10 12:00:00', 'Geladeira', 'geladeira loja azul', 1, 'credit_card', 10, 1);
        INSERT INTO entry_changes (id, transaction_id, done, user_id, at) VALUES (7, 1, 'registrado', 1, '2026-10-10 15:00:00.000000');
        INSERT INTO messages (changed, turn, direction, kind, transaction_id, done, user_id) VALUES (1, 1, 'out', 'entry', 1, 'registrado', 1);
    """)
    conn.close()
    db = Database(db_path)
    await db.connect()
    assert "0014_parcelas" in await db.initialize()
    store = Store(db)
    entry = await store.get_transaction(1)
    assert (entry["amount"], entry["installments"], entry["installment"]) == ("3000.00", 10, None)
    assert [(one["id"], one["done"], one["person"]) for one in await store.history(1)] == [(7, "registrado", "Ana")]
    [item] = await store.conversa()
    assert item["entry"]["amount"] == "3000.00"
    [row] = await db.fetch("SELECT amount, installments, installment FROM ledger")
    assert tuple(row) == (3000.0, 10, None)
    await store.update_transaction(1, {"installments": 5})
    assert [one["amount"] for one in await store.parcelas(1)] == ["600.00"] * 5
    assert len(await store.history(1, whole=True)) == 2
    await db.close()


async def test_the_ledger_takes_estornos_and_loses_nothing_of_what_it_had(db_path, release):
    """The table of the lançamentos is made again (#35), and everything that points at one still does."""
    [estornos] = [n for n, file in enumerate(sorted(FOLDER.glob("*.sql"))) if file.stem.endswith("_estornos")]
    before = {f"m{file.stem}": file.read_text() for file in sorted(FOLDER.glob("*.sql"))[:estornos]}
    await start(db_path, release(**before))
    conn = sqlite3.connect(db_path)
    row = "'expense', '2026-{}-01 12:00:00', '2026-{}-01', '2026-12-01 12:00:00', 1, 'credit_card', 1, 1"
    conn.executescript(f"""
        INSERT INTO users (name, name_key) VALUES ('Ana', 'ana');
        INSERT INTO counterparties (name, slug) VALUES ('Loja Azul', 'loja azul');
        INSERT INTO purchases (parcelas, month, day_of_month) VALUES (3, '2026-10', 1);
        INSERT INTO transactions (kind, occurred_at, occurred_on, input_at, counterparty_id, method, user_id, created_by, amount_cents, description, search, purchase_id, parcela) VALUES
            ({row.format(10, 10)}, 10000, 'Geladeira', 'geladeira', 1, 1), ({row.format(11, 11)}, 10000, 'Geladeira', 'geladeira', 1, 2), ({row.format(12, 12)}, 10000, 'Geladeira', 'geladeira', 1, 3);
        INSERT INTO transactions (kind, occurred_at, occurred_on, input_at, counterparty_id, method, user_id, created_by, amount_cents, description, search, notes, status, excluded_at, excluded_in) VALUES
            ({row.format(12, 12)}, 8000, 'Camisa', 'camisa', 'presente', 'void', '2026-12-01 16:00:00.000000', 3), ({row.format(12, 12)}, 1000, 'Meia', 'meia', NULL, 'confirmed', NULL, NULL);
        INSERT INTO entry_changes (id, transaction_id, purchase_id, done, user_id, at) VALUES
            (1, NULL, 1, 'registrado', 1, '2026-12-01 15:00:00.000000'), (2, 4, NULL, 'registrado', 1, '2026-12-01 15:00:00.000000'), (3, 4, NULL, 'excluído', 1, '2026-12-01 16:00:00.000000');
        DELETE FROM transactions WHERE id = 5;  -- erased for good
    """)
    conn.close()
    columns = "id, kind, amount_cents, occurred_at, occurred_on, description, counterparty_id, method, user_id, notes, status, search, created_by, updated_at, excluded_at, purchase_id, parcela, excluded_in"
    kept = ask(db_path, f"SELECT {columns} FROM transactions ORDER BY id")

    db = Database(db_path)
    await db.connect()
    assert any(name.endswith("_estornos") for name in await db.initialize())
    store = Store(db)
    assert ask(db_path, f"SELECT {columns} FROM transactions ORDER BY id") == kept and len(kept) == 4
    assert [one["done"] for one in await store.history(4)] == ["registrado", "excluído"]
    assert len(await store.parcelas(1)) == 3
    assert (await store.restore_transaction(4))["notes"] == "presente"
    # A number that was somebody's is nobody else's.
    refund = await store.insert_transaction(
        kind="refund", currency="BRL", occurred_at=datetime(2026, 12, 1, 12, 0, tzinfo=UTC), counterparty="Loja Azul",
        method="credit_card", user_id=1, created_by=1, amount=80, description="Camisa",
    )
    assert (refund["id"], refund["kind"]) == (6, "refund")
    await db.close()


async def test_what_is_in_the_ledger_gets_its_moment_of_recording_and_keeps_its_days(db_path, release):
    """0019 (#46), on a casa in Manaus: from the history of each, or else from the time that was kept."""
    before = {f"m{file.stem}": file.read_text() for file in sorted(FOLDER.glob("*.sql"))[:18]}
    await start(db_path, release(**before))
    conn = sqlite3.connect(db_path)
    first = "INSERT INTO transactions (kind, amount_cents, occurred_at, occurred_on, input_at, description, search, counterparty_id, purchase_id, parcela, status) VALUES"
    conn.executescript(f"""
        INSERT INTO counterparties (name, slug) VALUES ('Loja Azul', 'loja azul');
        INSERT INTO purchases (parcelas, month, day_of_month) VALUES (2, '2026-11', 5), (2, '2026-11', 6);
        {first}
            ('expense', 1000, '2026-11-30 23:50:00', '2026-11-30', '2026-12-01 09:00:00', 'Corrigido', 'x', 1, NULL, NULL, 'confirmed'),
            ('expense', 2000, '2026-11-30 21:00:00', '2026-11-30', '2026-11-30 21:30:00', 'Sem histórico', 'x', 1, NULL, NULL, 'confirmed'),
            ('expense', 3000, '2026-11-05 12:00:00', '2026-11-05', '2026-11-05 12:00:00', 'Em parcelas', 'x', 1, 1, 1, 'confirmed'),
            ('expense', 3000, '2026-12-05 12:00:00', '2026-12-05', '2026-11-05 12:00:00', 'Em parcelas', 'x', 1, 1, 2, 'confirmed'),
            ('expense', 4000, '2026-11-06 12:00:00', '2026-11-06', '2026-11-06 12:00:00', 'Linhas de faturas', 'x', 1, 2, 1, 'confirmed'),
            ('expense', 4000, '2026-12-06 12:00:00', '2026-12-06', '2026-12-06 12:00:00', 'Linhas de faturas', 'x', 1, 2, 2, 'confirmed'),
            ('expense', 5000, '2026-11-07 12:00:00', '2026-11-07', '2026-11-07 12:00:00', 'Excluído', 'x', 1, NULL, NULL, 'void');
        INSERT INTO entry_changes (transaction_id, purchase_id, done, at) VALUES
            (1, NULL, 'registrado', '2026-12-01 13:05:00.000000'), (1, NULL, 'atualizado', '2026-12-04 13:00:00.000000'),
            (4, NULL, 'atualizado', '2026-11-20 13:00:00.000000'), (NULL, 1, 'atualizado', '2026-11-21 13:00:00.000000'),
            (7, NULL, 'registrado', '2026-11-07 16:01:00.000000'), (7, NULL, 'excluído', '2026-11-08 16:00:00.000000');
        UPDATE entry_changes SET transaction_id = NULL, purchase_id = 1, parcela = 2, done = 'registrado' WHERE id = 3;
    """)
    conn.close()
    days = "SELECT id, amount_cents, occurred_at, occurred_on, status FROM transactions ORDER BY id"
    months = "SELECT strftime('%Y-%m', occurred_on), sum(amount) FROM ledger GROUP BY 1"
    was = ask(db_path, days), ask(db_path, months)

    db = Database(db_path, "America/Manaus")
    await db.connect()
    assert "0019_recorded_at" in await db.initialize()
    assert (ask(db_path, days), ask(db_path, months)) == was
    store = Store(db)
    assert [(await store.get_transaction(number))["recorded_at"] for number in range(1, 8)] == [
        "2026-12-01 09:05",  # the first change, not the correction, nor when the message was sent
        "2026-11-30 21:30",  # what was kept, which was on the casa's clock already
        "2026-11-20 09:00", "2026-11-20 09:00",  # one for the purchase, whatever each change was about
        "2026-11-06 12:00", "2026-11-06 12:00",
        "2026-11-07 12:01",
    ]
    await db.close()


async def test_the_hours_there_are_stay_except_those_of_the_lines_of_documents(db_path, release):
    """0020 (#47). A line had the hour of the message that its document came with."""
    before = {f"m{file.stem}": file.read_text() for file in sorted(FOLDER.glob("*.sql"))[:19]}
    await start(db_path, release(**before))
    conn = sqlite3.connect(db_path)
    row = "INSERT INTO transactions (id, amount_cents, kind, recorded_at, counterparty_id, search, attachment_id, description, occurred_on, occurred_at, purchase_id, parcela, status) VALUES"
    made = "1000, 'expense', '2026-12-01 13:00:00.000000', 1, 'x'"
    conn.executescript(f"""
        INSERT INTO counterparties (name, slug) VALUES ('Loja Azul', 'loja azul');
        INSERT INTO users (name, name_key) VALUES ('Ana', 'ana');
        INSERT INTO messages (changed, turn, direction, kind) VALUES (1, 1, 'in', 'media');
        INSERT INTO purchases (parcelas, month, day_of_month) VALUES (2, '2026-11', 5), (2, '2026-11', 6), (2, '2026-11', 14);
        INSERT INTO attachments (id, message_id, kind, file) VALUES (1, 1, 'pdf', 'a'), (2, 1, 'pdf', 'b'), (3, 1, 'image', 'c');
        INSERT INTO documents (attachment_id, pages) VALUES (1, 2);
        {row}
            (1, {made}, NULL, 'Contado', '2026-11-30', '2026-11-30 21:10:09', NULL, NULL, 'confirmed'),
            (2, {made}, 1, 'Linha', '2026-11-05', '2026-11-05 09:00:07', NULL, NULL, 'confirmed'),
            (3, {made}, 1, 'Linha em parcelas', '2026-11-05', '2026-11-05 09:00:07', 1, 1, 'confirmed'),
            (4, {made}, 1, 'Linha em parcelas', '2026-12-05', '2026-12-05 09:00:07', 1, 2, 'confirmed'),
            (5, {made}, NULL, 'Já registrado, e uma linha o confirma', '2026-11-07', '2026-11-07 12:00:00', NULL, NULL, 'confirmed'),
            (6, {made}, 1, 'Linha que alguém corrigiu', '2026-11-08', '2026-11-08 20:00:00', NULL, NULL, 'confirmed'),
            (7, {made}, 1, 'Linha excluída', '2026-11-09', '2026-11-09 09:00:07', NULL, NULL, 'void'),
            (8, {made}, 2, 'Fatura curta', '2026-11-10', '2026-11-10 09:30:11', NULL, NULL, 'confirmed'),
            (9, {made}, 2, 'Fatura curta', '2026-11-11', '2026-11-11 09:30:11', NULL, NULL, 'confirmed'),
            (10, {made}, 2, 'Fatura curta, com hora impressa', '2026-11-12', '2026-11-12 18:45:00', NULL, NULL, 'confirmed'),
            (11, {made}, 3, 'Foto de um comprovante, em parcelas', '2026-11-13', '2026-11-13 14:35:00', 2, 1, 'confirmed'),
            (12, {made}, 3, 'Foto de um comprovante, em parcelas', '2026-12-13', '2026-12-13 14:35:00', 2, 2, 'confirmed'),
            (13, {made}, 1, 'Linha em parcelas, corrigida toda', '2026-11-14', '2026-11-14 19:00:00', 3, 1, 'confirmed'),
            (14, {made}, 1, 'Linha em parcelas, corrigida toda', '2026-12-14', '2026-12-14 19:00:00', 3, 2, 'confirmed');
        INSERT INTO document_lines (attachment_id, line, page, text, outcome, transaction_id) VALUES
            (1, 1, 1, 'x', 'recorded', 2), (1, 2, 1, 'x', 'recorded', 3), (1, 3, 1, 'x', 'existing', 5), (1, 4, 1, 'x', 'recorded', 6),
            (1, 5, 1, 'x', 'recorded', 7), (1, 6, 1, 'x', 'nothing', NULL), (1, 7, 1, 'x', 'recorded', 13);
        INSERT INTO entry_changes (purchase_id, done, fields, at) VALUES
            (3, 'atualizado', '[{{"field": "time", "before": "09:00", "after": "19:00"}}]', '2026-12-02 13:00:00.000000');
        INSERT INTO entry_changes (transaction_id, done, fields, at) VALUES
            (2, 'atualizado', '[{{"field": "amount", "before": "9.00", "after": "10.00"}}]', '2026-12-02 13:00:00.000000'),
            (6, 'atualizado', '[{{"field": "time", "before": "09:00", "after": "20:00"}}]', '2026-12-02 13:00:00.000000');
    """)
    conn.close()
    others = "SELECT id, amount_cents, occurred_on, recorded_at, description, attachment_id, purchase_id, parcela, status FROM transactions ORDER BY id"
    months = "SELECT strftime('%Y-%m', occurred_on), sum(amount) FROM ledger GROUP BY 1"
    was = ask(db_path, others), ask(db_path, months)

    db = Database(db_path, "America/Manaus")
    await db.connect()
    assert "0020_hour" in await db.initialize()
    assert (ask(db_path, others), ask(db_path, months)) == was
    store = Store(db)
    hours = {number: (await store.get_transaction(number))["time"] for number in range(1, 15)}
    assert hours == {
        1: "21:10", 2: None, 3: None, 4: None, 5: "12:00", 6: "20:00", 7: None, 8: None, 9: None, 10: "18:45",
        11: "14:35", 12: "14:35", 13: "19:00", 14: "19:00",
    }  # fmt: skip
    assert ask(db_path, "SELECT occurred_at FROM transactions WHERE id = 1") == [("2026-11-30 21:10:09",)]
    await db.close()


async def test_what_was_bought_by_credit_card_before_there_were_cartoes_is_of_none(db_path, release):
    """(#27): nothing in the ledger changes until a person registers a cartão, and says whether to take them."""
    files = sorted(FOLDER.glob("*.sql"))
    [cartoes] = [n for n, file in enumerate(files) if file.stem.endswith("_cartoes")]
    await start(db_path, release(**{f"m{file.stem}": file.read_text() for file in files[:cartoes]}))
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        INSERT INTO users (name, name_key) VALUES ('Ana', 'ana');
        INSERT INTO counterparties (name, slug) VALUES ('Loja Azul', 'loja azul');
        INSERT INTO transactions (kind, amount_cents, occurred_at, occurred_on, recorded_at, description, search, counterparty_id, method) VALUES
            ('expense', 1000, '2026-12-01 12:00:00', '2026-12-01', '2026-12-01 15:00:00.000000', 'Camisa', 'camisa', 1, 'credit_card'),
            ('expense', 2000, '2026-12-01 12:00:00', '2026-12-01', '2026-12-01 15:00:00.000000', 'Meia', 'meia', 1, 'pix');
    """)
    conn.close()
    was = ask(db_path, "SELECT id, amount, method, occurred_on FROM ledger ORDER BY id")
    db = Database(db_path)
    await db.connect()
    assert any(name.endswith("_cartoes") for name in await db.initialize())
    assert ask(db_path, "SELECT id, amount, method, occurred_on FROM ledger ORDER BY id") == was
    kept = Cartoes(Store(db))
    assert (kept.all(), kept.loose()) == ([], 1)
    kept.add("Lua Azul", 10, 17, 1, take=True)
    assert ask(db_path, "SELECT id, card FROM ledger ORDER BY id") == [(1, "Lua Azul"), (2, None)]
    await db.close()


async def test_the_pdfs_there_are_become_documents_with_all_that_was_read_of_them(db_path, release):
    """(#60), on a casa with a long PDF that was read, a short one and a photo, and a PDF that waits in the queue."""
    files = sorted(FOLDER.glob("*.sql"))
    [this] = [n for n, file in enumerate(files) if file.stem.endswith("_documents_of_every_format")]
    await start(db_path, release(**{f"m{file.stem}": file.read_text() for file in files[:this]}))
    conn = sqlite3.connect(db_path)
    said = 'o texto "kind": "pdf" fica'
    payload = json.dumps({"key": "k", "text": said, "attachments": [{"kind": "pdf", "file": "c", "duration": None, "name": None, "original": None}]})
    conn.executescript("""
        INSERT INTO users (name, name_key) VALUES ('Ana', 'ana');
        INSERT INTO messages (changed, turn, direction, user_id, kind) VALUES (1, 1, 'in', 1, 'media'), (2, 2, 'in', 1, 'media');
        INSERT INTO files (file, kind, size, kept_at) VALUES ('a', 'pdf', 9, '2026-12-01 13:00:00.000000'), ('b', 'image', 9, '2026-12-01 13:00:00.000000');
        INSERT INTO attachments (id, message_id, kind, file, name, original, extracted) VALUES
            (4, 1, 'pdf', 'a', 'fatura.pdf', 'x', 'linhas'), (5, 1, 'image', 'b', NULL, NULL, 'TOTAL: 9'), (9, 2, 'pdf', 'c', NULL, NULL, NULL);
        INSERT INTO documents (attachment_id, pages, beyond, blank, unread, skipped) VALUES (4, 70, '[61, 62]', '[2]', '[5]', '[7, 8]');
        INSERT INTO pages_read (attachment_id, page, text) VALUES (9, 1, 'Recibo'), (9, 2, NULL);
        INSERT INTO document_lines (attachment_id, line, page, text, outcome) VALUES (4, 1, 1, 'Fatura', 'nothing'), (4, 2, 3, 'Total', NULL);
    """)
    conn.execute("INSERT INTO inbox (user_id, message_id, payload, received_at) VALUES (1, 2, ?, '2026-12-01 13:00:00.000000')", (payload,))
    conn.commit()
    conn.close()
    db = Database(db_path)
    await db.connect()
    await db.initialize()
    store = Store(db)
    first, photo = (await store.conversa_item(1))["files"]
    assert (first["kind"], first["format"], first["name"], first["kept"]) == ("document", "pdf", "fatura.pdf", True)
    assert (photo["kind"], photo["format"], photo["kept"]) == ("image", None, True)
    [document] = await store.documents(message_id=1)
    assert (document.id, document.pages, document.format, document.beyond, document.blank, document.stopped) == (4, 70, "pdf", [61, 62], [2], None)
    assert [(line.number, line.place, line.text, line.outcome) for line in document.lines] == [(1, Place(page=1), "Fatura", "nothing"), (2, Place(page=3), "Total", None)]
    assert (document.unread, document.skipped) == ([5], [7, 8])
    assert await store.pages_read(9) == {1: "Recibo", 2: None}
    waits = Inbound.from_queue(await store.next_queued())
    assert waits.text == said and waits.attachments == [Attachment("document", "c", format="pdf")]
    await db.close()


@pytest.mark.parametrize("left", ["(4), (9)", "(12)"], ids=["some left", "none left"])
async def test_the_number_of_an_attachment_that_is_gone_is_not_given_again(db_path, release, left):
    files = sorted(FOLDER.glob("*.sql"))
    [this] = [n for n, file in enumerate(files) if file.stem.endswith("_documents_of_every_format")]
    await start(db_path, release(**{f"m{file.stem}": file.read_text() for file in files[:this]}))
    conn = sqlite3.connect(db_path)
    conn.executescript(f"""
        INSERT INTO users (name, name_key) VALUES ('Ana', 'ana');
        INSERT INTO messages (changed, turn, direction, user_id, kind) VALUES (1, 1, 'in', 1, 'media');
        WITH a (id) AS (VALUES {left}, (12)) INSERT INTO attachments (id, message_id, kind, file) SELECT DISTINCT id, 1, 'image', 'a' FROM a;
        DELETE FROM attachments WHERE id = 12;
    """)
    conn.close()
    await start(db_path)
    conn = sqlite3.connect(db_path)
    assert conn.execute("INSERT INTO attachments (message_id, kind, file) VALUES (1, 'image', 'b') RETURNING id").fetchone() == (13,)
    conn.close()


async def test_pages_without_text_that_nobody_had_looked_at_are_pages_not_read(db_path, release):
    """0026 (#64). `blank` meant scanned or empty; now it is only what is known to be empty."""
    before = {f"m{file.stem}": file.read_text() for file in sorted(FOLDER.glob("*.sql"))[:25]}
    await start(db_path, release(**before))
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        INSERT INTO messages (changed, turn, direction, kind) VALUES (1, 1, 'in', 'media');
        INSERT INTO attachments (id, message_id, kind, file) VALUES (1, 1, 'pdf', 'a');
        INSERT INTO documents (attachment_id, pages, beyond, blank) VALUES (1, 64, '[61, 62]', '[2, 5]');
    """)
    conn.close()
    db = Database(db_path, "America/Manaus")
    await db.connect()
    await db.initialize()
    [document] = await Store(db).documents(message_id=1)
    assert (document.beyond, document.unread, document.blank, document.skipped) == ([61, 62], [2, 5], [], [])
    await db.close()
