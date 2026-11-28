"""Central loader for externalized JSON templates and schemas across all domains."""

import json
import logging
import os
from typing import Any, Dict

logger = logging.getLogger("ProcessArchitect.TemplateLoader")

_TEMPLATES_DIR = os.path.join(os.path.dirname(__file__), "templates")
_GCP_TEMPLATES_DIR = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__),
        "../../../../../samples/GCP/ProcessEngineering/process_agents/templates",
    )
)


def load_template_file(filename: str, fallback_data: Dict[str, Any]) -> Dict[str, Any]:
    """Loads a JSON template file by name from schema/templates/ or GCP templates/,
    falling back to fallback_data if not found or corrupted."""
    for directory in (_TEMPLATES_DIR, _GCP_TEMPLATES_DIR):
        candidate = os.path.join(directory, filename)
        if os.path.isfile(candidate):
            try:
                with open(candidate, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.warning("Could not load template from %s: %s", candidate, e)
    return json.loads(json.dumps(fallback_data))


def load_schema_file(filename: str) -> Dict[str, Any]:
    """Loads a JSON schema file by name from schema/templates/ or GCP templates/."""
    for directory in (_TEMPLATES_DIR, _GCP_TEMPLATES_DIR):
        candidate = os.path.join(directory, filename)
        if os.path.isfile(candidate):
            try:
                with open(candidate, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.warning("Could not load schema from %s: %s", candidate, e)
    return {}
