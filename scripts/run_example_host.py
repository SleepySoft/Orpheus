"""生成并执行双 Task 示例宿主；不需要音频硬件，不改 workspace。"""
import argparse
from pathlib import Path
import shutil

from example_support import ROOT, build_generated, checked, generate, load


def run(buffer_source=False):
    example = ROOT / "examples/11_host_multitask"
    filename = "recipe_buffer_source.yaml" if buffer_source else "project.yaml"
    directory = ROOT / "build/example-host" / ("buffer-source" if buffer_source else "host-audio")
    project, registry = load(example / filename, directory)
    plan = generate(project, registry, directory)
    producer = next(t for t in plan.tasks if t["source"] != "consumer")
    consumer = next(t for t in plan.tasks if t["source"] == "consumer")
    shutil.copy2(example / "host.c", directory / "src/example_host.c")
    with (directory / "CMakeLists.txt").open("a", encoding="utf-8", newline="\n") as f:
        f.write("\nadd_executable(example_host src/example_host.c)\n"
                "target_link_libraries(example_host PRIVATE orpheus_graph)\n"
                "target_compile_definitions(example_host PRIVATE "
                f"PRODUCE=orpheus_generated_process_task_{producer['id']} "
                f"CONSUME=orpheus_generated_process_task_{consumer['id']})\n")
    build_generated(directory)
    result = checked([directory / "build/example_host.exe"], cwd=directory)
    print(result.stdout)
    return result


def deployment():
    example=ROOT/"examples/12_platform_deployment"
    directory=ROOT/"build/example-host/deployment"
    project,registry=load(example/"project.yaml",directory,environment="DSP 嵌入式")
    plan=generate(project,registry,directory,target="dsp")
    shutil.copy2(example/"host.c",directory/"src/example_host.c")
    with (directory/"CMakeLists.txt").open("a",encoding="utf-8",newline="\n") as f:
        f.write("\nadd_executable(example_host src/example_host.c)\ntarget_link_libraries(example_host PRIVATE orpheus_graph)\n"
                f"target_compile_definitions(example_host PRIVATE PROCESS=orpheus_generated_process_task_{plan.tasks[0]['id']})\n")
    build_generated(directory)
    result=checked([directory/"build/example_host.exe"],cwd=directory)
    print(result.stdout)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--buffer-source", action="store_true")
    parser.add_argument("--deployment",action="store_true",help="运行 DSP 边界的模拟宿主及参数/BULK/探针验证")
    args=parser.parse_args()
    if args.deployment:
        deployment()
    else:
        run(args.buffer_source)
