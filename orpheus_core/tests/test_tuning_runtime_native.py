"""Real Windows/Linux native host roundtrip; requires the existing CMake host/components build."""
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import zlib

import pytest

from orpheus_core.tuning_package import encode_binary, parse_package


ROOT = Path(__file__).resolve().parents[2]
PROJECT = ROOT / "examples/04_speaker_management/recipe_crossover_lr4.yaml"


def _run(args, cwd, *, ok=True):
    result = subprocess.run([str(x) for x in args], cwd=cwd, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=90)
    assert (result.returncode == 0) == ok, result.stdout + '\n' + result.stderr
    return result


def _workdir(path):
    path.mkdir()
    (path / "assets").mkdir()
    (path / "outputs").mkdir()
    shutil.copy2(PROJECT.parent / "assets/markers.wav", path / "assets/markers.wav")
    return path


def _fix_crc(data):
    struct.pack_into("<I", data, 16, zlib.crc32(data[20:]) & 0xFFFFFFFF)


def test_native_real_tuning_load_dump_reload(tmp_path):
    host = Path(os.environ.get("ORPHEUS_TEST_HOST", ROOT / "build" / ("orpheus_runtime.exe" if os.name == "nt" else "orpheus_runtime")))
    components = Path(os.environ.get("ORPHEUS_TEST_COMPONENTS",ROOT / "build/components"))
    if not host.is_file() or not components.is_dir():
        pytest.skip("native CMake host and component libraries are not built")
    plan_path = tmp_path / "host.plan.json"
    _run([sys.executable, "-m", "orpheus_core.cli", "tuning-inspect",
          PROJECT, "--host-plan-output", plan_path], ROOT)
    manifest = json.loads(plan_path.read_text(encoding="utf-8"))["tuning_binding"]
    targets = {(r["node"], r["slot"]): r for r in manifest["slots"] if r["host_candidate"]}
    bulk = targets["peq", "coefs"]
    scalar = targets["lr4", "processing_enabled"]
    assert bulk["shape"] == [80] and not bulk["double_bank"]
    assert scalar["shape"] == []
    package = tmp_path / "input.ophtune"
    obj = {"version": 1, "compatibility": manifest["compatibility"], "groups": [
        {"id": "identity", "name": "Identity crossover", "metadata": {"fixture": "LR4"},
         "entries": [
             {"instance_path": bulk["instance_path"], "slot": bulk["slot"], "dtype": bulk["dtype"],
              "shape": [80], "value": [1, 0, 0, 0, 0] * 16},
             {"instance_path": scalar["instance_path"], "slot": scalar["slot"], "dtype": scalar["dtype"],
              "shape": [], "value": 0},
         ]}]}
    package.write_bytes(encode_binary(parse_package(obj)))
    prefix = [host, plan_path, components]
    work = _workdir(tmp_path / "load")
    first, second = tmp_path / "first.opdump", tmp_path / "second.opdump"
    a = _run(prefix + ["--load-tuning", package, "--tuning-group", "identity",
                       "--dump-tuning", first, "--dump-category", "all", "--rr", scalar["data_id"]], work)
    assert "scalar_writes=1 bulk_writes=1" in a.stderr and "readbacks=2" in a.stderr
    assert f"RVALUE {scalar['data_id']:#x} 0" in a.stdout
    b = _run(prefix + ["--load-tuning", first, "--dump-tuning", second, "--dump-category", "all",
                       "--rgb", bulk["data_id"]], _workdir(tmp_path / "reload"))
    # Static inventory may advertise unregistered manual slots. The snapshot index
    # is the authoritative actual registered count, never assume all candidates exist.
    snapshot = first.read_bytes()
    cursor = 20 + 96
    for _ in range(3):
        size, = struct.unpack_from("<I", snapshot, cursor)
        cursor += 4 + size
    actual_count, = struct.unpack_from("<I", snapshot, cursor)
    assert actual_count >= 2 and f"readbacks={actual_count}" in b.stderr
    bulk_line = next(line for line in b.stdout.splitlines() if line.startswith("BULKVALUE "))
    assert [float(x) for x in bulk_line.split()[2:]] == [1, 0, 0, 0, 0] * 16
    snapshot = first.read_bytes()
    assert snapshot.startswith(b"ORPHDUMP") and snapshot == second.read_bytes()

    # Fail closed before any graph processing, including structurally valid bad CRC/fingerprint/index.
    broken_crc = bytearray(snapshot)
    broken_crc[-1] ^= 1
    wrong_layout = bytearray(snapshot)
    wrong_layout[20] ^= 1
    _fix_crc(wrong_layout)
    duplicate = bytearray(snapshot)
    cursor = 20 + 96
    for _ in range(3):
        size, = struct.unpack_from("<I", duplicate, cursor)
        cursor += 4 + size
    count, arena_size = struct.unpack_from("<II", duplicate, cursor)
    cursor += 8
    assert count >= 2 and arena_size > 0
    duplicate[cursor + 20:cursor + 24] = duplicate[cursor:cursor + 4]
    _fix_crc(duplicate)
    for index, (data, expected) in enumerate(((broken_crc, "size/checksum"),
                                               (wrong_layout, "layout fingerprint"),
                                               (duplicate, "duplicate dump Data ID"))):
        invalid = tmp_path / f"invalid-{index}.opdump"
        invalid.write_bytes(data)
        never = tmp_path / f"never-{index}.opdump"
        fail = _run(prefix + ["--load-tuning", invalid, "--dump-tuning", never],
                    _workdir(tmp_path / f"bad-{index}"), ok=False)
        assert expected in fail.stderr and not never.exists()
    unknown_group = _run(prefix + ["--load-tuning", package, "--tuning-group", "missing"],
                         _workdir(tmp_path / "bad-group"), ok=False)
    assert "unknown selected group ID" in unknown_group.stderr

    # Normal offline playback now receives the same data from either loader.
    source_run = _workdir(tmp_path / "audio-portable")
    dump_run = _workdir(tmp_path / "audio-dump")
    _run(prefix + ["--load-tuning", package], source_run)
    _run(prefix + ["--load-tuning", first], dump_run)
    name = "outputs/crossover_lr4.wav"
    assert (source_run / name).stat().st_size > 44
    assert (source_run / name).read_bytes() == (dump_run / name).read_bytes()

def test_native_portable_changed_graph_applies_actual_current_numeric_id(tmp_path):
    import yaml
    from orpheus_core.project import ProjectLoader
    from orpheus_core.registry import Registry
    from orpheus_core.tuning_import import inspect_model
    host=Path(os.environ.get("ORPHEUS_TEST_HOST",ROOT/"build"/("orpheus_runtime.exe" if os.name=="nt" else "orpheus_runtime")))
    components=Path(os.environ.get("ORPHEUS_TEST_COMPONENTS",ROOT/"build/components"))
    if not host.is_file() or not components.is_dir():
        pytest.skip("native host/components not built")
    reg=Registry([ROOT/"components"]);reg.scan()
    old=inspect_model(ProjectLoader(reg).load(PROJECT),reg)
    graph=yaml.safe_load(PROJECT.read_text(encoding="utf8"))
    graph["graph"]["nodes"][1]["id"]="replacement"
    graph["graph"]["nodes"].insert(1,dict(id="new_gain",component="orpheus.builtin.gain",params=dict(channels=2,gain_mode=1,gain_linear=1)))
    edges=graph["graph"]["connections"]
    edges[0]["to"]="new_gain:in"
    edges.insert(1,{"from":"new_gain:out","to":"replacement:in"})
    edges[2]["from"]="replacement:out"
    source=tmp_path/"new.yaml";source.write_text(yaml.safe_dump(graph,allow_unicode=True),encoding="utf8")
    new=inspect_model(ProjectLoader(reg).load(source),reg)
    def id_of(binding):
        return next(s["data_id"] for s in binding.slots if s["node"]=="lr4" and s["slot"]=="processing_enabled")
    new_id=id_of(new)
    assert id_of(old)!=new_id
    plan=tmp_path/"host.plan.json"
    plan.write_text(json.dumps(new.host_plan(),ensure_ascii=False),encoding="utf8")
    package=tmp_path/"old.ophtune"
    obj=dict(version=1,compatibility=old.compatibility,groups=[dict(id="preset",name="Preset",metadata={},entries=[
        dict(instance_path=["lr4"],slot="processing_enabled",dtype="i32",shape=[],value=0),
        dict(instance_path=["peq"],slot="processing_enabled",dtype="i32",shape=[],value=0),
        dict(instance_path=["lr4"],slot="coefs_per_channel",dtype="f32",shape=[1],value=[1.0]),
    ])])
    package.write_bytes(encode_binary(parse_package(obj)))
    result=_run([host,plan,components,"--load-tuning",package,"--dump-tuning",tmp_path/"snapshot.opdump","--rr",new_id],_workdir(tmp_path/"load-portable"))
    assert "readbacks=1" in result.stderr and "matched=1" in result.stderr and "fingerprint_matches=0" in result.stderr
    assert "file_only_or_unavailable=1" in result.stderr and "incompatible=1" in result.stderr
    assert f"RVALUE {new_id:#x} 0" in result.stdout
    # Exercise the real editor staging/receipt code against the very same
    # changed runtime, without launching the interactive server or devices.
    from types import SimpleNamespace
    from orpheus_core.server.editor_tuning import EditorTuning, EditorTuningError
    from orpheus_core.tuning_package import decode_package
    editor=EditorTuning(tmp_path)
    rec=SimpleNamespace(path=source,name="changed",revision="1")
    editor.import_file(rec,new,"original.ophtune",package.read_bytes())
    status=editor.status(rec,new)
    assert status["selected_valid"] and status["selected_match"]["matched"]==1 and status["last_application"] is None
    launch=editor.begin(rec,new)
    assert dict(decode_package(launch.package_path.read_bytes()).compatibility)==new.compatibility
    assert len(decode_package(launch.package_path.read_bytes()).groups[0].entries)==1
    _run([host,launch.plan,components,"--load-tuning",launch.package_path,"--tuning-group","preset",
          "--tuning-receipt",launch.receipt,"--dump-tuning",launch.start],_workdir(tmp_path/"editor-load"))
    editor.finish(rec,launch)
    status=editor.status(rec,new)
    assert status["last_application"]["status"]=="loaded" and status["last_application"]["verified"]==1
    assert status["last_application"]["match"]["matched"]==1 and status["last_application"]["match"]["file_only"]==1
    assert status["snapshot"]["available"]
    assert len(editor._package(rec,editor._state(rec)).groups[0].entries)==3
    obj["groups"][0]["entries"].pop(0)
    package.write_bytes(encode_binary(parse_package(obj)))
    editor.import_file(rec,new,"no-match.ophtune",package.read_bytes())
    status=editor.status(rec,new)
    assert not status["selected_group_ids"] and not status["selected_valid"] and status["last_application"] is None
    assert status["package"]["groups"][0]["match"]["matched"]==0
    with pytest.raises(EditorTuningError,match="no compatible entries"):
        editor.select(rec,new,["preset"])
    fail=_run([host,plan,components,"--load-tuning",package,"--dump-tuning",tmp_path/"never.opdump"],_workdir(tmp_path/"no-match"),ok=False)
    assert "no compatible entries" in fail.stderr and not (tmp_path/"never.opdump").exists()
