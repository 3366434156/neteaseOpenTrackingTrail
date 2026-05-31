# -*- coding: utf-8 -*-
"""
OpenTrackingTrail 原生版 — 入口文件
By 棱花 && KID团队 | 原生重写（无 QuModLibs 依赖）

相比 QuModLibs 版的改进：
  - 零依赖：纯引擎 API，无 QuModLibs 抽象层
  - 高性能：帧节流 + 直接模型管理，消灭 QuModLibs 封装开销
  - 玩家支持：用 GetBoneWorldPos 替代粒子定位器，可靠获取玩家骨骼位置
"""
from mod.common.mod import Mod
import mod.server.extraServerApi as serverApi
import mod.client.extraClientApi as clientApi
from OpenTrackingTrail.common.mod_config import (
    ModName, ModVersion,
    ServerSystemName, ServerSystemClsPath,
    ClientSystemName, ClientSystemClsPath,
)


@Mod.Binding(name=ModName, version=ModVersion)
class TrackingTrailMod(object):
    """追踪刀光 Mod — 原生入口"""

    def __init__(self):
        print("===== 【%s v%s】初始化 =====" % (ModName, ModVersion))

    @Mod.InitServer()
    def initServer(self):
        print("===== 【%s】初始化服务端 =====" % ModName)
        serverApi.RegisterSystem(ModName, ServerSystemName, ServerSystemClsPath)

    @Mod.DestroyServer()
    def destroyServer(self):
        print("===== 【%s】销毁服务端 =====" % ModName)

    @Mod.InitClient()
    def initClient(self):
        print("===== 【%s】初始化客户端 =====" % ModName)
        clientApi.RegisterSystem(ModName, ClientSystemName, ClientSystemClsPath)

    @Mod.DestroyClient()
    def destroyClient(self):
        print("===== 【%s】销毁客户端 =====" % ModName)