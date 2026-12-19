# -*- coding: utf-8 -*-
"""Minimal in-process event bus with SSE fan-out."""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, AsyncIterator


@dataclass
class Event:
    topic: str
    data: dict[str, Any]
    seq: int


class EventBus:
    def __init__(self) -> None:
        self._subscribers: dict[str, list[asyncio.Queue]] = defaultdict(list)
        self._lock = asyncio.Lock()
        self._seq = 0
        self._history: list[Event] = []

    async def publish(self, topic: str, data: dict[str, Any]) -> Event:
        async with self._lock:
            self._seq += 1
            event = Event(topic=topic, data=data, seq=self._seq)
            self._history.append(event)
            if len(self._history) > 500:
                self._history.pop(0)
            targets: list[asyncio.Queue] = []
            targets.extend(list(self._subscribers.get(topic, [])))
            targets.extend(list(self._subscribers.get("*", [])))
        for queue in targets:
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                try:
                    queue.get_nowait()
                except Exception:
                    pass
                try:
                    queue.put_nowait(event)
                except Exception:
                    pass
        return event

    def subscribe(self, topic: str = "*") -> AsyncIterator[Event]:
        return self._stream(topic)

    async def _stream(self, topic: str) -> AsyncIterator[Event]:
        queue: asyncio.Queue = asyncio.Queue(maxsize=100)
        async with self._lock:
            self._subscribers[topic].append(queue)
        try:
            while True:
                yield await queue.get()
        finally:
            async with self._lock:
                try:
                    self._subscribers[topic].remove(queue)
                except ValueError:
                    pass

    async def sse(self, last_event_id: int | None = None) -> AsyncIterator[str]:
        if last_event_id is not None:
            async with self._lock:
                for ev in self._history:
                    if ev.seq > last_event_id:
                        yield self._format(ev)
        async for ev in self.subscribe("*"):
            yield self._format(ev)

    @staticmethod
    def _format(ev: Event) -> str:
        payload = json.dumps({"topic": ev.topic, **ev.data}, ensure_ascii=False)
        return f"id: {ev.seq}\nevent: {ev.topic}\ndata: {payload}\n\n"
