"""Transaction lifecycle coordinator."""

from __future__ import annotations

import itertools
from collections import deque
from functools import wraps


from .lock_manager import LockManager
from .transaction import Transaction
from .undo_log import UndoLog


def synchronized(method):
    @wraps(method)
    def call(self, *args, **kwargs):
        with self.guard:
            return method(self, *args, **kwargs)

    return call


class TransactionManager:
    """Create transactions and coordinate commit or rollback."""

    def __init__(self, restore_indexes=None) -> None:
        self.restore_indexes = restore_indexes
        self.lock_manager = LockManager()
        self.guard = self.lock_manager._condition
        self.events = deque(maxlen=100)
        self._ids = itertools.count(1)
        self._undo: dict[int, UndoLog] = {}
        self._transactions: dict[int, Transaction] = {}
        self.lock_manager.set_victim_handler(self._abort_victim)

    @synchronized
    def begin(self) -> Transaction:
        transaction = Transaction(next(self._ids))
        self._undo[transaction.transaction_id] = UndoLog()
        self._transactions[transaction.transaction_id] = transaction
        self.events.append((transaction.transaction_id, "ACTIVE"))
        return transaction

    @synchronized
    def undo_log(self, transaction: Transaction) -> UndoLog:
        return self._undo[transaction.transaction_id]

    @synchronized
    def commit(self, transaction: Transaction) -> None:
        transaction.commit()
        self._undo.pop(transaction.transaction_id, None)
        self._transactions.pop(transaction.transaction_id, None)
        self.events.append((transaction.transaction_id, transaction.state.value))
        self.lock_manager.release_all(transaction)

    @synchronized
    def rollback(self, transaction: Transaction) -> None:
        if transaction.transaction_id not in self._transactions:
            return
        undo = self._undo.pop(transaction.transaction_id, None)
        if undo is not None:
            undo.rollback()
        if transaction.write_set and self.restore_indexes:
            self.restore_indexes()
        transaction.abort()
        self._transactions.pop(transaction.transaction_id, None)
        self.events.append((transaction.transaction_id, transaction.state.value))
        self.lock_manager.release_all(transaction)

    @synchronized
    def _abort_victim(self, transaction_id: int) -> None:
        transaction = self._transactions.get(transaction_id)
        if transaction is not None:
            self.rollback(transaction)

    @synchronized
    def inspect(self):
        locks = self.lock_manager
        return dict(
            **locks.snapshot(),
            waiting=dict(locks.waiting),
            deadlock=locks.last_deadlock,
            events=list(self.events),
            active=[
                dict(id=i, state=t.state.value, undo=len(self._undo[i]._entries))
                for i, t in self._transactions.items()
            ],
        )
