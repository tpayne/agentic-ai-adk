"""Always-local re-export of process_toolkit's own template/schema file
directory. Not switchable like the other modules in this package -- it
names a path inside process_toolkit's own installed package on this
machine, not data an MCP server could hold instead, so there is no mode
branch here, same reasoning as the plain *_FILENAME constants re-exported
elsewhere in this package.
"""

from process_toolkit.schema.template_loader import TEMPLATES_DIR

__all__ = ["TEMPLATES_DIR"]
