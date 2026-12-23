"""Single-worker DynamoDB persistence for the PulseLens in-memory SQL engine."""
import base64
import json
import logging
import sqlite3
import threading
import uuid
import zlib

TABLES = ("feedback", "runs", "jobs", "feeds", "archive", "seen",
          "arrivals", "rejected", "feelings", "notices")
CHUNK = 300_000


def encode(value):
    if isinstance(value, bytes):
        return {"binary": base64.b64encode(value).decode("ascii")}
    raise TypeError(type(value).__name__)


def decode(value):
    return base64.b64decode(value["binary"], validate=True)


def keys(name, version):
    for i in range(version["count"]):
        yield {"pk": f"{name}/{version['id']}/{i}"}


class Store:
    def __init__(self, table):
        self.table = table
        self.lock = threading.Lock()
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.broken = False
        self.ready = False

    def connect(self):
        self.lock.acquire()
        if self.broken:
            self.lock.release()
            raise sqlite3.OperationalError("Restart required to reload DynamoDB")
        return Session(self)

    def restore(self):
        db = self.db
        head = self.table.get_item(Key={"pk": "head"}, ConsistentRead=True).get("Item")
        self.rev = head["revision"] if head else None
        self.parts = json.loads(head["manifest"]) if head else {}
        if not self.parts.keys() <= set(TABLES):
            raise ValueError("Unrecognized PulseLens schema")
        trigger = db.execute("SELECT sql FROM sqlite_master WHERE name='track_insert'").fetchone()[0]
        db.execute("DROP TRIGGER track_insert")
        with db:
            for name, version in self.parts.items():
                packed = b"".join(bytes(self.table.get_item(Key=k, ConsistentRead=True)
                                        ["Item"]["data"]) for k in keys(name, version))
                columns, rows = json.loads(zlib.decompress(packed), object_hook=decode)
                if columns != [r[1] for r in db.execute(f"pragma table_info({name})")]:
                    raise ValueError("Incompatible column layout for " + name)
                params = ",".join("?" for _ in columns)
                db.executemany(f"INSERT INTO {name} VALUES ({params})", rows)
            db.execute(trigger)
            db.execute("CREATE TEMP TABLE dirty(name TEXT PRIMARY KEY)")
            for name in TABLES:
                for op in ("INSERT", "UPDATE", "DELETE"):
                    db.execute(f"""CREATE TEMP TRIGGER changed_{name}_{op} AFTER {op} ON {name}
                        BEGIN INSERT INTO dirty VALUES('{name}') ON CONFLICT DO NOTHING; END""")
        self.ready = True

    def publish(self):
        dirty = [r[0] for r in self.db.execute("SELECT name FROM dirty")]
        if not dirty:
            return
        revision = uuid.uuid4().hex
        parts = self.parts.copy()
        previous = []
        for name in dirty:
            if name in parts:
                previous.extend(keys(name, parts[name]))
            cursor = self.db.execute(f"SELECT * FROM {name} ORDER BY rowid")
            payload = ([c[0] for c in cursor.description], [tuple(row) for row in cursor])
            packed = zlib.compress(json.dumps(payload, default=encode, allow_nan=False).encode())
            version = parts[name] = {"id": revision, "count": (len(packed)+CHUNK-1)//CHUNK}
            with self.table.batch_writer() as batch:
                for i, key in enumerate(keys(name, version)):
                    batch.put_item(Item={**key, "data": packed[i*CHUNK:(i+1)*CHUNK]})
        condition = {"ConditionExpression": "attribute_not_exists(pk)"}
        if self.rev:
            condition = {"ConditionExpression": "revision = :old",
                         "ExpressionAttributeValues": {":old": self.rev}}
        # Publish all changed tables together only after their chunks are durable.
        self.table.put_item(Item={"pk": "head", "revision": revision,
                                  "manifest": json.dumps(parts)}, **condition)
        self.rev, self.parts = revision, parts
        self.db.execute("DELETE FROM dirty")
        if previous:
            try:
                with self.table.batch_writer() as batch:
                    for key in previous:
                        batch.delete_item(Key=key)
            except Exception:
                logging.warning("Old DynamoDB chunks need cleanup")


class Session:
    def __init__(self, store):
        self.store = store

    def __getattr__(self, name):
        return getattr(self.store.db, name)

    def __enter__(self):
        return self

    def commit(self):
        try:
            if self.store.ready:
                self.store.publish()
            self.store.db.commit()
        except Exception as exc:
            self.store.broken = True
            self.store.db.rollback()
            raise sqlite3.OperationalError("DynamoDB write failed, restart required") from exc

    def __exit__(self, kind, value, traceback):
        if kind is None:
            self.commit()
        else:
            self.rollback()

    def close(self):
        try:
            self.rollback()
        finally:
            self.store.lock.release()
