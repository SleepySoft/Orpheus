"""示例验证共用的加载与本机构建工具；输出只写入 build。"""
from pathlib import Path
import json
import re
import shutil
import subprocess

from orpheus_core.builder import ComponentBuilder, run_cmake_with_msvc_env
from orpheus_core.compiler import GraphCompiler
from orpheus_core.generator import CodeGenerator
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from orpheus_core.subgraph import flatten_project

ROOT = Path(__file__).resolve().parents[1]


def checked(args, *, cwd=ROOT):
    result = subprocess.run([str(a) for a in args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise RuntimeError(f"命令失败：{args}\n{result.stdout}\n{result.stderr}")
    return result


def cmake(args):
    result = run_cmake_with_msvc_env([str(a) for a in args], cwd=ROOT, build_dir=ROOT / "build")
    if result.returncode:
        log = result.stdout + result.stderr
        (ROOT / "build/example-build-error.log").write_text(log, encoding="utf-8")
        lines = [line for line in log.splitlines() if "error" in line.lower() or "错误" in line or "FAILED" in line]
        raise RuntimeError("\n".join(lines[-25:]) + "\n完整日志：build/example-build-error.log")
    return result


def load(path, output, *, environment=None):
    path = Path(path).resolve()
    registry = Registry([ROOT / "components"])
    registry.scan()
    loader = ProjectLoader(registry)
    if environment:
        import yaml
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        project = loader.load_document(dict(doc, active_environment=environment), path)
    else:
        project = loader.load(path)
    registry = project.registry or registry
    project = flatten_project(project, registry)
    for n in project.graph.nodes.values():
        if "file_path" in n.params:
            if n.component.endswith((".wav_in", ".mp3_in")):
                n.params["file_path"] = (path.parent / n.params["file_path"]).resolve().as_posix()
            else:
                n.params["file_path"] = (output / Path(n.params["file_path"]).name).resolve().as_posix()
    return project, registry


def generate(project, registry, output, *, target=None):
    plan = GraphCompiler(registry).compile(project, target=target, backend="generated")
    CodeGenerator(registry, ROOT).generate(plan, output)
    return plan


def build_generated(directory):
    compiler = re.search(r"^CMAKE_C_COMPILER:[^=]+=(.+)$", (ROOT / "build/CMakeCache.txt").read_text(encoding="utf-8"), re.M)
    if not compiler:
        raise RuntimeError("先运行 python -m orpheus_core.cli build 配置本机工具链")
    cmake(["cmake", "-S", directory, "-B", directory / "build", "-G", "Ninja", "-DCMAKE_C_COMPILER=" + compiler[1]])
    cmake(["cmake", "--build", directory / "build"])


def dynamic(project, registry, output):
    plan = GraphCompiler(registry).compile(project, backend="dynamic")
    builder = ComponentBuilder(ROOT, ROOT / "build", registry)
    libraries = output / "libraries"
    libraries.mkdir(parents=True, exist_ok=True)
    for component in sorted({c["component"] for c in plan.node_configs.values()}):
        library = builder.build_component(component)
        # Runtime 按 lib 前缀加载；旧构建目录可能同时留有早期无前缀的 DLL。
        current = ROOT / "build/components" / ("lib" + component.replace(".", "_") + library.suffix)
        if current.is_file():
            library = current
        filename = library.name if library.name.startswith("lib") else "lib" + library.name
        shutil.copy2(library, libraries / filename)
    builder.build_runtime_target("orpheus_runtime", ROOT / "build/orpheus_runtime.exe")
    path = output / "plan.json"
    path.write_text(json.dumps(plan.__dict__, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    return plan, path, libraries
