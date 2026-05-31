# -*- coding: utf-8 -*-
"""
OpenTrackingTrail 原生版 — 全局配置
"""

# ==================== Mod 基础信息 ====================
ModName = "OpenTrackingTrail"
ModVersion = "1.0.0"

ServerSystemName = "TrackingTrailServerSystem"
ClientSystemName = "TrackingTrailClientSystem"

ServerSystemClsPath = "OpenTrackingTrail.server.system.TrackingTrailServerSystem"
ClientSystemClsPath = "OpenTrackingTrail.client.system.TrackingTrailClientSystem"

# ==================== 引擎事件 ====================
OnScriptTickClient = "OnScriptTickClient"
OnLocalPlayerStopLoading = "OnLocalPlayerStopLoading"
UiInitFinished = "UiInitFinished"
AddEntityClientEvent = "AddEntityClientEvent"
OnItemUseClientEvent = "OnItemUseClientEvent"