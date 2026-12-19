# adk/__init__.py
# ADK (`adk web`, `adk run`, `adk deploy`) discovers the agent as `<package>.agent.root_agent`.
from . import agent

__all__ = ["agent"]
