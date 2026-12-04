"""文档布局约定：新增 md 一律放 docs/ 下、文件名不用中文（README.md 除外）。"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE_DIRS = {'__pycache__', '.pytest_cache', 'workspace', 'memory', 'skills', 'logs',
                'backups', 'config', '.git', '.idea', 'htmlcov'}
CJK = re.compile(r'[\u3400-\u9fff]')


def _packed_mds():
    out = []
    for p in sorted(ROOT.rglob('*.md')):
        rel = p.relative_to(ROOT)
        if any(part in EXCLUDE_DIRS for part in rel.parts[:-1]):
            continue
        if rel.parts[0] in EXCLUDE_DIRS:
            continue
        out.append((p, rel))
    return out


def test_all_md_under_docs_except_readme():
    mds = _packed_mds()
    assert any(rel.as_posix() == 'README.md' for _, rel in mds), '根目录 README.md 应在'
    for p, rel in mds:
        assert not CJK.search(p.name), f'md 文件名不能用中文：{rel}'
        if p.name.lower() == 'readme.md':
            continue
        assert rel.parts[0] == 'docs', f'除 README.md 外，md 必须放 docs/ 下：{rel}'


def test_no_cjk_md_in_repo_root():
    bad = [p.name for p in ROOT.glob('*.md') if CJK.search(p.name)]
    assert not bad, f'根目录不许再出现中文名 md：{bad}'
    # 根目录除 README.md 外不许有任何 md
    others = [p.name for p in ROOT.glob('*.md') if p.name.lower() != 'readme.md']
    assert not others, f'根目录只保留 README.md：{others}'


def test_required_docs_exist_with_ascii_names():
    for f in ('docs/doc-layout.md', 'docs/release.md', 'docs/architecture.md',
              'docs/user-guide.md', 'docs/office-spec.md', 'docs/prompt-notes.md',
              'docs/prd-summary.md', 'docs/five-feedback-changes.md',
              'docs/office-capability-notes.md', 'docs/attachment-ghost-files.md',
              'docs/vlm-card-timing-and-labels.md', 'docs/third-party-notices.md'):
        assert (ROOT / f).is_file(), f


def test_old_paths_are_gone():
    for f in ('简版PRD.md', '五条反馈改造说明.md', 'Office能力内聚说明.md',
              'THIRD_PARTY_NOTICES.md', '附件清单幽灵文件修复说明.md',
              '解析卡时间与标签清洗说明.md'):
        assert not (ROOT / f).exists(), f'旧路径应已迁移：{f}'


def test_readme_links_to_new_paths():
    t = (ROOT / 'README.md').read_text(encoding='utf-8')
    assert 'docs/prd-summary.md' in t
    assert '简版PRD.md' not in t
    assert 'docs/doc-layout.md' in t
