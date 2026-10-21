"""Theme configuration handling for ytnv."""

import json
import os
from pathlib import Path

# Configuration directory
CONFIG_DIR = Path.home() / ".config" / "ytnv"
CONFIG_FILE = CONFIG_DIR / "theme.json"

def save_theme(theme: str) -> None:
    """Save the current theme to configuration file."""
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        config = {"theme": theme}
        with open(CONFIG_FILE, "w") as f:
            json.dump(config, f, indent=2)
    except Exception:
        # Silently fail - theme persistence is not critical
        pass

def load_theme() -> str:
    """Load the saved theme from configuration file."""
    try:
        if CONFIG_FILE.exists():
            with open(CONFIG_FILE, "r") as f:
                config = json.load(f)
                return config.get("theme", "tokyo-night")
    except Exception:
        # Return default if there's an issue
        pass
    return "tokyo-night"