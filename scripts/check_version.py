#!/usr/bin/env python3
"""双分支版本号一致性校验。

两分支从 v0.6.5 起同版本发布：改版本号时两个仓库必须一起改。
在任一分支执行 `python scripts/check_version.py`，若隔壁分支目录存在会一并比对。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
SIBLINGS = {"mojave-harness": "centos-harness", "centos-harness": "mojave-harness"}


def read_version(root: Path) -> str:
    p = root / "VERSION"
    if not p.is_file():
        return ""
    return p.read_text(encoding="utf-8").strip()


def spots(root: Path, v: str) -> dict[str, bool]:
    init = (root / "harness" / "__init__.py").read_text(encoding="utf-8")
    app = (root / "app.py").read_text(encoding="utf-8")
    html = (root / "index.html").read_text(encoding="utf-8")
    login = root / "login.html"
    out = {
        "VERSION": read_version(root) == v,
        "harness/__init__.py": f'__version__ = "{v}"' in init,
        "app.py FastAPI": f'version="{v}"' in app,
        "app.py health": f'"version": "{v}"' in app,
        "index.html asfoot": f"v{v} · © 2026" in html,
    }
    if login.is_file():
        out["login.html"] = f"v{v} · © 2026" in login.read_text(encoding="utf-8")
    return out


def main() -> int:
    v = read_version(HERE)
    if not re.fullmatch(r"\d+\.\d+\.\d+", v):
        print(f"[FAIL] VERSION 文件缺失或格式不对：{v!r}", file=sys.stderr)
        return 1
    ok = True
    for name, good in spots(HERE, v).items():
        print(f"  {'OK ' if good else 'FAIL'} {HERE.name}/{name}")
        ok &= good
    other = SIBLINGS.get(HERE.name)
    if other:
        sib = HERE.parent / other
        if (sib / "VERSION").is_file():
            ov = read_version(sib)
            same = ov == v
            print(f"  {'OK ' if same else 'FAIL'} 双分支一致：{HERE.name}={v} / {other}={ov}")
            ok &= same
            if not same:
                for name, good in spots(sib, ov).items():
                    print(f"       {'OK ' if good else 'FAIL'} {other}/{name}")
                    ok &= good
        else:
            print(f"  SKIP 隔壁分支 {other} 不在同一目录（独立发版时由各自 CI 校验）")
    print(("[OK] 版本号一致：" if ok else "[FAIL] 版本号不一致：") + v)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
