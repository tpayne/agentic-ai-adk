"""Runs `ns validate` for each network named on the command line, in one process,
and prints a JSON object of {network: output}. Used by test_hocon_validation.py."""

import contextlib
import io
import json
import sys
import traceback

from neuro_san_studio.commands.validate import ValidateCommand


def validate(network_path: str) -> str:
    """What `ns validate <network_path>` prints. A crash counts as output, so it fails only that network."""
    output = io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
        try:
            exit_code = ValidateCommand(hocon_path=network_path).run()
        except Exception:
            traceback.print_exc(file=output)
            exit_code = 1
    return f"{output.getvalue()}\nexit code {exit_code}"


if __name__ == "__main__":
    results = {path: validate(path) for path in sys.argv[1:]}
    json.dump(results, sys.stdout)
