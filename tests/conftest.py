"""测试环境隔离：所有测试用临时目录，不碰用户真实工作区。"""
import os
import pathlib
import tempfile

_base = pathlib.Path(tempfile.mkdtemp(prefix="harness-test-"))
(_base / "ws").mkdir(exist_ok=True)

os.environ.update({
    "AGENT_ROOT": str(_base / "ws"),
    "HARNESS_DB": str(_base / "harness.db"),
    "HARNESS_LOG_DIR": str(_base / "logs"),
    "HARNESS_BACKUP_DIR": str(_base / "backups"),
    "DEEPSEEK_API_KEY": "test-key-not-real",
    "PROJECT_MODE": "1",
    "WEB_SEARCH": "0",
    "GIT_AUTO_SNAPSHOT": "0",
    "SANDBOX_MODE": "off",
    "BACKUP_KEEP": "3",
})
TEST_ROOT = _base
