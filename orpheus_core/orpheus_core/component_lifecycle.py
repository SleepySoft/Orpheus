"""界面与运行共用的组件生命周期状态；生成不会隐式编译，构建不会隐式覆盖生成区。"""
import yaml
import jsonschema

from orpheus_core.component_codegen import check_generated, generate_component
from orpheus_core.registry import Registry


def component_status(info, builder):
    state = builder.component_build_state(info.id)
    validation = None
    fresh = None
    try:
        fresh = Registry().add_manifest(info.manifest_path)
        if fresh.id != info.id:
            raise ValueError("组件 ID 已变化，请先修正工程导入并重新加载")
    except (ValueError, OSError, yaml.YAMLError, jsonschema.ValidationError) as error:
        validation = str(error)
    source = info.package_type == "source" and not info.manifest.get("execution", {}).get("none")
    modern = bool(source and "interfaces" in info.manifest)
    generation_error = None
    if modern and not validation:
        try:
            check_generated(info.manifest_path)
        except (ValueError, OSError, yaml.YAMLError, jsonschema.ValidationError) as error:
            generation_error = str(error)
    current = bool(source and not validation and not generation_error and state["current"])
    return {"hash": state["hash"], "validation": {"ok": validation is None, "message": validation or "声明校验通过"},
            "generation": {"supported": modern, "current": modern and not validation and not generation_error,
                           "message": validation or generation_error or ("生成物已是最新" if modern else "此组件不需要 ABI 代码生成")},
            "build": {"supported": source, "current": current, "changed_files": state["changed_files"],
                      "message": validation or generation_error or (state["reason"] if source else "复合／声明／二进制组件无需本地源码构建")},
            "can_generate": modern and not validation,
            "can_build": source and not validation and not generation_error}


def validate_component(info):
    fresh = Registry().add_manifest(info.manifest_path)
    if fresh.id != info.id:
        raise ValueError("组件 ID 已变化，请修正导入后重新加载")
    return fresh


def regenerate_component(info):
    validate_component(info)
    if info.package_type != "source" or "interfaces" not in info.manifest:
        raise ValueError("此组件不支持 ABI 代码生成")
    return generate_component(info.manifest_path)
