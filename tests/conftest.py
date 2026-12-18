import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "shared"), os.path.join(ROOT, "seed"), os.path.join(ROOT, "scripts")]
os.environ.setdefault("CONFIG_DIR", os.path.join(ROOT, "config"))
