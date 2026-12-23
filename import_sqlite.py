"""One-time copy into an empty PulseLens DynamoDB table."""
import os
import sqlite3
import sys
from pathlib import Path
from contextlib import closing
from dynamo_store import TABLES


def migrate(store, source):
    if store is None or store.rev is not None:
        raise ValueError("Choose an empty, dedicated DynamoDB table")
    with closing(sqlite3.connect(source.resolve(strict=True).as_uri()+"?mode=ro", uri=True)) as src:
        src.execute("BEGIN")
        with closing(store.connect()) as dst, dst:
            dst.execute("BEGIN")
            trigger = dst.execute("SELECT sql FROM sqlite_master WHERE name='track_insert'").fetchone()[0]
            dst.execute("DROP TRIGGER track_insert")
            for name in TABLES:
                rows = src.execute(f"SELECT * FROM {name} ORDER BY rowid")
                if [c[0] for c in rows.description] != [r[1] for r in dst.execute(f"pragma table_info({name})")]:
                    raise ValueError("Incompatible source schema for " + name)
                args = ",".join("?" for _ in rows.description)
                dst.executemany(f"INSERT INTO {name} VALUES ({args})", rows)
            dst.execute(trigger)


if __name__ == "__main__":
    if len(sys.argv) != 2 or not os.environ.get("PULSE_DYNAMO_TABLE"):
        sys.exit("Set PULSE_DYNAMO_TABLE and provide a source SQLite path")
    import main
    migrate(main.store, Path(sys.argv[1]))
    print("Copy completed. Source retained.")
