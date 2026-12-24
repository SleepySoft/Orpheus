"""Generate once and run two user-owned release adapters; no audio hardware."""

import argparse
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import mkdtemp

from example_support import ROOT, build_generated, checked, generate, load


EXAMPLE = ROOT / "examples/11_host_multitask/task_release"


def run(output):
    output = Path(output).resolve()
    if any(output.is_relative_to(ROOT / reserved) for reserved in ("workspace", "examples")):
        raise ValueError(f"Refusing to generate proof outputs under workspace/examples: {output}")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError(f"Proof output must be a new or an empty directory: {output}")
    project, registry = load(EXAMPLE / "project.yaml", output)
    plan = generate(project, registry, output)
    route, = plan.task_release_routes
    assert route["source_frames"] == 24 and route["target_frames"] == 192
    assert route["target_instance_path"] == ["analysis"] and route["entry"] == "block"
    for name in ("host.c", "release_adapter.c", "release_adapter.h", "release_direct.c", "release_queued.c"):
        shutil.copy2(EXAMPLE / name, output / "src" / name)
    with (output / "CMakeLists.txt").open("a", encoding="utf-8", newline="\n") as f:
        for profile in ("direct", "queued"):
            f.write(f"\nadd_executable(example_release_{profile} src/host.c src/release_adapter.c src/release_{profile}.c)\n"
                    f"target_link_libraries(example_release_{profile} PRIVATE orpheus_graph)\n")
    build_generated(output)
    results = {}
    for profile in ("direct", "queued"):
        name = f"example_release_{profile}"
        binary = output / "build" / (name + ".exe")
        result = checked([binary], cwd=output)
        print(result.stdout.rstrip())
        results[profile] = re.search(r"digest=(\d+)", result.stdout).group(1)
    if results["direct"] != results["queued"]:
        raise RuntimeError("Direct and queued adapters produced different sample digest")
    reject = subprocess.run([str(output / "build/orpheus_generated_cli.exe")], cwd=output, capture_output=True, text=True)
    if reject.returncode == 0 or "require a platform adapter" not in reject.stderr:
        raise RuntimeError(f"stock file host did not fail closed: {reject}")
    app = subprocess.run([str(output / "build/orpheus_generated_app.exe")], cwd=output, capture_output=True, text=True)
    if app.returncode == 0 or "release_adapter_required" not in app.stderr:
        raise RuntimeError(f"stock minimal host did not fail closed: {app}")
    print("stock generated app/CLI blocked; one graph, two adapters, matching digest")
    return results


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, help="only a new or empty build directory, not workspace/examples")
    args = cli.parse_args()
    if args.output is not None:
        output = args.output
    else:
        parent = ROOT / "build/example-host/task-release"
        parent.mkdir(parents=True, exist_ok=True)
        output = Path(mkdtemp(prefix="run-", dir=parent))
    print(f"proof output: {output.resolve()}")
    run(output)
