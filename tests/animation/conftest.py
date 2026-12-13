"""The animation suite uses only Qt's process-local offscreen platform."""
import os

if os.environ.get("QT_QPA_PLATFORM", "").partition(":")[0] != "offscreen":
    os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=tests/offscreen.json"
