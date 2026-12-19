"""REST wrapper around the email agent (for Docker / Cloud Run).

Endpoints:
  GET  /version, /status
  POST /query   {"query": {"fromEmailAddress": ..., "subject": ..., "body": ..., "dateTime": ...}}
                or {"query": "plain email text"}

Local:      python -m adk.adkCloudRunService
Production: gunicorn --bind 0.0.0.0:$PORT adk.adkCloudRunService:app   (see Dockerfile)
"""

import asyncio
import json
import logging
import os
import signal
import sys
from typing import Any

from flask import Flask, jsonify, request
from flask_cors import CORS

from . import utils
from .agent import EmailContext, call_agent_async
from pydantic import ValidationError

app = Flask(__name__)
CORS(app, origins=utils.getValue("CORS_ORIGINS", "*").split(","))

if utils.getBool("debug"):
    logging.basicConfig(level=logging.DEBUG)
    app.logger.setLevel(logging.DEBUG)


def handler(signum, frame) -> None:
    """Exit cleanly on termination signals."""
    app.logger.debug("Trapped signal %s", signal.Signals(signum).name)
    sys.exit(0 if signum == signal.SIGTERM else 1)


def process_query(query_data: dict | str) -> dict:
    """Runs the agent and returns its JSON result as a dict (raises on failure)."""
    user_input = query_data if isinstance(query_data, str) else json.dumps(query_data)
    final_response = asyncio.run(call_agent_async(user_input, app.logger))
    try:
        return json.loads(final_response)
    except (TypeError, json.JSONDecodeError):
        # The agent stopped early with a plain-text message.
        raise RuntimeError(final_response or "The agent returned no response.") from None


@app.route("/version")
def version() -> Any:
    return jsonify({"version": "2.0"})


@app.route("/status")
def status() -> Any:
    return jsonify({"status": "live"})


@app.route("/query", methods=["POST"])
def runquery() -> Any:
    request_data = request.get_json(silent=True)
    if not isinstance(request_data, dict) or "query" not in request_data:
        return jsonify({"error": 'Expected a JSON body like {"query": {"body": "..."}}'}), 400

    query = request_data["query"]
    if isinstance(query, dict):
        try:
            EmailContext.model_validate(query)
        except ValidationError as e:
            return jsonify({"error": "Invalid query", "details": e.errors(include_url=False)}), 400
    elif not isinstance(query, str) or not query.strip():
        return jsonify({"error": "query must be an email object or a non-empty string"}), 400

    try:
        return jsonify({"response": process_query(query)})
    except Exception as e:  # noqa: BLE001
        app.logger.exception("Cannot process query")
        return jsonify({"error": "Sorry, the email could not be processed.", "details": str(e)}), 500


if __name__ == "__main__":
    for sig in (signal.SIGBUS, signal.SIGABRT, signal.SIGILL, signal.SIGTERM):
        signal.signal(sig, handler)

    # Cloud Run sets PORT; otherwise use app.properties (port=), defaulting to 8080.
    port = int(os.getenv("PORT") or utils.getValue("port", "8080"))
    is_debug = utils.getBool("debug")

    # Serve HTTPS if a certificate and key are present in the working directory.
    ssl_context = ("cert.pem", "key.pem") if os.path.exists("cert.pem") and os.path.exists("key.pem") else None
    app.logger.info("Listening on port %d (%s)", port, "HTTPS" if ssl_context else "HTTP")
    app.run(debug=is_debug, host="0.0.0.0", port=port, ssl_context=ssl_context)
