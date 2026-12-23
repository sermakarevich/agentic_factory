from pathlib import Path

from factory_settings.load import load

from random_forest.settings.model import Settings

settings = load(Settings, Path(__file__).parent)
