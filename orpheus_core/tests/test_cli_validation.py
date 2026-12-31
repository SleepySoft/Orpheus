from __future__ import annotations

import json
from pathlib import Path

import yaml
from click.testing import CliRunner

from orpheus_core.cli import cli

ROOT = Path(__file__).resolve().parents[2]


def test_validate_reports_success_and_failure(tmp_path: Path) -> None:
    valid = tmp_path / "valid.yaml"
    valid.write_text(yaml.safe_dump({
        "version": "0.1.0",
        "metadata": {"name": "valid"},
        "graph": {"nodes": [], "connections": []},
    }), encoding="utf-8")

    invalid = tmp_path / "invalid.yaml"
    invalid.write_text(yaml.safe_dump({
        "version": 123,
        "graph": {
            "nodes": [
                {
                    "id": "broken",
                    "component": "orpheus.builtin.does_not_exist",
                    "task": "missing",
                    "params": {"gain_db": "not-a-number"},
                }
            ],
            "connections": [],
        },
    }), encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(cli, ["--project-root", str(ROOT), "validate", str(invalid), "--json"])
    assert result.exit_code == 1
    payload = json.loads(result.output)
    assert payload["summary"]["checked"] == 1
    assert payload["summary"]["invalid"] == 1
    report = payload["projects"][0]
    assert report["valid"] is False
    assert report["stages"]["schema"] == "failed"
    assert report["stages"]["structure"] == "failed"
    assert report["stages"]["references"] == "failed"
    assert report["stages"]["compile"] == "skipped"
    messages = " ".join(issue["message"] for issue in report["issues"])
    assert "组件不存在" in messages
    assert "引用不存在的 Task" in messages

    result = runner.invoke(cli, ["--project-root", str(ROOT), "validate", str(valid)])
    assert result.exit_code == 0, result.output
    assert f"PASS {valid}" in result.output
    assert "1/1 valid" in result.output


def test_validate_reports_parameter_without_compile(tmp_path: Path) -> None:
    project = tmp_path / "parameter.yaml"
    project.write_text(yaml.safe_dump({
        "version": "0.1.0",
        "metadata": {"name": "parameter"},
        "graph": {
            "nodes": [{
                "id": "gain",
                "component": "orpheus.builtin.gain",
                "params": {"gain_db": -300.0, "channels": 1},
            }],
            "connections": [],
        },
    }), encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["--project-root", str(ROOT), "validate", str(project), "--no-compile", "--json"],
    )
    assert result.exit_code == 1, result.output
    payload = json.loads(result.output)
    report = payload["projects"][0]
    assert report["stages"]["structure"] == "passed"
    assert report["stages"]["references"] == "passed"
    assert report["stages"]["compile"] == "skipped"
    assert any(issue["stage"] == "component" for issue in report["issues"])


def test_full_build_uses_default_cmake_target_including_all_native_tests(tmp_path: Path, monkeypatch) -> None:
    from subprocess import CompletedProcess
    from orpheus_core.builder import ComponentBuilder

    (tmp_path / "components").mkdir()
    commands = []
    monkeypatch.setattr(ComponentBuilder, "configure", lambda self: None)

    def build(self, args):
        commands.append(args)
        return CompletedProcess(args, 0)

    monkeypatch.setattr(ComponentBuilder, "_run_cmake", build)
    result = CliRunner().invoke(cli, ["--project-root", str(tmp_path), "build"])
    assert result.exit_code == 0, result.output
    assert commands == [["cmake", "--build", str(tmp_path / "build")]]


def test_full_build_reports_native_build_error_from_stdout_and_stderr(tmp_path: Path, monkeypatch) -> None:
    from subprocess import CompletedProcess
    from orpheus_core.builder import ComponentBuilder

    (tmp_path / "components").mkdir()
    monkeypatch.setattr(ComponentBuilder, "configure", lambda self: None)
    monkeypatch.setattr(ComponentBuilder, "_run_cmake", lambda self, args:
                        CompletedProcess(args, 1, "compiler failure", "linker detail"))
    result = CliRunner().invoke(cli, ["--project-root", str(tmp_path), "build"])
    assert result.exit_code == 1
    assert "compiler failure" in result.output
    assert "linker detail" in result.output


def test_validate_bulk_array_and_graph_parameter_slot_examples() -> None:
    runner = CliRunner()
    result = runner.invoke(cli, [
        "--project-root", str(ROOT), "validate", "--json",
        str(ROOT / "examples/04_speaker_management/recipe_pool.yaml"),
        str(ROOT / "examples/15_parameter_slots_debug/project.yaml"),
    ])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["summary"]["valid"] == 2
    assert all(report["stages"]["compile"] == "passed" for report in payload["projects"])
