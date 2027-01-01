# -*- coding: utf-8 -*-
"""
磁带机 Cassette Deck · EXE 启动器

存在的唯一理由：杜绝「双击闪退」。
  - 任何异常都打印完整 traceback，并写到 EXE 旁的 cassette-deck.log；
  - 出错或提前退出时把控制台窗口留住，让用户看得见原因；
  - 只有用户主动停止服务（Ctrl+C / 关闭窗口）才静默退出。

开发时也可以直接 `python launcher.py`，行为与 `python server.py` 一致。
"""
import os
import sys
import time
import tempfile
import datetime
import traceback

APP_NAME = "磁带机 Cassette Deck"


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def _log_path():
    p = os.path.join(app_dir(), "cassette-deck.log")
    try:                       # EXE 放在只读目录（如 Program Files）时退到临时目录
        with open(p, "a", encoding="utf-8"):
            pass
        return p
    except Exception:
        return os.path.join(tempfile.gettempdir(), "cassette-deck.log")


LOG_FILE = _log_path()


def log(msg):
    line = "[%s] %s" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    try:
        print(line, flush=True)
    except Exception:
        pass


def banner(title, lines):
    print()
    print("=" * 64)
    print("  " + title)
    for s in lines:
        print("  " + s)
    print("=" * 64)
    print("  日志: " + LOG_FILE, flush=True)


def hold(title, lines, wait_input=False, seconds=6):
    """把窗口留住：出错时等回车，普通提示倒计时自动关。"""
    banner(title, lines)
    if wait_input:
        try:
            if sys.stdin and sys.stdin.isatty():
                input("  按回车键关闭窗口...")
                return
        except Exception:
            pass
    try:
        for i in range(seconds, 0, -1):
            print("  窗口将在 %d 秒后关闭 ..." % i, end="\r", flush=True)
            time.sleep(1)
        print(" " * 46)
    except Exception:
        pass


def main():
    log("=" * 60)
    log("启动 %s" % APP_NAME)
    log("Python %s | frozen=%s" % (sys.version.split()[0], getattr(sys, "frozen", False)))
    log("程序目录: %s" % app_dir())
    try:
        import server
        log("静态资源: %s (存在=%s)" % (server.STATIC, os.path.isdir(server.STATIC)))
        log("索引文件: %s" % server.INDEX_FILE)
        log("ffmpeg  : %s" % server.find_ffmpeg())
        code = server.main()
    except KeyboardInterrupt:
        log("用户按 Ctrl+C 停止服务")
        return 0
    except SystemExit as e:
        log("SystemExit: %r" % (e,))
        hold("程序提前退出", ["错误详情已写入 cassette-deck.log"], wait_input=True)
        return 1
    except BaseException:
        tb = traceback.format_exc()
        log("启动失败！\n" + tb)
        print(tb, flush=True)
        hold("启动失败", ["完整错误已写入 cassette-deck.log", "把这个文件发给开发者即可定位"],
             wait_input=True)
        return 1

    if code == "already-running":
        log("已有实例在运行，已打开浏览器")
        hold("播放器已经在运行", ["浏览器已打开，这个窗口不需要保持。",
                                "若要重启服务，请先关闭原来的播放器窗口。"], seconds=5)
        return 0
    if code == "port-busy":
        log("端口 8765-8784 全部被占用")
        hold("端口被占用，无法启动", ["检查是否有其它程序占用 8765 端口，详见日志。"],
             wait_input=True)
        return 1
    log("服务已正常停止")
    return 0


if __name__ == "__main__":
    sys.exit(main())
