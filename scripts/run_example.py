"""在 build 中运行一个软件示例，并可比较动态/生成路径输出。

python scripts/run_example.py 04_speaker_management --blocks 750
python scripts/run_example.py 07_spectral_processing/recipe_band_energy.yaml --blocks 1
设备、外部供数和硬件示例请使用各自 README；本工具不自动连接音频设备。
"""
import argparse
import json
from pathlib import Path
import re
import shutil

from example_support import ROOT, build_generated, checked, cmake, dynamic, generate, load


def run(example, *, blocks=750, backend="both"):
    path = Path(example)
    if not path.exists():
        path = ROOT / "examples" / example
    if path.is_dir():
        path /= "project.yaml"
    key = path.parent.name + "-" + path.stem
    directory = ROOT / "build/example-runs" / key
    directory.mkdir(parents=True, exist_ok=True)
    project, registry = load(path, directory)
    components = {n.component.rsplit(".",1)[-1] for n in project.graph.nodes.values()}
    if components & {"device_in","device_out","host_audio","buffer_source","embed_in","embed_out","sport_tdm_in","sport_tdm_out"}:
        raise ValueError("本配方依赖设备或宿主供数，请按本系列 README 运行，或选择离线配方")
    snapshots = []
    results = []
    for kind in ("dynamic","generated") if backend=="both" else [backend]:
        if kind=="dynamic":
            plan, plan_path, libraries = dynamic(project, registry, directory)
            cmake(["cmake","--build",ROOT/"build","--target","example_series_runner"])
            executable = ROOT/"build/tests/example_series_runner.exe"
            arguments = [str(plan_path),str(libraries)]
        else:
            generated = directory/"generated"
            plan = generate(project,registry,generated)
            shutil.copy2(ROOT/"tests/example_series_runner.cpp",generated/"src/example_series_runner.cpp")
            compiler = re.search(r"^CMAKE_CXX_COMPILER:[^=]+=(.+)$",(ROOT/"build/CMakeCache.txt").read_text(encoding="utf-8"),re.M)
            with (generated/"CMakeLists.txt").open("a",encoding="utf-8",newline="\n") as f:
                f.write(f'\nset(CMAKE_CXX_COMPILER "{compiler[1]}" CACHE FILEPATH "" FORCE)\nenable_language(CXX)\n'
                        'set(CMAKE_CXX_STANDARD 11)\nadd_executable(example_series_runner src/example_series_runner.cpp)\n'
                        'target_compile_definitions(example_series_runner PRIVATE ORPHEUS_TEST_GENERATED)\n'
                        'target_link_libraries(example_series_runner PRIVATE orpheus_graph)\n')
            build_generated(generated)
            executable = generated/"build/example_series_runner.exe"
            arguments=[]
        probes=[]
        for nid,config in plan.node_configs.items():
            info=registry.get(config["component"])
            probes.extend((nid,key+("@"+str(value["count"]) if value.get("count",1)>1 else "")) for key,value in info.manifest.get("interfaces",{}).items()
                          if value.get("kind")=="probe" and value.get("type") in ("int","float"))
        args=[*arguments,str(plan.schedule["tick"]),str(blocks),*[s for pair in probes for s in pair]]
        result=checked([executable,*args],cwd=directory)
        values=[line for line in result.stdout.splitlines() if line.startswith(("RESULT ","ARRAY "))]
        paths=[Path(n.params["file_path"]) for n in project.graph.nodes.values() if n.component.endswith(".wav_out")]
        files={p.name:p.read_bytes() for p in paths}
        snapshots.append(files)
        results.append(values)
        print(f"{kind}: {len(files)} 个输出文件、{len(values)} 条观测",flush=True)
    if backend=="both":
        assert snapshots[0]==snapshots[1],"动态/生成音频输出不一致"
        assert results[0]==results[1],"动态/生成探针不一致"
    report=dict(example=str(path),blocks=blocks,backend=backend,observations=results[-1],files=sorted(snapshots[-1]))
    (directory/"result.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8",newline="\n")
    print("结果：",directory,flush=True)
    for line in results[-1]:
        print(line)
    return report,directory


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("example")
    parser.add_argument("--blocks",type=int,default=750)
    parser.add_argument("--backend",choices=["both","dynamic","generated"],default="both")
    args=parser.parse_args()
    if args.blocks<=0:
        parser.error("blocks 必须大于零")
    run(args.example,blocks=args.blocks,backend=args.backend)
