"""Use real SQLite handles to verify resource cleanup on both exits."""
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from zeno import memory


class DatabaseLifetime(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.root / "zeno.db"
        self.destination = self.root / "copy.db"
        self.source.touch()
        self.enterContext(patch.object(memory,"DATA_DIR",self.root))
        self.connections = []
        connect = sqlite3.connect

        def tracked(*args, **kwargs):
            db = connect(*args,**kwargs)
            self.connections.append(db)
            self.addCleanup(db.close)
            return db

        self.enterContext(patch.object(memory.sqlite3,"connect",tracked))

    def assert_closed(self, count):
        self.assertEqual(len(self.connections),count)
        for db in self.connections:
            with self.assertRaises(sqlite3.ProgrammingError):
                db.execute("SELECT 1")

    def test_carry_over(self):
        memory._carry_over_database(self.destination)
        self.assertTrue(self.destination.is_file())
        self.assert_closed(2)

    def test_failed_destination(self):
        with self.assertRaises(sqlite3.OperationalError):
            memory._carry_over_database(self.root / "missing" / "copy.db")
        self.assert_closed(1)

    def test_failed_backup_closes_both_handles(self):
        self.source.write_bytes(b"not a database" * 1024)
        with self.assertRaises(sqlite3.DatabaseError):
            memory._carry_over_database(self.destination)
        self.assert_closed(2)

    def test_failed_initialization(self):
        with patch.object(memory, "SCHEMA", "INVALID SQL"):
            with self.assertRaises(sqlite3.OperationalError):
                memory.Memory(self.destination)
        self.assert_closed(1)

    def test_owned_until_close(self):
        db = memory.Memory(self.destination)
        self.assertEqual(db.conn.execute("SELECT 1").fetchone()[0],1)
        db.close()
        self.assert_closed(1)
