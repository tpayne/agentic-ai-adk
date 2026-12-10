import os
import sys
from pathlib import Path

# Make the sample root importable (finance_agents, finance_api) without installing.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Building Gemini model objects needs no key, but keep tests hermetic.
os.environ.setdefault("GOOGLE_API_KEY", "test-key-not-used")
