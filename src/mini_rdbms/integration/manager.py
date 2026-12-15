"""One shared handle per local database. Closing a tab releases its lease."""

import re
import threading
from pathlib import Path

from .database import Database
from .session import Session


class DatabaseManager:
    def __init__(self, directory):
        self.root = Path(directory).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.handles = {}
        self.lock = threading.Lock()

    def path(self, name):
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,47}", name):
            raise ValueError("use a database identifier of up to 48 characters")
        path = self.root / (name + ".db")
        for suffix in ("", ".wal", ".lock"):
            if Path(str(path) + suffix).is_symlink():
                raise ValueError("symbolic links are not supported")
        return path

    def names(self):
        names = []
        for path in self.root.glob("*.db"):
            try:
                if self.path(path.stem).is_file():
                    names.append(path.stem)
            except ValueError:
                continue
        return sorted(names)

    def open(self, name, create=False):
        path = self.path(name)
        with self.lock:
            if create and (name in self.handles or path.exists() or Path(str(path) + ".wal").exists()):
                raise ValueError("database already exists")
            if name not in self.handles:
                if not create and not path.is_file():
                    raise ValueError("unknown database")
                database = Database(str(path))
                if create:
                    database.persist()
                self.handles[name] = (database, 0)
            db, users = self.handles[name]
            self.handles[name] = (db, users + 1)
            return Session(db)

    def release(self, name, session):
        session.close()
        with self.lock:
            db, users = self.handles[name]
            if users == 1:
                db.close()
                del self.handles[name]
            else:
                self.handles[name] = (db, users - 1)
