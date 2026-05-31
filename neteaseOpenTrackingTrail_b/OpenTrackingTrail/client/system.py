# -*- coding: utf-8 -*-
"""
OpenTrackingTrail 原生版 — 客户端系统
负责：事件注册、渲染器生命周期、调试开关
"""
import mod.client.extraClientApi as clientApi
import math

from OpenTrackingTrail.common import mod_config
from OpenTrackingTrail.client.knife_light import KnifeLightRenderer

ClientSystem = clientApi.GetClientSystemCls()
compFactory = clientApi.GetEngineCompFactory()
EngineNamespace = clientApi.GetEngineNamespace()
EngineSystemName = clientApi.GetEngineSystemName()


class TrackingTrailClientSystem(ClientSystem):
    """追踪刀光客户端系统"""

    # ── 调试开关 ──
    DEBUG = True          # True=输出骨骼探测日志
    FRAME_SKIP = 2        # 每 N 帧创建一次碎片（2=30fps切片快慢适中, 3=20fps更省性能）
    ENABLED = True        # False=完全关闭刀光渲染
    # ── 激活条件模式 ──
    # "always": 始终渲染（如原版 `if True` 行为）
    # "using":  仅当 query.is_using_item=1 时渲染（适用于拉弓、吃东西等蓄力动作）
    # "molang:xxx": 自定义 Molang 查询（如 "query.is_item_equipped"）
    ACTIVATION_MODE = "always"

    def __init__(self, namespace, systemName):
        super(TrackingTrailClientSystem, self).__init__(namespace, systemName)

        self.playerId = None
        self.renderer = None
        self._frameCounter = 0

        self._register_events()
        print("[客户端] 追踪刀光Mod 原生版 — 初始化")

    # ======================================================================
    # 事件注册
    # ======================================================================

    def _register_events(self):
        """注册引擎事件"""
        events = [
            (mod_config.OnLocalPlayerStopLoading, self._on_player_ready),
            (mod_config.OnScriptTickClient, self._on_tick),
        ]
        for evt, handler in events:
            self.ListenForEvent(EngineNamespace, EngineSystemName, evt, self, handler)
        print("[客户端] 事件注册完成（原生）")

    # ======================================================================
    # 生命周期
    # ======================================================================

    def _on_player_ready(self, args):
        """玩家进入世界 → 初始化渲染器"""
        playerId = args.get('playerId', '')
        if playerId:
            self.playerId = playerId
            self.renderer = KnifeLightRenderer(playerId)
            self.renderer.debug = self.DEBUG
            # 探测可用的骨骼名称
            if self.DEBUG:
                self.renderer.probe_bones()
            print("[客户端] 玩家 %s 进入，渲染器就绪" % playerId)

    def _on_tick(self):
        """每帧 tick（30Hz 服务端 tick）"""
        if not self.renderer or not self.playerId:
            return
        if not self.ENABLED:
            return

        self._frameCounter += 1
        if self._frameCounter < self.FRAME_SKIP:
            return
        self._frameCounter = 0

        should_render = self._check_activation()
        is_releasing = self.renderer._releasing

        if should_render or is_releasing:
            # 攻击中或淡出中 → 继续渲染刀光
            self.renderer.tick()
            if is_releasing:
                self.renderer.tick_free()  # 递减淡出计时器
        else:
            # 空闲且不在淡出 → 触发淡出
            if self.renderer.is_active():
                self.renderer.stop()

    def _check_activation(self):
        """根据 ACTIVATION_MODE 决定是否应渲染刀光"""
        mode = self.ACTIVATION_MODE
        if mode == "always":
            return True
        if mode == "using" or mode.startswith("molang:"):
            query = "query.is_using_item" if mode == "using" else mode.replace("molang:", "", 1)
            try:
                comp = compFactory.CreateQueryVariable(self.playerId)
                return comp.GetMolangValue(query) == 1.0
            except Exception:
                return mode == "always"  # 探测失败：always 模式返回 True，否则 False
        return True  # 未知模式，默认开启



    # ======================================================================
    # 调试
    # ======================================================================

    def GetLocalPlayerId(self):
        return clientApi.GetLocalPlayerId()

    def Destroy(self):
        if self.renderer:
            self.renderer.destroy()
            self.renderer = None
        print("[客户端] 追踪刀光Mod — 销毁")