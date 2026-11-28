"""
Project 4: 高性能多人游戏大厅与竞答竞技场系统包根目录。
包含网络通信协议层 (protocol/)、服务端核心 (server/) 与客户端实现 (client/)。
"""


import os
import sys

_p4_root = os.path.dirname(os.path.abspath(__file__))
if _p4_root not in sys.path:
    sys.path.insert(0, _p4_root)
