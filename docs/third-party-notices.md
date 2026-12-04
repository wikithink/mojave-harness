# 第三方声明

## hermes-agent · microsoft-office skill（MIT）

本项目的 `harness/office.py` / `harness/office_ext.py` 中部分 Office 精排字段设计与
渲染思路，参考并派生自 NousResearch 的 hermes-agent 项目：

- 来源：<https://github.com/NousResearch/hermes-agent/tree/main/skills/productivity/microsoft-office>
- 涉及文件：`scripts/docx_create.py`、`scripts/pptx_create.py`、`scripts/xlsx_create.py`、
  `scripts/pptx_from_template.py` 及同名 references 文档
- 上游许可：MIT License，Copyright (c) 2025 Nous Research

上游许可全文：

```
MIT License

Copyright (c) 2025 Nous Research

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

派生说明：上游是「终端里跑 argparse CLI 脚本」的形态，本项目把它重写为**服务端
受控库函数**，不执行外部脚本、不引入新依赖，并叠加了工作区路径校验、坐标/数量钳制、
平台中文字体与默认主题。字段命名与 JSON spec 的组织方式保留了上游风格以便对照。

## 其它

- `static/mermaid.min.js`：Mermaid 11.17.2，MIT。
- `static/mathjax-3.2.2-tex-svg.js`：MathJax 3.2.2，Apache-2.0。
- 本项目自身：`LICENSE`，MIT。
