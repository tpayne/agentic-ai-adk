"""Configuration helpers.

Values are looked up in this order:

1. An environment variable with the same name (so Docker / Cloud Run / Agent
   Engine deployments can configure the agent without editing files).
2. ``resources/app.properties`` next to the ``adk`` package (or the file named
   by the ``APP_PROPERTIES`` environment variable).
"""

import logging
import os
import re
from pathlib import Path

from jproperties import Properties

logger = logging.getLogger(__name__)

_DEFAULT_PROPERTIES_FILE = Path(__file__).resolve().parent.parent / "resources" / "app.properties"

_config = Properties()
_is_initialized = False


def load_properties(prop_file: str | os.PathLike) -> bool:
    """Loads properties from a file into the global config object."""
    try:
        with open(prop_file, "rb") as config_file:
            _config.load(config_file, "utf-8")
        logger.debug("Properties loaded from %s", prop_file)
        return True
    except OSError as err:
        # Not fatal: deployments may configure everything through env vars.
        logger.debug("Properties file not loaded (%s): %s", prop_file, err)
        return False


def dump_config_contents() -> None:
    """Logs all key-value pairs from the global config object."""
    _ensure_loaded()
    for key, value in _config.items():
        logger.info("%s: %s", key, value.data)


def _ensure_loaded() -> None:
    global _is_initialized
    if not _is_initialized:
        load_properties(os.getenv("APP_PROPERTIES", _DEFAULT_PROPERTIES_FILE))
        # Only try once, whether or not the file exists.
        _is_initialized = True


def getValue(keyString: str, default: str | None = None) -> str | None:
    """Retrieves a config value: environment variable first, then properties file."""
    key = getKey(keyString)
    env_value = os.getenv(key)
    if env_value is not None and env_value != "":
        return env_value

    _ensure_loaded()
    value = _config.get(key)
    if value is not None and value.data != "":
        return value.data
    return default


def getBool(keyString: str, default: bool = False) -> bool:
    """Retrieves a config value as a boolean ("true"/"1"/"yes" are true)."""
    value = getValue(keyString)
    if value is None:
        return default
    return value.strip().lower() in ("true", "1", "yes", "on")


def getKey(keyString: str) -> str:
    """Normalizes a key string (drops any non-word characters)."""
    return re.sub(r"\W+", "", keyString)
