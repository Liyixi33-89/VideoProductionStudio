"""让从仓库根目录运行 pytest 时也能导入 worker/app。"""

import sys
from pathlib import Path

_worker_dir = str(Path(__file__).resolve().parent)
if _worker_dir not in sys.path:
    sys.path.insert(0, _worker_dir)
