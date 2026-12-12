"""把系列内配方复制为完整目录工程，保留组件、素材和说明，不覆盖现有目录。

python scripts/materialize_example_recipe.py 02_system_equalizer/recipe_fir_banks.yaml workspace/learn_eq
随后刷新界面工程列表并打开 learn_eq。不要单独上传依赖本地素材/组件的裸 YAML。
"""
import argparse
import json
from pathlib import Path
import shutil

import yaml

ROOT=Path(__file__).resolve().parents[1]


def materialize(example, output):
    catalog=json.loads((ROOT/"examples/catalog.json").read_text(encoding="utf-8"))
    key=Path(example).as_posix().rstrip("/")
    entries={s["id"]+"/"+c["file"]:(s,c) for s in catalog["series"] for c in s["cases"]}
    if key not in entries:
        key+="/project.yaml"
    if key not in entries:
        raise ValueError(f"未知系列或配方：{example}；请查看 examples/README.md")
    series,case=entries[key]
    source=ROOT/"examples"/series["id"]
    destination=Path(output).resolve()
    if destination.exists():
        raise FileExistsError(f"目标目录已存在，不覆盖：{destination}")
    if destination.is_relative_to((ROOT/"examples").resolve()):
        raise ValueError("请输出到 workspace 或独立目录，不写入正式 examples")
    shutil.copytree(source,destination)
    document=yaml.safe_load((destination/case["file"]).read_text(encoding="utf-8"))
    document.setdefault("metadata",{})["name"]=destination.name
    (destination/"project.yaml").write_text(yaml.safe_dump(document,allow_unicode=True,sort_keys=False,width=105),encoding="utf-8",newline="\n")
    (destination/"notes.md").write_text(f"# {case['title']}\n\n{document['metadata'].get('description','')}\n\n"
        f"本工程由 `{key}` 复制；完整操作及边界见 README 中对应配方。\n",encoding="utf-8",newline="\n")
    return destination


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("example")
    parser.add_argument("output",help="新的目录工程路径，不能覆盖现有目录")
    args=parser.parse_args()
    print("已创建完整配方工程：",materialize(args.example,args.output))
