# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Eduard Vidal Tulsà
"""Text built in code, in the language Home Assistant is set to.

Home Assistant's translation files have no place for notifications, release
notes or error messages built this way, so they live in messages/<language>.json.
"""

from __future__ import annotations

import json
from pathlib import Path

from homeassistant.core import HomeAssistant

# Read once, on import (Home Assistant imports integrations outside the event loop).
_MESSAGES = {
    path.stem: json.loads(path.read_text(encoding="utf-8"))
    for path in (Path(__file__).parent / "messages").glob("*.json")
}


def text(hass: HomeAssistant, key: str, /, **values: object) -> str:
    """Message in the configured language, or English if we do not have it."""
    language = hass.config.language
    messages = (
        _MESSAGES.get(language) or _MESSAGES.get(language.split("-")[0]) or _MESSAGES["en"]
    )
    return messages[key].format(**values)
