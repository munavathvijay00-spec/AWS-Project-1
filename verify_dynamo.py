"""Run in a fresh process with moto installed. No AWS account needed."""
import os
import unittest
import boto3
from moto import mock_aws

with mock_aws():
    os.environ.update(AWS_DEFAULT_REGION="us-east-1", PULSE_DYNAMO_TABLE="PulseLensTest")
    table = boto3.resource("dynamodb").create_table(
        TableName="PulseLensTest", BillingMode="PAY_PER_REQUEST",
        KeySchema=[dict(AttributeName="pk",KeyType="HASH")],
        AttributeDefinitions=[dict(AttributeName="pk",AttributeType="S")])
    import sys
    sys._pulse_mock = True
    import test_app
    import main
    suite = unittest.defaultTestLoader.loadTestsFromModule(test_app)
    result = unittest.TextTestRunner().run(suite)
    if not result.wasSuccessful():
        raise SystemExit(1)
    import importlib
    from dynamo_store import TABLES
    def snapshot():
        return {t: [tuple(r) for r in main.store.db.execute(f"select * from {t} order by rowid")] for t in TABLES}
    raw = os.urandom(700000)
    with main.closing(main.connect()) as db, db:
        db.execute("insert into jobs(kind,raw) values('csv',?)", (raw,))
    before = snapshot()
    old = main.store
    importlib.reload(main)
    assert before == snapshot()
    with main.closing(main.connect()) as db, db:
        db.execute("insert into runs(origin) values('new')")
    try:
        with main.closing(old.connect()) as db, db:
            db.execute("insert into runs(origin) values('stale')")
    except main.sqlite3.OperationalError:
        assert old.broken
    else:
        raise AssertionError("Stale writer accepted")
    print("Restart, binary chunks and stale writer checks passed")
    import sqlite3
    from pathlib import Path
    from import_sqlite import migrate
    source = Path(test_app.temp.name) / "sample.sqlite3"
    with main.closing(sqlite3.connect(source)) as copy:
        main.store.db.backup(copy)
    os.environ["PULSE_DYNAMO_TABLE"] = "MigrationTest"
    boto3.resource("dynamodb").create_table(
        TableName="MigrationTest", BillingMode="PAY_PER_REQUEST",
        KeySchema=[dict(AttributeName="pk",KeyType="HASH")],
        AttributeDefinitions=[dict(AttributeName="pk",AttributeType="S")])
    expected = snapshot()
    importlib.reload(main)
    migrate(main.store, source)
    importlib.reload(main)
    assert snapshot() == expected
    try:
        migrate(main.store, source)
    except ValueError:
        pass
    else:
        raise AssertionError("Nonempty target accepted")
    print("SQLite copy and overwrite protection passed")
