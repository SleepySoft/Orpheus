"""区分模型定义、环境实例及其可用组件。只检查当前要执行的图。"""
from .compiler import CompileError
from .project import PortRef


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
    visited = set()

    def visit(graph, owner=None, *, in_model=False):
        # 普通复合定义可以同时出现在环境和模型：不能因先校验环境实例而跳过模型校验。
        instances = {}
        for node in graph.nodes.values():
            key = node.component.removeprefix("sub:")
            sub = definitions.get(key)
            if sub:
                is_model = key in models
                if not in_model and is_model:
                    instances[node.id] = sub
                child_in_model = in_model or is_model
                used.add(key)
                context = (key, child_in_model)
                if context not in visited:
                    visited.add(context)
                    visit(sub.graph, sub, in_model=child_in_model)
                continue
            # 独立导出的外层是生成器构造的调用骨架，不是用户编辑的环境。
            if standalone and owner is None:
                continue
            info = registry.get(node.component) if registry else None
            if info is None:
                raise CompileError(f"组件不存在：{node.component}（节点 {node.id}）")
            if in_model and component_role(info.manifest) == "environment":
                raise CompileError(f"模型 {owner.id} 中的 {node.id} 是环境组件，请放入环境图")

        if in_model or (standalone and owner is None):
            return

        def check_ref(ref, direction):
            sub = instances.get(ref.node_id)
            if sub and not any(p.id == ref.port_id and p.direction == direction
                               and p.model_port is not None for p in sub.ports):
                raise CompileError(f"环境绑定 {ref} 已失效，模型 {sub.id} 没有对应的模型端口，请重新接线")

        edges = [*graph.connections, *graph.drive_connections]
        if owner is None:
            edges.extend([*project.drive_connections, *project.control_connections])
        for edge in edges:
            check_ref(edge.from_ref, "output")
            check_ref(edge.to_ref, "input")
        if owner is not None:
            # 环境复合组件的公开映射也不能成为穿透模型私有接口的后门。
            for port in [*owner.ports, *owner.public_parameters]:
                try:
                    ref = PortRef.parse(port.maps_to)
                except ValueError:
                    continue  # 由复合组件契约验证给出原有的格式错误
                check_ref(ref, port.direction)
        for name, sub in instances.items():
            if not any(p.model_port is not None for p in sub.ports):
                raise CompileError(f"环境中的模型实例 {name} 尚未声明模型端口")

    visit(project.graph)
    return [sub for sub in project.subcomponents if sub.id in used]
