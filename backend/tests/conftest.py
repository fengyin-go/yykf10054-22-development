"""测试隔离：每个 pytest 会话使用独立的临时 SQLite 库，避免污染运行期数据。

必须在任何 ``app.store`` 导入之前设置 WORKBENCH_DB；pytest 会先导入本
conftest，再收集测试模块。
"""
from __future__ import annotations

import os
import tempfile

_fd, _path = tempfile.mkstemp(prefix="workbench-pytest-", suffix=".sqlite3")
os.close(_fd)
os.environ.setdefault("WORKBENCH_DB", _path)
