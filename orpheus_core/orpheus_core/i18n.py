"""组件元数据与文档的本地化解析。

约定：
- 组件清单（component.yaml）与 README.md 始终是默认语言（中文）源文件，不参与校验逻辑。
- 多语言元数据使用同目录后缀文件：component.<语言>.yaml，只写需要覆盖的显示字段：
    name / category / description
    ports:      {<port id>: {name, description}}
    parameters: {<param id>: {name, description, options: {<value>: <label>} 或 [{value, label}]}}
    bulk_slots: {<slot id>: {name, description}}
- 多语言文档同样使用后缀文件：README.<语言>.md（例如 README.en.md）。
- 请求语言按 BCP 47 逐级回退：en-US -> en；非默认语言找不到对应文件时回退到默认文件。
- 新增语言不需要改动代码：在组件目录放入对应后缀文件即可。
"""
from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import yaml

DEFAULT_LANGUAGE = "zh-CN"
_DEFAULT_BASE = "zh"
_SUFFIX_LANGUAGE = re.compile(r"^[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*$")
_COMPONENT_LOCALE_FILE = re.compile(r"^component\.[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*\.ya?ml$", re.IGNORECASE)
_CACHE: dict[tuple[str, float], Any] = {}


def normalize_language(lang: str | None) -> str:
    """规范化语言标签，只保留字母数字与连字符。"""
    if not lang:
        return ""
    return re.sub(r"[^A-Za-z0-9-]", "", str(lang).strip().replace("_", "-")).strip("-")


def language_candidates(lang: str | None) -> list[str]:
    """en-US -> ['en-US', 'en']；非法标签返回空列表。"""
    tag = normalize_language(lang)
    if not tag:
        return []
    parts = [part for part in tag.split("-") if part]
    return ["-".join(parts[:index]) for index in range(len(parts), 0, -1)]


def is_default_language(lang: str | None) -> bool:
    tag = normalize_language(lang)
    if not tag:
        return True
    return tag.split("-")[0].lower() == _DEFAULT_BASE


def resolve_suffixed_file(directory: Path, stem: str, suffix: str, lang: str | None) -> Path | None:
    """在目录中查找 <stem>.<语言><suffix>，按语言回退链返回第一个存在的文件。"""
    directory = Path(directory)
    if not directory.is_dir() or is_default_language(lang):
        return None
    candidates = language_candidates(lang)
    if not candidates:
        return None
    index: dict[str, Path] = {}
    pattern = re.compile(
        rf"^{re.escape(stem)}\.([A-Za-z0-9]+(?:-[A-Za-z0-9]+)*){re.escape(suffix)}$", re.IGNORECASE)
    try:
        entries = sorted(directory.iterdir(), key=lambda item: item.name.lower())
    except OSError:
        return None
    for entry in entries:
        match = pattern.match(entry.name)
        if match and entry.is_file() and not entry.is_symlink():
            index.setdefault(match.group(1).lower(), entry)
    for tag in candidates:
        hit = index.get(tag.lower())
        if hit is not None:
            return hit
    return None


def is_component_locale_file(name: str) -> bool:
    """判断是否为组件元数据本地化后缀文件（不参与构建输入指纹）。"""
    return bool(_COMPONENT_LOCALE_FILE.match(name))


def localized_component_sidecar(directory: Path, lang: str | None) -> Path | None:
    """组件元数据本地化文件：component.<语言>.yaml（兼容 .yml）。"""
    return (resolve_suffixed_file(directory, "component", ".yaml", lang)
            or resolve_suffixed_file(directory, "component", ".yml", lang))


def localized_readme_path(directory: Path, lang: str | None = None) -> Path | None:
    """组件文档路径：非默认语言优先 README.<语言>.md，缺失时回退默认 README.md。"""
    directory = Path(directory)
    default = directory / "README.md"
    if not is_default_language(lang):
        localized = resolve_suffixed_file(directory, "README", ".md", lang)
        if localized is not None:
            return localized
    if default.is_file() and not default.is_symlink():
        return default
    return resolve_suffixed_file(directory, "README", ".md", DEFAULT_LANGUAGE)


def _load_yaml_cached(path: Path) -> Any:
    resolved = path.resolve()
    try:
        mtime = resolved.stat().st_mtime
    except OSError:
        return {}
    key = (str(resolved), mtime)
    if key not in _CACHE:
        try:
            loaded = yaml.safe_load(resolved.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, yaml.YAMLError):
            loaded = {}
        _CACHE[key] = loaded if isinstance(loaded, dict) else {}
    return _CACHE[key]


def _apply_option_labels(parameter: dict[str, Any], override: Any) -> None:
    options = parameter.get("options")
    if not isinstance(options, list):
        return
    mapping: dict[str, str] = {}
    if isinstance(override, dict):
        mapping = {str(key): str(value) for key, value in override.items() if isinstance(value, str)}
    elif isinstance(override, list):
        for item in override:
            if isinstance(item, dict) and "value" in item and isinstance(item.get("label"), str):
                mapping[str(item["value"])] = item["label"]
    if not mapping:
        return
    for option in options:
        if isinstance(option, dict) and str(option.get("value")) in mapping:
            option["label"] = mapping[str(option.get("value"))]
        elif isinstance(option, str) and option in mapping:
            option_index = options.index(option)
            options[option_index] = {"value": option, "label": mapping[option]}


def apply_component_locale(data: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """把本地化覆盖应用到组件目录字典（原地修改并返回）。"""
    if not isinstance(overlay, dict):
        return data
    for key in ("name", "category", "description"):
        if isinstance(overlay.get(key), str) and overlay[key].strip():
            data[key] = overlay[key]
    for section in ("ports", "parameters", "bulk_slots"):
        overrides = overlay.get(section)
        if not isinstance(overrides, dict):
            if section != "bulk_slots":
                continue
            overrides = {}
        parameter_overrides = overlay.get("parameters") if section == "bulk_slots" else None
        for item in data.get(section) or []:
            if not isinstance(item, dict):
                continue
            override = overrides.get(item.get("id"))
            if override is None and isinstance(parameter_overrides, dict):
                override = parameter_overrides.get(item.get("id"))
            if not isinstance(override, dict):
                continue
            if isinstance(override.get("name"), str) and override["name"].strip():
                item["name"] = override["name"]
            if isinstance(override.get("description"), str):
                item["description"] = override["description"]
            if isinstance(override.get("unit"), str):
                item["unit"] = override["unit"]
            _apply_option_labels(item, override.get("options"))
    return data


def localize_component_dict(info: Any, data: dict[str, Any], lang: str | None) -> dict[str, Any]:
    """按语言返回组件目录字典副本；无对应文件时返回原字典。"""
    if not lang or is_default_language(lang):
        return data
    sidecar = localized_component_sidecar(Path(info.root_dir), lang)
    if sidecar is None:
        return data
    overlay = _load_yaml_cached(sidecar)
    if not overlay:
        return data
    return apply_component_locale(copy.deepcopy(data), overlay)


def localized_component_meta(info: Any, lang: str | None) -> dict[str, Any]:
    """只取组件 name/description 的本地化结果（资源浏览器等轻量场景）。"""
    base = {"name": info.manifest.get("name", info.id),
            "description": info.manifest.get("description", "")}
    if not lang or is_default_language(lang):
        return base
    sidecar = localized_component_sidecar(Path(info.root_dir), lang)
    if sidecar is None:
        return base
    overlay = _load_yaml_cached(sidecar)
    if isinstance(overlay.get("name"), str) and overlay["name"].strip():
        base["name"] = overlay["name"]
    if isinstance(overlay.get("description"), str):
        base["description"] = overlay["description"]
    return base


def list_localized_readmes(directory: Path) -> list[Path]:
    """列出目录中所有 README 语言变体（供资源浏览）。"""
    directory = Path(directory)
    if not directory.is_dir():
        return []
    pattern = re.compile(r"^README(?:\.[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)?\.md$", re.IGNORECASE)
    return sorted((entry for entry in directory.iterdir()
                   if entry.is_file() and not entry.is_symlink() and pattern.match(entry.name)),
                  key=lambda item: item.name.lower())