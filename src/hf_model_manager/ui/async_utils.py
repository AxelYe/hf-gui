"""Tiny helpers to run blocking work off the GUI thread."""
from __future__ import annotations

import shiboken6
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal


class _Signals(QObject):
    succeeded = Signal(object)
    failed = Signal(object)
    finished = Signal()


class _Worker(QRunnable):
    def __init__(self, fn, on_success, on_error, on_finished, owner):
        super().__init__()
        self.setAutoDelete(True)
        self._fn = fn
        self._owner = owner
        self.signals = _Signals()
        self.signals.succeeded.connect(lambda result: _call(on_success, owner, result))
        self.signals.failed.connect(lambda error: _call(on_error, owner, error))
        self.signals.finished.connect(lambda: _finish(self, on_finished, owner))
        self._alive = True

    def run(self) -> None:
        try:
            result = self._fn()
        except Exception as exc:  # noqa: BLE001 - delivered to the GUI callback
            try:
                self.signals.failed.emit(exc)
            finally:
                self.signals.finished.emit()
            return
        try:
            self.signals.succeeded.emit(result)
        finally:
            self.signals.finished.emit()


_ACTIVE: set[_Worker] = set()


def _call(callback, owner, value) -> None:
    if callback is None:
        return
    if owner is not None and not shiboken6.isValid(owner):
        return
    callback(value)


def _finish(worker: _Worker, on_finished, owner) -> None:
    _ACTIVE.discard(worker)
    if on_finished is not None and (owner is None or shiboken6.isValid(owner)):
        on_finished()


def run_async(fn, on_success=None, on_error=None, on_finished=None, owner=None) -> None:
    """Execute `fn` in the global thread pool and deliver the result on the GUI thread.

    `owner` is an optional QObject; callbacks are skipped if it was destroyed.
    """
    worker = _Worker(fn, on_success, on_error, on_finished, owner)
    _ACTIVE.add(worker)
    QThreadPool.globalInstance().start(worker)


def configure_pool(max_threads: int = 16) -> None:
    pool = QThreadPool.globalInstance()
    if pool.maxThreadCount() < max_threads:
        pool.setMaxThreadCount(max_threads)
