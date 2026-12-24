"""只读组件资源目录：仅公开包内文本，文件读取再次校验目录边界。"""
from pathlib import Path
import os

from fastapi import HTTPException

from orpheus_core.i18n import list_localized_readmes

LANGUAGES = {".c": "c", ".h": "c", ".cpp": "cpp", ".hpp": "cpp", ".cc": "cpp",
             ".yaml": "yaml", ".yml": "yaml", ".json": "json", ".md": "markdown",
             ".cmake": "cmake", ".txt": "text", ".py": "python", ".s": "text",
             ".inc": "c", ".in": "text"}
EXCLUDED = {"build", "__pycache__", "node_modules", "logs", "outputs"}
MAX_BYTES = 2 * 1024 * 1024


def resource_files(info):
    root = info.root_dir.resolve()
    # 平铺的复合声明可能与其它组件共用 definitions，不能遍历整个共享目录。
    def package_files():
        for directory, folders, names in os.walk(root, followlinks=False):
            folders[:] = sorted(folder for folder in folders if not folder.startswith(".")
                                and folder not in EXCLUDED and not (Path(directory) / folder).is_symlink())
            for name in sorted(names):
                yield Path(directory) / name

    if info.manifest_path.name == "component.yaml":
        candidates = package_files()
    else:
        # 平铺复合声明可能与其它组件共用 definitions，只列出自身文件及语言变体文档。
        candidates = [info.manifest_path, *list_localized_readmes(info.root_dir)]
        if getattr(info, "layout_path", None):
            candidates.append(info.layout_path)
    files = []
    for path in candidates:
        if not path.resolve().is_relative_to(root):
            continue
        relative = path.relative_to(root)
        if any(part.startswith(".") or part in EXCLUDED for part in relative.parts):
            continue
        if path.is_symlink() or not path.resolve().is_relative_to(root) or not path.is_file():
            continue
        if path.suffix.lower() not in LANGUAGES:
            continue
        name = relative.as_posix()
        group = ("声明" if path == info.manifest_path else "说明" if path.suffix.lower() == ".md"
                 else "生成代码" if relative.parts[0] == "generated"
                 else "声明" if path.suffix.lower() in {".yaml", ".yml", ".json"}
                 else "构建" if path.name == "CMakeLists.txt" or path.suffix == ".cmake"
                 else "源码")
        size = path.stat().st_size
        files.append({"path": name, "group": group, "size": size,
                      "language": "cmake" if path.name == "CMakeLists.txt" else LANGUAGES[path.suffix.lower()],
                      "readable": size <= MAX_BYTES})
        if len(files) >= 1000:
            break
    return sorted(files, key=lambda item: item["path"])


def read_resource(info, name):
    # 清单匹配同时拒绝绝对路径、父目录、反斜杠、隐藏文件及非文本扩展名。
    entry = next((item for item in resource_files(info) if item["path"] == name), None)
    if entry is None:
        raise HTTPException(404, "组件资源不存在或不允许访问")
    if not entry["readable"]:
        raise HTTPException(413, "文件超过 2 MiB，请在本地阅读")
    path = info.root_dir / name
    try:
        with path.open("rb") as handle:
            content = handle.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES:
            raise HTTPException(413, "文件超过 2 MiB，请在本地阅读")
        if b"\0" in content:
            raise UnicodeError()
        return {**entry, "content": content.decode("utf-8-sig")}
    except (UnicodeError, OSError) as error:
        raise HTTPException(422, "此文件不是可读取的 UTF-8 文本") from error
