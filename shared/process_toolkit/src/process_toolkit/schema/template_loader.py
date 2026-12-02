"""Central loader for externalized JSON templates and schemas across all domains.

TEMPLATES_DIR (this package's own schema/templates/ directory) is the ONE
source of truth -- CONFIRMED AS A REAL BUG: this module used to also search
a second, hand-copied directory under samples/GCP/ProcessEngineering/
process_agents/templates/, kept in sync by hand with no automated check.
Both copies happened to be identical at the time this was found, but
nothing enforced that, and GCP's own process_agents/common/utils.py read
from that second copy directly (bypassing this module entirely) via its own
_paths_for_schema() -- now redirected to this same directory instead of
maintaining a third independent reader of a second copy.
"""

import json
import logging
import os
from typing import Any, Dict, List

import jsonschema

logger = logging.getLogger("ProcessArchitect.TemplateLoader")

TEMPLATES_DIR = os.path.join(os.path.dirname(__file__), "templates")


def load_template_file(filename: str, fallback_data: Dict[str, Any]) -> Dict[str, Any]:
    """Loads a JSON template file by name from schema/templates/, falling
    back to fallback_data if not found or corrupted."""
    candidate = os.path.join(TEMPLATES_DIR, filename)
    if os.path.isfile(candidate):
        try:
            with open(candidate, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning("Could not load template from %s: %s", candidate, e)
    return json.loads(json.dumps(fallback_data))


def load_schema_file(filename: str) -> Dict[str, Any]:
    """Loads a JSON schema file by name from schema/templates/."""
    candidate = os.path.join(TEMPLATES_DIR, filename)
    if os.path.isfile(candidate):
        try:
            with open(candidate, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning("Could not load schema from %s: %s", candidate, e)
    return {}


def validate_against_schema(data: Any, schema_filename: str) -> List[Dict[str, str]]:
    """Validates `data` against the named JSON Schema file, returning a list
    of {"location", "issue"} dicts in the same shape every validate_*_json
    function in this package already returns -- empty list means valid.

    Collects EVERY violation in one pass (Draft202012Validator.iter_errors),
    not just the first, so a caller gets a complete picture instead of
    fixing one issue at a time. A missing/unreadable schema file (load_schema_file
    returns {}) means jsonschema validates against an empty schema, which
    accepts anything -- callers rely on the structural hand-rolled checks
    already in place for that case, not this one.
    """
    schema = load_schema_file(schema_filename)
    if not schema:
        return []
    try:
        validator_cls = jsonschema.validators.validator_for(schema)
        validator_cls.check_schema(schema)
        validator = validator_cls(schema)
    except Exception as e:
        logger.warning("Schema file %s is not a usable JSON Schema: %s", schema_filename, e)
        return []

    issues: List[Dict[str, str]] = []
    for error in validator.iter_errors(data):
        location = "$" + "".join(
            f"[{p}]" if isinstance(p, int) else f".{p}" for p in error.absolute_path
        )
        issues.append({"location": location or "$", "issue": error.message})
    return issues
