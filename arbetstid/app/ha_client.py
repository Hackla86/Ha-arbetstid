"""Tunn klient mot Home Assistant via Supervisor-proxyn (SUPERVISOR_TOKEN).
För utveckling utanför HA kan HA_URL + HA_TOKEN sättas."""
from __future__ import annotations

import asyncio
import logging
import os

import aiohttp

_LOG = logging.getLogger(__name__)


class HAError(Exception):
    pass


class HAClient:
    def __init__(self):
        token = os.environ.get("SUPERVISOR_TOKEN")
        if token:
            self.base = "http://supervisor/core/api"
            self.ws_url = "ws://supervisor/core/websocket"
        else:
            url = os.environ.get("HA_URL", "http://homeassistant.local:8123").rstrip("/")
            token = os.environ.get("HA_TOKEN", "")
            self.base = url + "/api"
            self.ws_url = url.replace("http", "ws", 1) + "/api/websocket"
        self.token = token
        self._session: aiohttp.ClientSession | None = None

    @staticmethod
    def available() -> bool:
        return bool(os.environ.get("SUPERVISOR_TOKEN") or os.environ.get("HA_TOKEN"))

    async def _sess(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
                timeout=aiohttp.ClientTimeout(total=20),
            )
        return self._session

    async def close(self):
        if self._session:
            await self._session.close()

    async def _request(self, method: str, path: str, **kw):
        sess = await self._sess()
        try:
            async with sess.request(method, self.base + path, **kw) as resp:
                if resp.status >= 400:
                    text = (await resp.text()).strip()
                    raise HAError(f"HTTP {resp.status} från {path}" + (f": {text[:200]}" if text else ""))
                if resp.content_type == "application/json":
                    return await resp.json()
                return await resp.text()
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise HAError(f"{method} {path}: {err!s}") from err

    async def get_config(self) -> dict:
        return await self._request("GET", "/config") or {}

    async def set_state(self, entity_id: str, state, attributes: dict) -> None:
        await self._request("POST", f"/states/{entity_id}", json={"state": state, "attributes": attributes})

    async def subscribe_events(self, event_type: str, callback) -> None:
        """Lyssnar på en händelsetyp tills anslutningen bryts."""
        # Egen session utan total-timeout – anslutningen ska vara öppen länge
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_connect=15)) as sess, \
                sess.ws_connect(self.ws_url, heartbeat=30) as ws:
            msg = await ws.receive_json(timeout=10)
            if msg.get("type") == "auth_required":
                await ws.send_json({"type": "auth", "access_token": self.token})
                msg = await ws.receive_json(timeout=10)
            if msg.get("type") != "auth_ok":
                raise HAError("WebSocket-autentisering misslyckades")
            await ws.send_json({"id": 1, "type": "subscribe_events", "event_type": event_type})
            _LOG.info("Lyssnar på händelsen '%s' från Home Assistant", event_type)
            async for raw in ws:
                if raw.type != aiohttp.WSMsgType.TEXT:
                    if raw.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                        break
                    continue
                msg = raw.json()
                if msg.get("type") == "event":
                    data = (msg.get("event") or {}).get("data") or {}
                    try:
                        await callback(data)
                    except Exception:  # noqa: BLE001
                        _LOG.exception("Fel vid hantering av händelse")
