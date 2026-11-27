"""验证单实例：第一个进程持有锁时，第二个进程只请求唤醒、不新开窗口。"""
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
# 用当前解释器，避免硬编码本机 Python 路径（CI 与各开发机路径不同）
PY = Path(sys.executable)
sys.path.insert(0, str(HERE))
import launcher_core as core  # noqa: E402

passed = 0
failed = 0

def check(name, ok):
    global passed, failed
    if ok:
        passed += 1
        print(f"[PASS] {name}")
    else:
        failed += 1
        print(f"[FAIL] {name}")


# 清理旧请求
if core.SHOW_REQUEST_PATH.exists():
    core.SHOW_REQUEST_PATH.unlink()

# 父进程先持有互斥锁；若本机已有启动器实例持锁，则无法重复验证首获锁，
# 标记为跳过（CI 环境无其它实例，此项会正常执行）
first = core.acquire_single_instance()
if first is True:
    check("首个实例获得互斥锁", True)
else:
    print("[SKIP] 首个实例获得互斥锁 — 本机已有启动器实例持锁，无法重复验证")

# 子进程尝试获取，应当失败并写入请求文件
code = (
    "import sys; sys.path.insert(0, r'" + str(HERE) + "'); "
    "import launcher_core as c; "
    "got = c.acquire_single_instance(); "
    "c.request_show_window(); "
    "print('SECOND_GOT', got)"
)
res = subprocess.run([str(PY), "-c", code], capture_output=True, text=True, timeout=30)
check("第二个进程未获得锁", "SECOND_GOT False" in res.stdout)
check("第二个进程写入唤醒请求", core.SHOW_REQUEST_PATH.exists())

# 轮询消费请求
check("首个实例消费唤醒请求", core.consume_show_request() is True)
check("请求消费后文件被清除", not core.SHOW_REQUEST_PATH.exists())
check("重复消费返回 False", core.consume_show_request() is False)

print(f"\n结果：{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
