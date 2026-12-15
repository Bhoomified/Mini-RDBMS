"""Condition-based shared and exclusive lock manager."""

from __future__ import annotations

import threading
import time

from mini_rdbms.common.errors import DeadlockError, TransactionError

from .transaction import Transaction, TransactionState
from .wait_for_graph import WaitForGraph


class LockManager:
    """Coordinate S/X locks without busy waiting."""

    def __init__(self) -> None:
        self._condition = threading.Condition(threading.RLock())
        self.waiting = {}
        self.last_deadlock = None
        self._shared: dict[str, set[int]] = {}
        self._exclusive: dict[str, int] = {}
        self._graph = WaitForGraph()
        self._victim_handler = None

    def set_victim_handler(self, handler) -> None:
        """Register a callback invoked outside the condition for deadlock victims."""
        self._victim_handler = handler

    def acquire_shared(self, transaction: Transaction, resource: str) -> None:
        self._acquire(transaction, resource, exclusive=False)

    def acquire_exclusive(self, transaction: Transaction, resource: str) -> None:
        self._acquire(transaction, resource, exclusive=True)

    def snapshot(self) -> dict:
        """What is locked right now and who is waiting (for demos and the GUI).

        {"locks": {"table:accounts": {"mode": "X", "holders": [1]}},
         "waits": {2: [1]}}      means transaction 2 waits for transaction 1
        """
        with self._condition:
            locks = {}
            for resource, holder in self._exclusive.items():
                locks[resource] = {"mode": "X", "holders": [holder]}
            for resource, holders in self._shared.items():
                if resource not in locks and holders:
                    locks[resource] = {"mode": "S", "holders": sorted(holders)}
            waits = {waiter: sorted(holders) for waiter, holders in self._graph.edges().items()}
            return {"locks": dict(sorted(locks.items())), "waits": waits}

    def release_all(self, transaction: Transaction) -> None:
        with self._condition:
            for resource, holder in list(self._exclusive.items()):
                if holder == transaction.transaction_id:
                    del self._exclusive[resource]
            for resource, holders in list(self._shared.items()):
                holders.discard(transaction.transaction_id)
                if not holders:
                    del self._shared[resource]
            transaction.locks.clear()
            self.waiting.pop(transaction.transaction_id, None)
            self._graph.remove_wait(transaction.transaction_id)
            self._graph.remove_holder(transaction.transaction_id)
            self._condition.notify_all()

    def _acquire(self, transaction: Transaction, resource: str, exclusive: bool) -> None:
        deadline = time.monotonic() + 3
        while True:
            victim_id = None
            with self._condition:
                if transaction.state != TransactionState.ACTIVE:
                    raise DeadlockError(f"transaction {transaction.transaction_id} is no longer active")
                holders = self._holders(resource, transaction.transaction_id)
                if not exclusive:
                    holders.intersection_update({self._exclusive.get(resource)})
                self._graph.remove_wait(transaction.transaction_id)
                if not holders or (
                    not exclusive and self._exclusive.get(resource) == transaction.transaction_id
                ):
                    if exclusive:
                        transaction.locks.discard((resource, "S"))
                        self._exclusive[resource] = transaction.transaction_id
                        self._shared.get(resource, set()).discard(transaction.transaction_id)
                    elif self._exclusive.get(resource) == transaction.transaction_id:
                        return
                    else:
                        self._shared.setdefault(resource, set()).add(transaction.transaction_id)
                    transaction.locks.add((resource, "X" if exclusive else "S"))
                    self.waiting.pop(transaction.transaction_id, None)
                    return
                self.waiting[transaction.transaction_id] = resource
                for holder in holders:
                    self._graph.add_wait(transaction.transaction_id, holder)
                if self._graph.has_cycle():
                    cycle = self._graph.cycle_nodes()
                    victim_id = max(cycle)
                    self.last_deadlock = dict(cycle=sorted(cycle), victim=victim_id)
                    self._graph.remove_wait(victim_id)
                else:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        self._graph.remove_wait(transaction.transaction_id)
                        self.waiting.pop(transaction.transaction_id, None)
                        raise TransactionError(f"lock timeout on {resource}")
                    self._condition.wait(remaining)
            if victim_id is not None:
                if self._victim_handler is not None:
                    self._victim_handler(victim_id)
                if victim_id == transaction.transaction_id:
                    raise DeadlockError(
                        f"transaction {transaction.transaction_id} aborted as deadlock victim"
                    )

    def _holders(self, resource: str, transaction_id: int) -> set[int]:
        holders = set(self._shared.get(resource, set()))
        if resource in self._exclusive:
            holders.add(self._exclusive[resource])
        holders.discard(transaction_id)
        return holders
