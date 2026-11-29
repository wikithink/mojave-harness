#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""重新生成绿色鲸鱼的 ICO / PNG（可选工具，只有想换颜色时才需要跑）。

运行时服务完全不需要这个脚本，也不需要 cairosvg / Pillow：
    - favicon.svg 是纯文本，直接改里面 .whale 的 fill 即可换颜色；
    - 想让 Mojave Safari 的 ICO / apple-touch-icon 也同步换色时，才跑本脚本。

    python3 -m pip install cairosvg Pillow     # 仅本脚本需要
    python3 scripts/make_favicon.py --color '#1fb573'

图标轮廓来自 DeepSeek Harness 官方 Web 前端 favicon.svg 的鲸鱼 path。
"""
from __future__ import annotations

import argparse
import io
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent


def main() -> None:
    ap = argparse.ArgumentParser(description="生成单色鲸鱼 favicon 的栅格版本")
    ap.add_argument("--color", default="#1fb573",
                    help="栅格图标颜色（默认 #1fb573，浅色/深色标签栏都清晰）")
    args = ap.parse_args()

    import cairosvg  # 延迟导入，运行时服务不依赖
    from PIL import Image

    svg_src = (HERE / "favicon.svg").read_text(encoding="utf-8")
    m = re.search(r'<path[^>]*\bd="([^"]+)"', svg_src, re.S)
    if not m:
        raise SystemExit("favicon.svg 里找不到鲸鱼 path")
    flat = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 50 50">'
            f'<path fill="{args.color}" fill-rule="nonzero" d="{m.group(1)}"/>'
            '</svg>')

    def render(size: int) -> Image.Image:
        png = cairosvg.svg2png(bytestring=flat.encode("utf-8"),
                               output_width=size, output_height=size)
        return Image.open(io.BytesIO(png)).convert("RGBA")

    imgs = {s: render(s) for s in (16, 32, 48, 64, 180)}
    imgs[64].save(HERE / "favicon.ico", format="ICO",
                  sizes=[(16, 16), (32, 32), (48, 48), (64, 64)])
    imgs[32].save(HERE / "favicon-32.png", format="PNG")
    imgs[180].save(HERE / "apple-touch-icon.png", format="PNG")
    print(f"已生成 favicon.ico / favicon-32.png / apple-touch-icon.png，颜色 {args.color}")


if __name__ == "__main__":
    main()
