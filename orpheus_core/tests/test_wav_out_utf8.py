"""同一条双声道信号落到中英文路径，两种宿主入口都应产生相同的 PCM16。"""
import wave

from orpheus_core.project import Connection, Graph, Node, PortRef, Project
from orpheus_core.registry import Registry
from test_dynamic_interface_delivery import run_backend
from test_interface_delivery import ROOT, audio, compile_delivery_backends, create_component, scalar
from test_table_interfaces import four_entry_harness
from test_wav_out_interfaces import SOURCE


def test_wav_out_utf8_parent_and_filename(tmp_path):
    source = create_component(tmp_path, "wav_source", {
        "out": audio("output", channels=2, drive_port_no=1),
        "calls": scalar("int", 0), "last": scalar("float", 0), "frame": scalar("int", 0),
    }, SOURCE.replace("@CHANNELS@", "2"), source=True)
    manifests = [source, ROOT / "components/orpheus/builtin/wav_out/component.yaml"]
    registry = Registry()
    for manifest in manifests:
        registry.add_manifest(manifest)

    # 父目录特意留给组件创建；勿预建或仅检查进程退出码。
    plain = tmp_path / "output" / "audio.wav"
    named = tmp_path / "测量 结果" / "左右声道.wav"
    nodes = {"source": Node("source", "orpheus.test.wav_source")}
    edges = []
    for name, path in (("plain", plain), ("named", named)):
        nodes[name] = Node(name, "orpheus.builtin.wav_out", params={
            "file_path": str(path), "channels": 2,
        })
        edges.append(Connection(PortRef("source", "out"), PortRef(name, "in")))
    project = Project(flow_mode="task_sequence", block_size=8, sample_rate=48000,
                      graph=Graph(nodes=nodes, connections=edges))
    harness = four_entry_harness().replace('"capture"', '"source"')
    harness = harness.replace("    return 0;\n}", "#ifndef DYNAMIC\n"
                              "    orpheus_generated_teardown();\n#endif\n    return 0;\n}")
    case = compile_delivery_backends(tmp_path, registry, project, manifests, harness)
    expected = None
    for backend in ("dynamic", "generated_backend"):
        for mode in (0, 1):
            result, rows = run_backend(case, backend, mode)
            assert result.returncode == 0, (backend, mode, result.stdout, result.stderr)
            assert rows == [[0, 2, 0, 0], [1, 4, 0, 8]]
            assert named.is_file() and plain.is_file(), (backend, mode, result.stderr)
            with wave.open(str(named), "rb") as wav:
                assert wav.getparams()[:4] == (2, 2, 48000, 32)
                assert any(wav.readframes(32))
            if expected is None:
                expected = plain.read_bytes()
            assert plain.read_bytes() == named.read_bytes() == expected
            # 下个入口必须再次创建准确的文件名与目录，不能复用上次结果。
            for path in (plain, named):
                path.unlink()
                path.parent.rmdir()
