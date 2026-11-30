"""In-process Server-Sent Events hub used for live bid updates and notifications.

Why SSE instead of Socket.IO: it needs no extra dependency, works through the browser's
EventSource and is enough for one-way live updates. For multi-process deployment swap
this module for Redis pub/sub or Flask-SocketIO (same publish() interface).
"""
import json
import queue
import threading


class Hub:
    def __init__(self):
        self._subs = {}          # user_id -> set(Queue)
        self._lock = threading.Lock()

    def subscribe(self, user_id):
        q = queue.Queue(maxsize=200)
        with self._lock:
            self._subs.setdefault(user_id, set()).add(q)
        return q

    def unsubscribe(self, user_id, q):
        with self._lock:
            self._subs.get(user_id, set()).discard(q)

    def publish(self, user_ids, event, data):
        """Send to specific users; user_ids=None broadcasts to everyone connected."""
        msg = (event, json.dumps(data))
        with self._lock:
            targets = []
            for uid, qs in self._subs.items():
                if user_ids is None or uid in user_ids:
                    targets.extend(qs)
        for q in targets:
            try:
                q.put_nowait(msg)
            except queue.Full:
                pass


hub = Hub()
