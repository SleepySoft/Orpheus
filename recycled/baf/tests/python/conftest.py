"""归档组件测试显式复用框架的测试工具，不进入默认内置组件集合。"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "orpheus_core/tests"))
