"""
Background delivery of tracked events to the hosted StackSense API.
"""

import atexit
import threading
import weakref
from collections import deque
from typing import Any, Dict

from stacksense.logger.logger import get_logger

MAX_QUEUED_EVENTS = 10_000
MAX_BACKOFF_SECONDS = 60.0
SEND_TIMEOUT_SECONDS = 10.0
EXIT_TIMEOUT_SECONDS = 5.0


# Every sender still open, so one exit hook can flush them all without keeping them alive.
_open_senders = weakref.WeakSet()


def close_all() -> None:
    """Close every open sender. Runs at interpreter exit."""
    for sender in list(_open_senders):
        sender.close()


atexit.register(close_all)


def _should_retry(status: int) -> bool:
    # 0 means no response at all (network error or timeout).
    return status == 0 or status in (408, 429) or status >= 500


class EventSender:
    """
    Queues events and POSTs them in batches from a daemon thread.

    A batch goes out every `interval` seconds, or as soon as `batch_size` events are
    waiting. Failed batches are retried with exponential backoff. Nothing here raises
    into the caller, and the caller never waits on the network except in flush()/close().
    """

    def __init__(self, api_client, batch_size: int = 100, interval: float = 5.0, debug=False):
        self.api_client = api_client
        self.batch_size = batch_size
        self.interval = interval
        self.logger = get_logger(__name__, debug=debug)

        self._queue: deque = deque()
        self._queue_lock = threading.Lock()
        self._send_lock = threading.Lock()  # one batch in flight at a time
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        self._failures = 0
        self.dropped = 0
        _open_senders.add(self)

    def send(self, event: Dict[str, Any]) -> None:
        """Queue one event. Returns immediately."""
        with self._queue_lock:
            if len(self._queue) >= MAX_QUEUED_EVENTS:
                # The API has been unreachable for a while; keep the newest events.
                self._queue.popleft()
                self.dropped += 1
            self._queue.append(event)
            full = len(self._queue) >= self.batch_size
            if self._thread is None and not self._stop.is_set():
                self._thread = threading.Thread(
                    target=self._run, name="stacksense-sender", daemon=True
                )
                self._thread.start()
        if full:
            self._wake.set()

    def pending(self) -> int:
        with self._queue_lock:
            return len(self._queue)

    def flush(self, timeout: float = SEND_TIMEOUT_SECONDS) -> None:
        """Send everything queued now. Stops at the first failed batch, which stays queued."""
        while self._send_batch(timeout):
            pass

    def close(self) -> None:
        """Stop the background thread and make one last attempt to send what is queued."""
        _open_senders.discard(self)
        self._stop.set()
        self._wake.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(EXIT_TIMEOUT_SECONDS)
        self.flush(timeout=EXIT_TIMEOUT_SECONDS)
        if self.pending():
            self.logger.warning(f"StackSense: {self.pending()} events were not sent")

    def _run(self) -> None:
        while True:
            if self._failures:
                # Back off on errors even if more events arrive in the meantime.
                backoff = min(self.interval * 2**self._failures, MAX_BACKOFF_SECONDS)
                stopping = self._stop.wait(backoff)
            else:
                self._wake.wait(self.interval)
                self._wake.clear()
                stopping = self._stop.is_set()
            if stopping:
                return
            while self._send_batch(SEND_TIMEOUT_SECONDS):
                pass

    def _send_batch(self, timeout: float) -> bool:
        """Send up to batch_size events. Returns whether to keep going."""
        with self._send_lock:
            with self._queue_lock:
                count = min(self.batch_size, len(self._queue))
                batch = [self._queue.popleft() for _ in range(count)]
            if not batch:
                return False

            try:
                status = self.api_client.post_events(batch, timeout=timeout)
            except Exception as e:  # never let a bug here reach user code
                self.logger.warning(f"StackSense: dropping {len(batch)} events: {e}")
                return True

            if 200 <= status < 300:
                self._failures = 0
                return True
            if _should_retry(status):
                with self._queue_lock:
                    room = MAX_QUEUED_EVENTS - len(self._queue)
                    self.dropped += max(len(batch) - room, 0)
                    self._queue.extendleft(reversed(batch[: max(room, 0)]))
                self._failures += 1
                return False
            # 4xx such as a bad or revoked key: retrying will not help.
            self.dropped += len(batch)
            return True
