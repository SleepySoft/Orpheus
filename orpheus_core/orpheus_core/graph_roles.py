"""区分模型定义、环境实例及其可用组件。只检查当前要执行的图。"""
from .compiler import CompileError


def component_role(manifest):
    """旧声明沿用已有的宿主能力。分类不依赖组件 ID、目录和显示名称。"""
    if (manifest.get("clock_source") or manifest.get("bridge_config")
            or manifest.get("execution", {}).get("none")
            or any(port.get("host_binding") for port in manifest.get("ports", []))):
        return "environment"
    return manifest.get("graph_role", "algorithm")


def model_ids(project):
    return set(project.extra.get("models", [])) | {
        sub.id for sub in project.subcomponents if any(p.model_port is not None for p in sub.ports)
    }


def check_graph_roles(project, registry, *, standalone=False):
    """模型可以独立生成。未引用的模型草稿和非活动环境均不参加校验。"""
    models = model_ids(project)
    if not models and "models" not in project.extra:
        return project.subcomponents
    definitions = {s.id: s for s in project.subcomponents}
    used = set()
    instances = {}

    def visit(graph, owner=None):
        for node in graph.nodes.values():
            key = node.component.removeprefix("sub:")
            sub = definitions.get(key)
            if sub:
                if owner is None:
                    if key not in models:
                        raise CompileError(f"环境中的 {node.id} 是普通复合组件，只能放置环境组件或模型实例")
                    instances[node.id] = sub
                if key not in used:
                    used.add(key)
                    visit(sub.graph, key)
                continue
            # 独立导出的外层是生成器构造的调用骨架，不是用户编辑的环境。
            if standalone and owner is None:
                continue
            info = registry.get(node.component) if registry else None
            if info is None:
                raise CompileError(f"组件不存在：{node.component}（节点 {node.id}）")
            role = component_role(info.manifest)
            if owner is None and role != "environment":
                raise CompileError(f"环境中的 {node.id} 是算法或功能组件，请放入模型图")
            if owner is not None and role == "environment":
                raise CompileError(f"模型 {owner} 中的 {node.id} 是环境组件，请放入环境图")

    visit(project.graph)
    if not standalone:
        for edge in [*project.graph.connections, *project.drive_connections, *project.control_connections]:
            for ref, direction in ((edge.from_ref, "output"), (edge.to_ref, "input")):
                sub = instances.get(ref.node_id)
                if sub and not any(p.id == ref.port_id and p.direction == direction
                                   and p.model_port is not None for p in sub.ports):
                    raise CompileError(f"环境绑定 {ref} 已失效，模型 {sub.id} 没有对应的模型端口，请重新接线")
        for name, sub in instances.items():
            if not any(p.model_port is not None for p in sub.ports):
                raise CompileError(f"环境中的模型实例 {name} 尚未声明模型端口")
    return [sub for sub in project.subcomponents if sub.id in used]
