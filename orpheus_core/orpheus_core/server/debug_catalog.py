"""Component capability metadata; graph admission remains with debug preflight."""

import sys
from pathlib import Path

from orpheus_core.server import debug_workspace


def source_debug_profile(info, builtin_root: Path | None):
    # Match the runtime's policy; a project may not impersonate a builtin.
    if not info.id.startswith("orpheus.builtin.") or builtin_root is None:
        return {"debug_inputs": []}
    local = info.id.rsplit(".", 1)[-1]
    expected = builtin_root / local / "component.yaml"
    if info.manifest_path.resolve() != expected or info.package_type != "source":
        return {"debug_inputs": []}
    workspace_kind = debug_workspace.workspace_debug_source_kind(info.id)
    supported = set()
    if workspace_kind is not None:
        supported.add("graph")
    if local in {"task_source", "host_audio", "host_tone"}:
        supported.update(("graph", "host_replay"))
    if local == "device_in" and sys.platform == "win32":
        supported.add("device")
    return {
        "debug_inputs": sorted(supported),
        **({"graph_input_kind": workspace_kind} if workspace_kind else {}),
        **({"generated_capture_replay": True} if local in {"embed_in", "sport_tdm_in"} else {}),
    }
