import zipfile

from conftest import FIXTURE

from txt2sql.db import TABLES, ReadOnlyDB, build_database


def test_build_from_folder_loads_every_table(db):
    counts = {t: db.run(f"SELECT count(*) FROM {t}").rows[0][0] for t in TABLES}
    assert counts["orders"] == 4 and counts["order_items"] == 5 and counts["customers"] == 4


def test_build_from_kaggle_zip(tmp_path):
    archive = tmp_path / "archive.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for f in FIXTURE.glob("*.csv"):
            z.write(f, f.name)
    counts = build_database(archive, tmp_path / "z.duckdb")
    assert counts["sellers"] == 2


def test_types_are_detected(db):
    types = dict(db.run("SELECT column_name, data_type FROM information_schema.columns WHERE table_name = 'orders'").rows)
    assert types["order_purchase_timestamp"].startswith("TIMESTAMP")


def test_connection_is_read_only_and_cannot_touch_files(db):
    assert db.run("CREATE TABLE x AS SELECT 1").error
    assert db.run("DELETE FROM orders").error
    assert db.run("SELECT * FROM read_csv('/etc/hostname')").error
    assert db.run("SET enable_external_access = true").error


def test_max_rows_marks_truncation(db_path):
    d = ReadOnlyDB(db_path)
    res = d.run("SELECT * FROM order_items", max_rows=2)
    assert len(res.rows) == 2 and res.truncated
