"""Native acceptance of generated WAV and f32 device-callback root release adapters."""
import argparse
import copy
from pathlib import Path
import shutil
import struct
import subprocess
from tempfile import mkdtemp
import wave

import yaml

from example_support import ROOT, build_generated, checked, generate, load


FIXTURE = ROOT / "examples/11_host_multitask/task_release"


def run(parent, kinds=("wav", "device", "mp3")):
    parent.mkdir(parents=True, exist_ok=True)
    baseline = yaml.safe_load((FIXTURE / "project.yaml").read_text(encoding="utf-8"))
    for kind in kinds:
        output = Path(mkdtemp(prefix=kind + "-", dir=parent))
        data = copy.deepcopy(baseline)
        data["graph"]["nodes"].pop(1)
        data["graph"]["nodes"][1]["params"]["channels"] = 2
        data["graph"]["connections"][0]["from"] = "clock:out"
        data.pop("drive_connections")
        data["subcomponents"][0]["graph"]["nodes"][0]["params"]["frequency_hz"] = 1000
        data["task_release_routes"][0]["cadence"] = {"every": 2, "phase": 1}
        if kind == "wav":
            with wave.open(str(output / "source.wav"), "wb") as asset:
                asset.setparams((2, 2, 48000, 0, "NONE", "not compressed"))
                asset.writeframes(struct.pack("<158h", *[v for n in range(79) for v in (n, -n - 1)]))
            data["graph"]["nodes"][0].update(component="orpheus.builtin.wav_in",
                params={"channels": 2, "file_path": "source.wav"})
        elif kind == "mp3":
            data["block_size"] = 31  # The checked-in asset has a 24-frame tail at this block size.
            data["subcomponents"][0]["graph"]["nodes"][0]["params"] = {"period_frames": 62}
            shutil.copyfile(ROOT / "examples/test_input.mp3", output / "source.mp3")
            data["graph"]["nodes"][0].update(component="orpheus.builtin.mp3_in",
                params={"channels": 2, "file_path": "source.mp3"})
        else:
            data["graph"]["nodes"][0].update(component="orpheus.builtin.device_in",
                params={"channels": 2, "source": "microphone", "sample_rate": 48000})
        source = output / "project.yaml"
        source.write_text(yaml.safe_dump(data), encoding="utf-8")
        project, registry = load(source, output)
        plan = generate(project, registry, output)
        (route,) = plan.task_release_routes
        assert route["source_release_contract"]["kind"] == {
            "wav": "wav_delivery", "device": "device_capture", "mp3": "mp3_delivery",
        }[kind]
        with (output / "CMakeLists.txt").open("a", encoding="utf-8") as f:
            f.write("\nadd_executable(root_capture [=[" + (FIXTURE / "root_capture.c").as_posix() + "]=])\n")
            f.write("target_link_libraries(root_capture PRIVATE orpheus_graph)\n")
            if kind == "device":
                f.write("target_compile_definitions(root_capture PRIVATE DEVICE_ROOT=1)\n")
            if kind == "mp3":
                f.write("target_compile_definitions(root_capture PRIVATE MP3_ROOT=1 FILE_BLOCK=31)\n")
        build_generated(output)
        exe = output / "build/root_capture.exe"
        print(checked([exe], cwd=output).stdout.rstrip())
        if kind == "device":
            stock = subprocess.run([str(output / "build/orpheus_generated_app.exe")], cwd=output,
                                   capture_output=True, text=True, timeout=10)
            assert stock.returncode != 0 and "require a platform adapter" in stock.stderr and not stock.stdout
        print(output)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--kind", choices=("wav", "device", "mp3"), action="append")
    args = cli.parse_args()
    run(ROOT / "build/example-host/task-release-capture", args.kind or ("wav", "device", "mp3"))
