"""Orthogonal source presentation; family never confers scheduling or debug rights."""

_SOURCE_FAMILIES = {
    "beat_trigger": ("task_source", "timer", "trigger_divider", "trigger_selector", "trigger_counter", "one_shot"),
    "test_signal": ("signal_gen", "sweep_gen", "constant_source", "host_tone"),
    "file_replay": ("wav_in", "mp3_in"),
    "host_data": ("buffer_source", "host_audio"),
    "hardware_audio": ("device_in", "embed_in", "sport_tdm_in"),
}
_BUILTIN_FAMILIES = {f"orpheus.builtin.{name}": family
                     for family, names in _SOURCE_FAMILIES.items() for name in names}


def source_family(info):
    return _BUILTIN_FAMILIES.get(info.id)


def source_instance_role(node, config, task, info, dispatch, flow_mode):
    """Classify an active compiled instance; declarations cannot promote a root."""
    if flow_mode == "task_sequence" and task.get("source") == node:
        return "task_entry" if task.get("activation") else "drive_root"
    host_input = any(row["access"] == "write" and not row["connected"]
                     and config["port_signatures"].get(row["port"], {}).get("type") == "audio"
                     for row in config.get("host_ports", ()))
    if host_input or (info and info.manifest.get("clock_source") is True):
        return "driven_source" if dispatch else "data_only"
    return None
