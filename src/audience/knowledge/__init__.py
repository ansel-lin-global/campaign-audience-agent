"""Curated knowledge files read by the hypothesis sources."""

import tomllib
from importlib.resources import files


def load(name: str) -> dict:
    return tomllib.loads(files(__package__).joinpath(f"{name}.toml").read_text())
