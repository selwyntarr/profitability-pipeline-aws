import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "shared"))
os.environ.setdefault("CONFIG_DIR", os.path.join(ROOT, "config"))
