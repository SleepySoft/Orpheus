# BAF 历史组件与回归快照

此目录保存 2026-12-10 从内置库迁出的模型专用实现、旧样例和定向测试。
它不在默认 Registry 或组件 CMake 扫描范围内，也不出现在示例菜单中。
`components/` 是历史快照，保留原 ID、源码、生成物及参数，供追溯和验证；
当前研究工程自己的实现保存在 `workspace/ExperimentalModel` 的独立仓库。
二者不应靠修改快照来同步演进。

旧 `orpheus.builtin.*` ID 只为已有 YAML 和 ABI 符号兼容而保留；
ID 前缀不再意味着全局安装，使用者必须显式导入 manifest。
`shared-components.yaml` 给此归档中的历史工程提供导出表。

旧耳机示例及其专用依赖保存在 `examples/recycled/legacy-2026-12/headphone_music_player/`。
推荐使用新的 `examples/01_music_player/project.yaml`，其播放、音调与平衡均由公用组件组合。

## 运行归档回归

在仓库根目录，用现有工具链显式配置这些源码及测试目录：

```powershell
$archiveDirs = (Get-ChildItem recycled/baf/components -Directory).FullName
$archiveDirs += (Resolve-Path recycled/baf/tests).Path
python -c "from pathlib import Path; import sys; from orpheus_core.builder import ComponentBuilder; from orpheus_core.registry import Registry; ComponentBuilder(Path.cwd(), Path('build'), Registry()).configure(['-DORPHEUS_EXTRA_COMPONENT_DIRS=' + sys.argv[1]])" ($archiveDirs -join ';')
cmake --build build
ctest --test-dir build --output-on-failure
python -m pytest recycled/baf/tests/python
```

完成历史回归后，用 `-DORPHEUS_EXTRA_COMPONENT_DIRS=` 清除额外构建目录。
归档中还保留了此前已有的模型验收测试；其中部分依赖已废弃的历史工程或本机参考源码，
不能将其结果当作当前 ASM/ENT 的算法验收。
