"""Database facade combining catalog, storage, and transactions."""

from __future__ import annotations

import os
import tempfile
import fcntl
from contextlib import contextmanager

from mini_rdbms.storage.catalog import Catalog
from mini_rdbms.storage.storage_engine import StorageEngine
from mini_rdbms.storage.wal import BEGIN, COMMIT, PAGE_IMAGE, WriteAheadLog
from mini_rdbms.storage.page import PAGE_SIZE

from mini_rdbms.common.errors import StorageError
from mini_rdbms.transactions.transaction_manager import TransactionManager


class Database:
    """Own shared database components for multiple sessions."""

    def __init__(self, path: str | None = None) -> None:
        self.path = os.fspath(path) if path else None
        self.catalog = Catalog()
        self.storage = StorageEngine()
        self.wal = WriteAheadLog(f"{path}.wal") if path else None
        from mini_rdbms.optimizer.index_manager import IndexManager

        self.indexes = IndexManager()
        self.closed = False
        self.transactions = TransactionManager(lambda: self.indexes.rebuild_all(self.storage))
        if self.path:
            with self._file_lock():
                self._recover_wal()
                self.storage.load(self.path)
                self.version = self._version()
            for schema in self.storage.schemas():
                self.catalog.create_table(schema)
            for index in self.storage.loaded_indexes:
                self.catalog.create_index(index)
                self.indexes.create(index.name, index.index_type, index.table_name, index.column_name)
                for record_id, row in self.storage.scan(index.table_name):
                    self.indexes.insert(index.name, row[index.column_name], record_id)

    @contextmanager
    def _file_lock(self):
        # Serialize recovery and publication across cooperating POSIX processes.
        with open(self.path + ".lock", "a") as file:
            try:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise StorageError("database file busy, retry the operation") from None
            yield

    def _version(self):
        if os.path.exists(self.path):
            stat = os.stat(self.path)
            return stat.st_ino, stat.st_mtime_ns

    def close(self):
        with self.transactions.guard:
            for tx in list(self.transactions._transactions.values()):
                self.transactions.rollback(tx)
            self.closed = True

    def persist(self, failure_stage=None, owner=None):
        if not self.path:
            return
        with self.transactions.guard, self._file_lock():
            if self.closed or self.version != self._version():
                raise StorageError("closed or stale database, reopen before writing")
            if any(t.write_set and t is not owner for t in self.transactions._transactions.values()):
                raise StorageError("another transaction has pending changes")
            if os.path.exists(self.wal.path) and os.path.getsize(self.wal.path):
                raise StorageError("pending WAL, reopen for recovery")
            try:
                self._publish(failure_stage, owner.transaction_id if owner else 0)
                self.version = self._version()
            except Exception:
                self.closed = True
                raise

    def _sync_directory(self):
        fd = os.open(os.path.dirname(self.path) or ".", os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _publish(self, failure_stage, txid):
        directory = os.path.dirname(self.path) or "."
        fd, temporary_path = tempfile.mkstemp(prefix=".minirdb-", dir=directory)
        os.close(fd)
        try:
            self.storage.save(temporary_path, self.catalog.indexes())
            with open(temporary_path, "rb") as file:
                image = file.read()
            self.wal.append(txid, BEGIN, b"")
            for page_id in range(0, len(image), PAGE_SIZE):
                page = image[page_id : page_id + PAGE_SIZE]
                self.wal.append(
                    txid, PAGE_IMAGE, page.ljust(PAGE_SIZE, b"\x00"), page_id=page_id // PAGE_SIZE
                )
            self.wal.append(txid, COMMIT, b"")
            self._sync_directory()
            if failure_stage == "after_wal":
                raise StorageError("injected failure after WAL commit")

            os.replace(temporary_path, self.path)
            self._sync_directory()
            if failure_stage == "after_replace":
                raise StorageError("injected failure after database replace")
            self.wal.clear()
        finally:
            if os.path.exists(temporary_path):
                os.remove(temporary_path)

    def _recover_wal(self):
        pages = self.wal.recover_pages()
        if pages:
            if any(i != page for i, (_, page, _) in enumerate(pages)):
                raise StorageError("invalid WAL page sequence")
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path) or ".")
            try:
                with os.fdopen(fd, "wb") as file:
                    for _, _, payload in pages:
                        file.write(payload)
                    file.flush()
                    os.fsync(file.fileno())
                StorageEngine().load(tmp)
                os.replace(tmp, self.path)
                self._sync_directory()
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)
        if os.path.exists(self.wal.path):
            self.wal.clear()

    def inspect(self, owner=None, section="schema"):
        from dataclasses import asdict

        with self.transactions.guard:
            indexes = [asdict(i) for i in self.catalog.indexes()]
            if section == "schema":
                return dict(tables=[asdict(t) for t in self.catalog.list_tables()], indexes=indexes)
            if any(tx.write_set and tx is not owner for tx in self.transactions._transactions.values()):
                raise StorageError("inspection unavailable while another session has pending writes")
            if section == "indexes":
                return dict(
                    indexes=[dict(**i, nodes=self.indexes.get(i["name"]).inspect()) for i in indexes]
                )
            size = os.path.getsize(self.path) if self.path and os.path.exists(self.path) else 0
            return dict(
                file_bytes=size,
                physical_pages=size // PAGE_SIZE,
                page_size=PAGE_SIZE,
                tables=self.storage.inspect(),
                wal=self.wal.inspect() if self.wal else None,
            )
