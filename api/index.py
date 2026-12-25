import sys
import os
from pathlib import Path

# Add apps/api to path so we can import the app module
sys.path.insert(0, str(Path(__file__).parent.parent / "apps" / "api"))

from app.main import app

# Export the app for Vercel
__all__ = ["app"]
