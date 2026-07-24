"""Config loading. The packaging step converts config/*.yml to JSON and
vendors it into each Lambda zip (so Lambdas need no YAML dependency);
local runs/tests read the repo's YAML directly. CONFIG_DIR overrides."""

import functools
import json
import os

_DEFAULT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config")


@functools.lru_cache(maxsize=None)
def load(name: str) -> dict:
    cfg_dir = os.environ.get("CONFIG_DIR", _DEFAULT_DIR)
    json_path = os.path.join(cfg_dir, f"{name}.json")
    if os.path.exists(json_path):
        with open(json_path) as f:
            return json.load(f)
    import yaml
    with open(os.path.join(cfg_dir, f"{name}.yml")) as f:
        return yaml.safe_load(f)
