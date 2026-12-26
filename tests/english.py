"""python -m pytest -p english ...: the app in English. Loaded before any of its texts are read."""
from core import language

language.use("en")
