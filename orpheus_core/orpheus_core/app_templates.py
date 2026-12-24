"""Application template export, intentionally separate from model code generation."""
from pathlib import Path
import json
import shutil
import os
import hashlib
import math
import sys
from .generator import CodeGenerator
from .tuning_import import inspect_model, preflight, bind_package
from .tuning_package import decode_package, encode_binary, compose_packages, TuningPackage

NATIVE_TEMPLATE = "win.native.audio_processor"
QT_TEMPLATE = "win.qt.audio_processor"

TEMPLATES = {
    NATIVE_TEMPLATE: {
        "id": NATIVE_TEMPLATE, "name": "Windows Audio Processor (Win32)",
        "platform": "win", "architecture": "x86_64", "io_boundary": "model_io",
        "profiles": "external ORPHTUNE v1", "bypass": True, "ui_backend": "win32",
        "profile_switching": "same-endpoint validated scalar and numeric Bulk hot transaction; other transitions cold",
    },
    "win.qt.audio_processor": {
        "id": "win.qt.audio_processor", "name": "Windows Audio Processor (Qt)",
        "platform": "win", "architecture": "x86_64", "io_boundary": "model_io",
        "profiles": "external ORPHTUNE v1", "bypass": True, "ui_backend": "qt",
        "profile_switching": "same-endpoint validated scalar and numeric Bulk hot transaction; other transitions cold",
    },
}

def validate_model(binding):
    p = binding.plan
    ins = [n for n,c in p.node_configs.items() if c["component"] == "orpheus.builtin.device_in"]
    outs = [n for n,c in p.node_configs.items() if c["component"] == "orpheus.builtin.device_out"]
    if p.target != "win" or p.flow_mode != "task_sequence" or len(ins)!=1 or len(outs)!=1:
        raise ValueError("requires one device_in and one device_out on a Windows Task graph")
    if len(p.tasks)!=1 or p.tasks[0].get("source")!=ins[0] or p.task_release_routes or p.task_release_targets or p.bridges:
        raise ValueError("requires exactly one device-driven Task without external release/bridge")
    if any(n not in p.tasks[0]["nodes"] for n in p.node_configs):
        raise ValueError("all nodes must belong to the device Task")
    if any(c.get("host_ports") or c["component"].rsplit(".",1)[-1] in
           {"wav_in","wav_out","mp3_in","embed_in","embed_out","sport_tdm_in","sport_tdm_out","buffer_source","host_audio","host_tone","uart_link","platform_hook","sweep_record","access_bridge","async_bridge"}
           for c in p.node_configs.values()):
        raise ValueError("additional external IO is not supported by this template")
    for n,port in [(ins[0],"out"),(outs[0],"in")]:
        sig=p.node_configs[n]["port_signatures"][port]
        if (sig["type"],sig["sample_format"],sig["channels"],sig["sample_rate"],sig["frames"])!=("audio","f32",2,48000,128):
            raise ValueError("v1 requires stereo f32, 48 kHz, 128-frame device ports")
    if p.sample_rate!=48000 or p.block_size!=128 or p.tasks[0]["schedule"]["tick"]!=128:
        raise ValueError("unsupported clock/tick")
    reachable={ins[0]}
    edges=[(e.from_ref.node_id,e.to_ref.node_id) for e in binding.flat.graph.connections]
    while True:
        expanded=reachable|{dst for src,dst in edges if src in reachable}
        if expanded==reachable:
            break
        reachable=expanded
    if outs[0] not in reachable:
        raise ValueError("device_out is not reachable from device_in")
    return ins[0],outs[0]

def _quoted(value):
    # JSON string syntax for identifier paths; leave UTF8 in the generated C++ source.
    return json.dumps(value,ensure_ascii=False)

def export_application(project, registry, root, output, template_id, profiles=(), product_name=None):
    if template_id not in TEMPLATES:
        raise ValueError("unknown application template")
    template=TEMPLATES[template_id]
    if product_name is not None and (not 1<=len(product_name)<=80 or not product_name.isprintable() or any(c in product_name for c in "/\\:")):
        raise ValueError("invalid product name")
    binding=inspect_model(project,registry,target=template["platform"],backend="generated")
    source,sink=validate_model(binding)
    output=Path(output)
    if output.exists():
        raise ValueError("application export needs a new output directory")
    # Each group is an independent preset. Use the existing validated package codec.
    bundle=None
    profile_matches={}
    if profiles:
        bound=[]
        for f in profiles:
            portable=decode_package(Path(f).read_bytes())
            for group in portable.groups:
                report=preflight(binding,TuningPackage(portable.compatibility,(group,)),allow_runtime_discovery=True)
                profile_matches[group.id]=report["match"]
                bound.append(bind_package(portable,report))
        bundle=compose_packages(bound)
        raw=encode_binary(bundle)
    root=Path(root)
    CodeGenerator(binding.registry,root).generate(binding.plan,output)
    assets=Path(__file__).parent/"templates"
    app=output/"application"
    shutil.copytree(assets/"win_audio_processor_common",app)
    shell = "win_native_audio_processor" if template_id == NATIVE_TEMPLATE else "win_qt_audio_processor"
    shutil.copytree(assets/shell,app,dirs_exist_ok=True)
    (app/"orpheus_runtime").mkdir()
    for f in ("tuning_bundle.h", "tuning_switch.h"):
        shutil.copy2(root/"orpheus_runtime"/"include"/"orpheus_runtime"/f,app/"orpheus_runtime"/f)
    shutil.copy2(root/"orpheus_runtime"/"src"/"tuning_bundle.cpp",app/"tuning_bundle.cpp")
    rows=[]
    for slot in binding.slots:
        if not slot["host_candidate"] or slot["dtype"] not in ("f32","i32","bool"):
            continue
        shape=slot["shape"]
        if len(shape)>1 or (shape and slot["dtype"]=="bool"):
            continue
        limits=slot["range"]
        manifest=binding.registry.get(slot["component"]).manifest
        allowed_policy=("immediate","block_boundary","smoothed","transactional") if shape else ("immediate","block_boundary","smoothed")
        hot=(slot["policy"] in allowed_policy
             and manifest.get("execution", {}).get("realtime_safe") is True)
        # Policy minimum, not a claim that an arbitrary DSP reaches steady state.
        # Five declared time constants leave ~0.67% exponential residual.
        # Only finite host-visible intervals fitting a 5 s budget qualify.
        settle_ms=100.0
        if hot and slot["policy"]=="smoothed":
            params=binding.plan.node_configs[slot["node"]]["params"]
            for key in ("ramp_ms", "smoothing_ms", "transition_ms"):
                if key not in params:
                    continue
                try:
                    ms=float(params[key])
                    if not math.isfinite(ms) or not 0<=ms*5<=5000:
                        raise ValueError("unsupported smoothing interval")
                    settle_ms=max(settle_ms,ms*5)
                except (TypeError,ValueError):
                    hot=False
        rows.append("    {{"+", ".join(_quoted(x) for x in slot["instance_path"])+"}, "+
                    _quoted(slot["slot"])+", DType::"+{"f32":"F32","i32":"I32","bool":"Bool"}[slot["dtype"]]+
                    ", "+str(bool(shape)).lower()+", "+str(slot["count"])+", "+
                    str(slot["data_id"])+"u, "+str(bool(slot.get("replay_when"))).lower()+
                    ", "+str(hot).lower()+", "+str(math.ceil(settle_ms*48))+"u, "+str(bool(limits)).lower()+", "+str(float(limits[0]) if limits else 0.0)+
                    ", "+str(float(limits[1]) if limits else 0.0)+"},")
    # Trusted identity and target catalog baked into the code, never sourced from a preset file.
    fingerprints=[binding.compatibility[k] for k in ("graph_sha256","plan_sha256","id_map_sha256")]
    product=product_name or "Orpheus Audio Processor"
    (app/"binding.inc").write_text(
        "static const char* const graph_hashes[] = {"+", ".join(_quoted(x) for x in fingerprints)+"};\n"+
        "static const char* const product_name = "+_quoted(product)+";\n"+
        "static const std::vector<Slot> slots = {\n"+"\n".join(rows)+"\n};\n", encoding="utf-8")
    if bundle:
        (app/"profiles.ophtune").write_bytes(raw)
    manifest={**template,"product_name":product,"model_input":source,"model_output":sink,
              "compatibility":binding.compatibility,"profiles":[{"id":g.id,"name":g.name,"match":profile_matches[g.id]} for g in bundle.groups] if bundle else [],
              "generated_source_only":True}
    (output/"application_manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
    cmake=output/"CMakeLists.txt"
    content=cmake.read_text(encoding="utf-8")
    # The C generator's MSVC options must not be passed down to the resource compiler.
    content=content.replace("add_compile_options(/utf-8 /experimental:c11atomics)",
        'add_compile_options("$<$<COMPILE_LANGUAGE:C,CXX>:/utf-8>" "$<$<COMPILE_LANGUAGE:C>:/experimental:c11atomics>")')
    if template_id == NATIVE_TEMPLATE:
        content=content.replace("project(orpheus_generated C)",
            'set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>" CACHE STRING "Native application CRT")\nproject(orpheus_generated C)')
    cmake.write_text(content+"\n# Optional application shell; shares the same generated graph.\nadd_subdirectory(application)\n",encoding="utf-8")
    return manifest

def discover_qt(root):
    explicit=os.environ.get("ORPHEUS_QT_PREFIX")
    if explicit:
        candidate=Path(explicit)
        return candidate if (candidate/"lib/cmake/Qt6/Qt6Config.cmake").is_file() else None
    # SDKs kept beneath build are development tools, never emitted into application source.
    paths=list((Path(root)/"build").glob("app-qt-sdk-*/*/msvc2022_64"))
    if sys.platform=="win32":
        paths+=list(Path("C:/Qt").glob("*/msvc2022_64"))
    return next((p for p in sorted(paths,reverse=True) if (p/"lib/cmake/Qt6/Qt6Config.cmake").is_file()),None)

def windows_build_ready():
    """Discover prerequisites without compiling or enumerating devices."""
    from .builder import _find_vcvars64
    if sys.platform != "win32":
        return False
    vcvars = _find_vcvars64()
    if not vcvars and not (shutil.which("cl") and os.environ.get("INCLUDE")):
        return False
    # VS's bundled Ninja/CMake may only appear after loading vcvars64.
    vs_root = Path(vcvars).parents[3] if vcvars else None
    cmake_tools = vs_root/"Common7/IDE/CommonExtensions/Microsoft/CMake" if vs_root else None
    cmake = shutil.which("cmake") or (cmake_tools and (cmake_tools/"CMake/bin/cmake.exe").is_file())
    ninja = shutil.which("ninja") or (cmake_tools and (cmake_tools/"Ninja/ninja.exe").is_file())
    sdk_root = Path(os.environ.get("WindowsSdkDir") or
                    (Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"))/"Windows Kits/10"))
    sdk = any((folder/"um/Windows.h").is_file() and
              (sdk_root/"Lib"/folder.name/"um/x64/kernel32.lib").is_file()
              for folder in (sdk_root/"Include").glob("*"))
    return bool(cmake and ninja and sdk)


def list_templates(root):
    ready = windows_build_ready()
    qt_ready = ready and discover_qt(root) is not None
    return [{**template, "build_ready": ready if key==NATIVE_TEMPLATE else qt_ready,
             "build_requirements": ["MSVC x64", "Windows SDK", "CMake", "Ninja"] +
                                   (["Qt 6.5+ MSVC x64"] if key==QT_TEMPLATE else [])}
            for key, template in TEMPLATES.items()]


def build_application(source, root, release=None, qt_prefix=None, embed=False):
    """Build a self-contained Windows release; never run or open audio hardware."""
    from .builder import run_cmake_with_msvc_env
    if sys.platform!="win32":
        raise ValueError("Windows template must be built with a compatible Windows SDK")
    source=Path(source).resolve()
    manifest=json.loads((source/"application_manifest.json").read_text(encoding="utf-8"))
    template_id = manifest.get("id")
    if template_id not in TEMPLATES:
        raise ValueError("not a supported exported application")
    native = template_id == NATIVE_TEMPLATE
    flags = ["-DORPHEUS_BUILD_WIN32_APP=ON", "-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded"] if native else ["-DORPHEUS_BUILD_QT_APP=ON"]
    if not native:
        qt=Path(qt_prefix).resolve() if qt_prefix else discover_qt(root)
        if not qt or not (qt/"lib/cmake/Qt6/Qt6Config.cmake").is_file():
            raise ValueError("Qt 6 MSVC x64 SDK not found; set ORPHEUS_QT_PREFIX or --qt-prefix")
        flags.append("-DCMAKE_PREFIX_PATH="+str(qt))
    mode="embedded" if embed else "file"
    build=source/("_app_build_"+mode)
    release=Path(release).resolve() if release else source/("release-"+mode)
    if release.exists():
        raise ValueError("release output must be a new directory")
    if embed and not (source/"application/profiles.ophtune").is_file():
        raise ValueError("embedded mode requires tuning profiles")
    for command in [
        ["cmake","-S",str(source),"-B",str(build),"-G","Ninja","-DCMAKE_BUILD_TYPE=Release",
         *flags,"-DORPHEUS_EMBED_PROFILES="+("ON" if embed else "OFF")],
        ["cmake","--build",str(build),"--target","orpheus_audio_processor","--parallel","4"],
        ["cmake","--install",str(build),"--prefix",str(release)],
    ]:
        result=run_cmake_with_msvc_env(command,cwd=source,build_dir=build)
        if result.returncode:
            raise ValueError("application build failed:\n"+(result.stdout+result.stderr)[-5000:])
    if not (release/"orpheus_audio_processor.exe").is_file():
        raise ValueError("release is missing executable")
    if not native and not (release/"plugins/platforms/qwindows.dll").is_file():
        raise ValueError("release is missing Qt platform plugin")
    installed = release/"profiles.ophtune"
    original = source/"application/profiles.ophtune"
    if embed and installed.exists():
        raise ValueError("embedded release unexpectedly contains an external profile")
    if not embed and original.is_file() and (not installed.is_file() or installed.read_bytes()!=original.read_bytes()):
        raise ValueError("release is missing the unchanged external tuning package")
    manifest.update(generated_source_only=False,profiles_storage=mode,artifacts=[])
    for path in sorted(release.rglob("*")):
        if path.is_file() and path.name!="application_manifest.json":
            sha=hashlib.sha256()
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024*1024),b""):
                    sha.update(chunk)
            manifest["artifacts"].append({"path":path.relative_to(release).as_posix(),"sha256":sha.hexdigest(),"size":path.stat().st_size})
    (release/"application_manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
    return release
