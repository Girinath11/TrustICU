"""Keeps open dashboard WebSockets, grouped by hospital."""
from __future__ import annotations

import asyncio
import json
from collections import defaultdict

from fastapi import WebSocket


class Hub:
    def __init__(self) -> None:
        self._clients: dict[int, set[WebSocket]] = defaultdict(set)

    def add(self, hospital_id: int, ws: WebSocket) -> None:
        self._clients[hospital_id].add(ws)

    def remove(self, hospital_id: int, ws: WebSocket) -> None:
        self._clients[hospital_id].discard(ws)

    async def broadcast(self, hospital_id: int, events: list[dict]) -> None:
        if not events or not self._clients[hospital_id]:
            return
        text = json.dumps({"events": events}, default=str)
        dead = []
        for ws in list(self._clients[hospital_id]):
            try:
                await asyncio.wait_for(ws.send_text(text), timeout=2)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.remove(hospital_id, ws)


hub = Hub()
