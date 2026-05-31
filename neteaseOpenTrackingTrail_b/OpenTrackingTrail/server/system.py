# -*- coding: utf-8 -*-
"""
OpenTrackingTrail 原生版 — 服务端系统（最小实现）
"""
import mod.server.extraServerApi as serverApi

ServerSystem = serverApi.GetServerSystemCls()


class TrackingTrailServerSystem(ServerSystem):
    def __init__(self, namespace, systemName):
        super(TrackingTrailServerSystem, self).__init__(namespace, systemName)
        print("[服务端] 追踪刀光Mod —— 初始化")

    def Destroy(self):
        pass