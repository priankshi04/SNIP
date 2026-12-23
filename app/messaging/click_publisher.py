"""
The redirect's side of the click pipeline.

``submit(envelope)`` publishes ``click.recorded`` with publisher confirms and never
raises: the redirect must answer 302 whatever the broker is doing.

If RabbitMQ is unreachable the event goes into a bounded local buffer (1,000 events)
and a small background thread re-publishes it, oldest first, once the broker is back.
After a failed publish the broker is treated as down for a few seconds, so a dead
broker costs the first redirect a short timeout and the rest nothing. When the buffer
is full the new click is dropped, logged and counted (``stats()["dropped"]``).
"""
import logging
import threading
import time
from collections import deque

from app.core.config import settings
from app.messaging.publisher import publish_click

logger = logging.getLogger("SNIP.clicks")

BROKER_RETRY_SECONDS = 3.0
FLUSH_POLL_SECONDS = 1.0

_lock = threading.Lock()
_buffer: deque = deque()
_down_until = 0.0
_dropped = 0
_published = 0
_flusher: threading.Thread | None = None


def stats() -> dict:
    with _lock:
        return {"buffered": len(_buffer), "dropped": _dropped, "published": _published,
                "broker_down": time.monotonic() < _down_until}


def reset() -> None:
    #Forget everything (tests).
    global _down_until, _dropped, _published
    with _lock:
        _buffer.clear()
        _down_until = 0.0
        _dropped = 0
        _published = 0


def _mark_down() -> None:
    global _down_until
    with _lock:
        _down_until = time.monotonic() + BROKER_RETRY_SECONDS


def _buffer_add(envelope: dict) -> None:
    global _dropped
    with _lock:
        if len(_buffer) >= settings.CLICK_BUFFER_SIZE:
            _dropped += 1
            dropped = _dropped
        else:
            _buffer.append(envelope)
            dropped = None
    if dropped is not None:
        logger.error("click buffer full (%s): click %s dropped, %s dropped so far",
                     settings.CLICK_BUFFER_SIZE, envelope["event_id"], dropped)
    _ensure_flusher()


def _try_publish(envelope: dict) -> bool:
    global _published
    try:
        publish_click(envelope)
    except Exception as exc:                                    # broker down, refused, timeout
        logger.warning("click publish failed (%s); buffering", type(exc).__name__)
        _mark_down()
        return False
    with _lock:
        _published += 1
    return True


def flush_buffer() -> int:
    #Re-publish buffered clicks, oldest first, stopping at the first failure.
    sent = 0
    while True:
        with _lock:
            if not _buffer:
                return sent
            envelope = _buffer.popleft()
        if not _try_publish(envelope):
            with _lock:
                _buffer.appendleft(envelope)
            return sent
        sent += 1


def submit(envelope: dict) -> str:
    #Returns 'published' or 'buffered'. Never raises.
    try:
        with _lock:
            down = time.monotonic() < _down_until
            backlog = bool(_buffer)
        if down:
            _buffer_add(envelope)
            return "buffered"
        if backlog:                                             # keep order: older clicks first
            flush_buffer()
        if _try_publish(envelope):
            return "published"
        _buffer_add(envelope)
        return "buffered"
    except Exception:                                           # a click must never break a redirect
        logger.exception("click submit failed unexpectedly")
        return "buffered"


def _flush_loop() -> None:
    global _flusher
    while True:
        time.sleep(FLUSH_POLL_SECONDS)
        with _lock:
            if not _buffer:
                _flusher = None
                return
            wait = _down_until - time.monotonic()
        if wait > 0:
            continue
        flush_buffer()


def _ensure_flusher() -> None:
    global _flusher
    with _lock:
        if _flusher is not None and _flusher.is_alive():
            return
        _flusher = threading.Thread(target=_flush_loop, name="click-buffer-flusher", daemon=True)
        _flusher.start()
