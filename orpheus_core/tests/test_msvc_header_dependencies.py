"""本机语言下的 MSVC /showIncludes 必须进入 Ninja 依赖库。"""
from pathlib import Path
import subprocess
import pytest
from orpheus_core.builder import _configured_compiler_is_msvc

ROOT=Path(__file__).resolve().parents[2]

def test_runtime_header_dependencies_are_recorded():
    if not _configured_compiler_is_msvc(ROOT/"build"):
        pytest.skip("仅验证 MSVC 依赖前缀")
    cache={}
    for line in (ROOT/"build/CMakeCache.txt").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith(("#","//")):
            key,value=line.split("=",1);cache[key.split(":")[0]]=value
    result=subprocess.run([cache["CMAKE_MAKE_PROGRAM"],"-C",str(ROOT/"build"),"-t","deps",
        "tests/CMakeFiles/timeline_runtime_smoke.dir/timeline_runtime_smoke.cpp.obj"],capture_output=True,text=True,encoding="utf-8")
    assert result.returncode==0,result.stderr
    assert "orpheus_runtime/runtime.h" in result.stdout.replace("\\","/")
    assert "orpheus_abi.h" in result.stdout
