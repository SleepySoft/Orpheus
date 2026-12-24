"""Keep the published built-in component index reproducible on every platform."""
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def test_builtin_readme_index_is_complete_and_current():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/update_builtin_component_index.py")],
        cwd=ROOT, capture_output=True, encoding="utf-8", timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr

    builtins = ROOT / "components/orpheus/builtin"
    markdown = (builtins / "README.md").read_text(encoding="utf-8")
    _, rows = markdown.split("<!-- BEGIN GENERATED BUILTIN CATALOG -->", 1)
    rows, _ = rows.split("<!-- END GENERATED BUILTIN CATALOG -->", 1)
    paths = re.findall(r"\]\(([^()\s]+/README\.md)\)", rows)
    manifests = set(builtins.rglob("component.yaml")) | set(builtins.rglob("*.component.yaml"))
    expected = {(file.parent / "README.md").relative_to(builtins).as_posix() for file in manifests}
    assert len(expected) == len(manifests)  # 一份 README 对应一个内置包。
    assert len(paths) == len(expected)
    assert set(paths) == expected
    assert all((builtins / relative).is_file() for relative in paths)
