"""环境预设按模型端口定位，释放快照只绑定匹配的任务和资源。"""
from types import SimpleNamespace

import pytest

from orpheus_core.compiler import CompileError
from orpheus_core.model_drives import bind_snapshot
from orpheus_core.server.observation import workbench_profile


def test_environment_selectors():
    plan = SimpleNamespace(schedule={"tick": 32}, sample_rate=48000, model_releases=[])
    targets = [
        dict(node="m__render", name="pcm", kind="output", channels=2, modes=["publication"]),
        dict(node="m__task__counter", name="n", kind="slot", channels=1, modes=["block_end"]),
        dict(node="generated", name="generated", reference="m:B", kind="task"),
    ]
    bindings = [dict(origin="m:out", endpoint="m__render:pcm", model_port={})]
    profile = dict(blocks=120, tracks=[dict(port="m:out", channel=1)], probes=["m/task/counter:n"])

    def resolve(**changes):
        return workbench_profile(plan, targets, {**profile, **changes}, bindings)

    result = resolve()
    assert result["duration_seconds"] == 0.08
    assert [t["reference"] for t in result["tracks"]] == ["m:out", "m/task/counter:n", "m:B"]
    assert len(resolve(tasks=[])["tracks"]) == 2
    for invalid in (dict(tasks=["m:C"]), dict(tracks=[dict(port="m:out", channel=2)]),
                    dict(blocks=True), dict(probes=["m/task:gone"]), dict(tasks=["m:B", "m:B"])):
        with pytest.raises(ValueError):
            resolve(**invalid)


def test_snapshot_is_directional_and_single_writer():
    plan = SimpleNamespace(node_configs={"m__fft": {"task": "a"}, "m__slow__in": {"task": "b"}},
                           id_map=[
        dict(node="m__fft", key="payload", kind="PROBE", form="BULK", type="float", count=10),
        dict(node="m__fft", key="seq", kind="PROBE", form="SCALAR", type="int"),
        dict(node="m__slow__in", key="payload", kind="TUNE", form="BULK", type="float",
             count=10, double_bank=True),
        dict(node="m__slow__in", key="ready", kind="RTC", form="SCALAR", type="bool"),
    ])
    row = dict(instance="m", source_task="a", target_task="b", release="run")
    spec = {"from": "fft:payload", "sequence": "seq", "to": "slow/in:payload", "ready": "ready"}
    claimed = set()
    assert bind_snapshot(plan, row, "request", spec, claimed)["count"] == 10
    with pytest.raises(CompileError):
        bind_snapshot(plan, row, "request", spec, claimed)
    with pytest.raises(CompileError):
        bind_snapshot(plan, row, "response", spec, set())
    plan.id_map[2]["count"] = 9
    with pytest.raises(CompileError):
        bind_snapshot(plan, row, "request", spec, set())
