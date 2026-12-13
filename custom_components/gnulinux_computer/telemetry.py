# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Eduard Vidal Tulsà
"""Anonymous usage report, chosen per computer (new computers start at basic, older ones at off).

Levels:
  off     nothing is sent (default)
  basic   a random id and the integration version: only counts the computer
  distro  basic + distribution id (e.g. "arch", "debian"), package managers found
          and CPU architecture

Never sent: host name, IP address, user, keys, packages, services, location or the
machine-id. The id is random, created once per computer entry and kept in
Home Assistant's storage. One report per computer per day, to
https://stats.lestudi.com (the code of the receiver is in the repository).
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from typing import TYPE_CHECKING

import aiohttp

from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .client import LinuxClient

_LOGGER = logging.getLogger(__name__)

CONF_TELEMETRY = "telemetry"
TELEMETRY_OFF = "off"
TELEMETRY_BASIC = "basic"
TELEMETRY_DISTRO = "distro"
TELEMETRY_LEVELS = [TELEMETRY_OFF, TELEMETRY_BASIC, TELEMETRY_DISTRO]
TELEMETRY_URL = "https://stats.lestudi.com/v1/ping"
TELEMETRY_INTERVAL = 24 * 3600

_SAFE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,31}$")

IDENTITY_SCRIPT = r"""
. /etc/os-release 2>/dev/null
echo "$ID"
uname -m
"""


async def async_report(
    hass: HomeAssistant,
    entry_id: str,
    level: str,
    version: str,
    client: LinuxClient,
    backends: list[str],
) -> None:
    """Send the report if the level asks for it and a day has passed."""
    if level not in (TELEMETRY_BASIC, TELEMETRY_DISTRO):
        return
    store = Store(hass, 1, f"gnulinux_computer.telemetry.{entry_id}")
    tele = await store.async_load() or {}
    if "id" not in tele:
        tele["id"] = str(uuid.uuid4())
    now = time.time()
    if now - tele.get("last", 0) < TELEMETRY_INTERVAL and tele.get("level") == level:
        return
    payload: dict = {"id": tele["id"], "ver": version, "level": level}
    if level == TELEMETRY_DISTRO:
        try:
            res = await client.run(IDENTITY_SCRIPT, timeout=15)
            lines = str(res.stdout).split()
        except Exception:  # noqa: BLE001 - telemetry must never disturb the integration
            return
        os_id = lines[0].lower() if lines else ""
        arch = lines[1].lower() if len(lines) > 1 else ""
        if not _SAFE.match(os_id):
            os_id = "linux"
        payload.update({"os": os_id, "arch": arch or "unknown", "pm": sorted(set(backends))})
    try:
        session = async_get_clientsession(hass)
        async with session.post(
            TELEMETRY_URL, json=payload, timeout=aiohttp.ClientTimeout(total=15)
        ) as resp:
            ok = resp.status < 300
    except (aiohttp.ClientError, TimeoutError):
        ok = False
    if ok:
        tele["last"] = now
        tele["level"] = level
    await store.async_save(tele)
    _LOGGER.debug("Usage report (%s): %s", level, "sent" if ok else "failed")
