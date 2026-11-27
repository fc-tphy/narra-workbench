#!/usr/bin/env python3
"""Back up and clear local writing data. Keep source and provider settings."""
import argparse
import json
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))

from novel_app.logic import AppError
from novel_app.store import Store


def main():
    parser = argparse.ArgumentParser(description='备份并清空测试作品，保留源码和 API 配置。请先停止应用。')
    parser.add_argument('--port', type=int, action='append', help='检查已停止的服务端口；默认 8765，可多次指定')
    args = parser.parse_args()
    for port in args.port or [8765]:
        if not 1 <= port <= 65535:
            parser.error('端口必须在 1 至 65535 之间。')
        with socket.socket() as probe:
            probe.settimeout(0.5)
            try:
                probe.connect(('127.0.0.1', port))
            except (ConnectionRefusedError, TimeoutError, socket.timeout):
                pass
            except OSError:
                print('无法确认本机服务已停止。请检查端口或连接权限后重试。', file=sys.stderr)
                return 1
            else:
                print('端口 %s 仍在监听。请先在应用启动窗口按 Ctrl+C；未清空任何数据。' % port, file=sys.stderr)
                return 1
    try:
        result = Store(ROOT).reset_workspace()
    except AppError as error:
        print('%s：%s' % (error.code, error.message), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print('\n已清空写作数据，API 配置保留。重新启动应用，点击“新建作品”即可手动开始。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
