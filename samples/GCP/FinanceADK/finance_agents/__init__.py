# finance_agents/__init__.py
"""
Finance ADK agents package.

``adk web`` / ``adk run`` and the REST server load ``root_agent`` from
``finance_agents.agent``.

Note: the agent objects are exported under ``*_agent`` names for backwards
compatibility, which shadows the sub-module attributes of the same name
(``finance_agents.calculation_agent`` is the LlmAgent, not the module). Import
tools from the modules explicitly, e.g.
``from finance_agents.calculation_agent import get_last_stock_price`` (that
form resolves the module correctly).
"""
from . import agent
from .agent import root_agent
from .calculation_agent import calculation_agent
from .review_agent import review_agent

__all__ = ["agent", "root_agent", "calculation_agent", "review_agent"]
