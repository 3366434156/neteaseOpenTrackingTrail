# -*- coding: utf-8 -*-
# ==============================================================================
# OpenTrackingTrail 原生版 — 刀光渲染核心
# ==============================================================================
# By 棱花 && KID团队 | 纯引擎 API，零 QuModLibs 依赖
#
# 【与原 QuModLibs 版的核心差异】
#  ┌─────────────────────┬───────────────────────────────────┐
#  │ QuModLibs 版         │ 原生版                            │
#  ├─────────────────────┼───────────────────────────────────┤
#  │ QFreeModelPool       │ 自建 _ModelPool（直接调 API）     │
#  │ QBaseEntityComp      │ 普通类（无继承开销）               │
#  │ getParWorldPos()     │ GetBoneWorldPos()（引擎原生）      │
#  │ POOL_ListenForEvent  │ 系统级 self.ListenForEvent        │
#  │ MinecraftBone 对象   │ 直接用 bone_name str + 缓存失败    │
#  │ 每帧创建碎片         │ FRAME_SKIP 帧节流                  │
#  └─────────────────────┴───────────────────────────────────┘
#
# 【性能提升】
#   - 帧节流：减少 50%~66% 的碎片创建频率
#   - 零 QuModLibs 包装开销：每次 API 调用省去多层封装
#   - 无复杂对象池：直接 list/dict 操作
#   - 骨骼缓存：一次查找后缓存 boneName → 避免重复探测
# ==============================================================================

import mod.client.extraClientApi as clientApi
from copy import copy
import math

compFactory = clientApi.GetEngineCompFactory()
levelId = clientApi.GetLevelId()


# ==============================================================================
# _ModelPool — 轻量模型对象池（替代 QFreeModelPool）
# ==============================================================================
class _ModelPool(object):
    """轻量模型池 — 管理 FreeModel 的创建/分配/回收"""

    def __init__(self, modelName):
        self.modelName = modelName
        self._free = []    # [(modelId,), ...] 空闲池
        self._used = set()  # {modelId, ...} 使用中

    def alloc(self):
        """分配一个 FreeModel ID。优先复用，池空则新建。"""
        if self._free:
            mid = self._free.pop(0)
            self._used.add(mid)
            return mid
        try:
            mid = compFactory.CreateModel(levelId).CreateFreeModel(
                self.modelName,
            )
            self._used.add(mid)
            return mid
        except Exception as e:
            print("[刀光] CreateFreeModel 失败: %s" % e)
            return None

    def free(self, modelId, removeModel=False):
        """归还模型。removeModel=True 则彻底删除模型。"""
        if modelId is None:
            return
        if removeModel:
            try:
                compFactory.CreateModel(levelId).RemoveFreeModel(modelId)
            except Exception:
                pass
            # 从空闲池清除（modelId 是单纯的 int）
            self._free = [x for x in self._free if x != modelId]
        else:
            if modelId in self._used:
                self._used.discard(modelId)
                self._free.append(modelId)

    def freeAll(self):
        """释放所有模型（销毁实体时调用）"""
        for mid in list(self._used):
            try:
                compFactory.CreateModel(levelId).RemoveFreeModel(mid)
            except Exception:
                pass
        for mid in self._free:
            try:
                compFactory.CreateModel(levelId).RemoveFreeModel(mid)
            except Exception:
                pass
        self._used.clear()
        self._free = []


# ==============================================================================
# KnifeLightEffect — 刀光效果（N 实例模式）
# ==============================================================================
# 与原版 BaseKnifeLightEffect 逻辑一致，但：
#   - 用 _ModelPool 代替 QFreeModelPool
#   - 骨骼位置直接从外部注入（不再通过 BoneBinder 对象）
#   - 所有引擎 API 直接调用，无 QuModLibs 包装
# ==============================================================================
class KnifeLightEffect(object):
    """刀光效果 — 管理一组拖尾碎片"""

    def __init__(self):
        self._modelPool = _ModelPool("open_knife_light")
        self.effectArgs = {}   # {startColor, endColor, length, width, offset, texture, bloom, rotate}
        self.entityId = None
        self.getBonePosFn = None  # callable(boneName) → (x,y,z)
        self.locatorBeg = ""      # 根部定位器名
        self.locatorEnd = ""      # 尖端定位器名
        self.knifeList = []
        self.length = 30
        self.defaultLength = 30
        self.free = False  # 释放中
        self._freeFrames = 0  # 释放计时器
        self._cachedModelComp = None  # 缓存 CreateModel(levelId) 避免每帧重复创建

    # ── 工具方法 ──

    def _vecLen(self, a, b):
        """向量距离"""
        return math.sqrt(sum((b[i] - a[i]) ** 2 for i in range(len(a))))

    def _lerp(self, a, b, t):
        """线性插值"""
        return tuple((b[i] - a[i]) * t + a[i] for i in range(len(a)))

    # ── 生命周期 ──

    def onCreate(self):
        self.length = self.effectArgs.get("length", 1.0) * 30
        self.defaultLength = self.length

    def onFree(self):
        """进入淡出模式 — 快速收缩后销毁"""
        self.free = True
        self._freeFrames = 60  # 1秒后强制销毁（30tick/s × 2s=60帧加速）

    def destroy(self):
        """立即销毁所有模型"""
        self._modelPool.freeAll()
        self.knifeList = []
        self._cachedModelComp = None

    # ── 核心：每帧渲染更新（与原版 renderUpdate 逻辑一致）──

    def renderUpdate(self, begPos, endPos):
        """每帧调用：创建碎片 → 遍历链表渲染"""
        self.createKnifeFrag(begPos, endPos)
        n = len(self.knifeList)

        # 首次调用时打印诊断信息
        if not hasattr(self, '_debugPrinted'):
            self._debugPrinted = True
            print("[刀光] renderUpdate 首次: knifeList=%d fragments, length=%d" % (n, self.length))

        for i in range(n):
            if i >= len(self.knifeList) - 1:
                return
            now = self.knifeList[i]
            last = self.knifeList[i + 1]

            mixBeg = self._lerp(last[1], now[1], 0.5)
            mixEnd = self._lerp(last[2], now[2], 0.5)
            fragModel = now[0]

            # 高级插值（有上上帧时方向外推）
            if i + 3 <= len(self.knifeList):
                prev = self.knifeList[i + 2]
                lastEndDir = clientApi.GetDirFromRot(
                    clientApi.GetRotFromDir(tuple(last[2][j] - prev[2][j] for j in range(3))))
                nowEndDir = clientApi.GetDirFromRot(
                    clientApi.GetRotFromDir(tuple(now[2][j] - last[2][j] for j in range(3))))
                mixEndDir = self._lerp(lastEndDir, nowEndDir, 0)
                d = self._vecLen(now[2], last[2]) * 0.5
                mixEnd = tuple(last[2][j] + mixEndDir[j] * d for j in range(3))

                lastBegDir = clientApi.GetDirFromRot(
                    clientApi.GetRotFromDir(tuple(last[1][j] - prev[1][j] for j in range(3))))
                nowBegDir = clientApi.GetDirFromRot(
                    clientApi.GetRotFromDir(tuple(now[1][j] - last[1][j] for j in range(3))))
                mixBegDir = self._lerp(lastBegDir, nowBegDir, 0)
                d = self._vecLen(now[1], last[1]) * 0.25
                mixBeg = tuple(last[1][j] + mixBegDir[j] * d for j in range(3))

            self.renderKnifeModel(fragModel, now, last, i, mixBeg, mixEnd)

    def createKnifeFrag(self, begPos, endPos):
        """在当前位置创建新碎片"""
        if endPos is None or begPos is None:
            return

        gameComp = compFactory.CreateGame(levelId)
        if not gameComp.HasEntity(self.entityId):
            self._modelPool.freeAll()
            self.knifeList = []
            return

        self.length = int(self.defaultLength * gameComp.GetFps() * 0.007)
        oldList = copy(self.knifeList)
        newList = []

        rx, ry = self.effectArgs.get("rotate", (0, 0))
        mx = endPos[0] - begPos[0]
        my = endPos[1] - begPos[1]
        mz = endPos[2] - begPos[2]

        Orx, Ory = clientApi.GetRotFromDir((mx, my, mz))

        # 旋转矫正（7步绕轴旋转）
        cos_neg_ory = math.cos(math.radians(-Ory))
        sin_neg_ory = math.sin(math.radians(-Ory))
        nmx = mx * cos_neg_ory - mz * sin_neg_ory
        nmz = mx * sin_neg_ory + mz * cos_neg_ory
        mx, my, mz = nmx, my, nmz

        cos_orx = math.cos(math.radians(Orx))
        sin_orx = math.sin(math.radians(Orx))
        nmz = mz * cos_orx - my * sin_orx
        nmy = mz * sin_orx + my * cos_orx
        mx, my, mz = mx, nmy, nmz

        cos_rx = math.cos(math.radians(rx))
        sin_rx = math.sin(math.radians(rx))
        nmz = mz * cos_rx - my * sin_rx
        nmy = mz * sin_rx + my * cos_rx
        mx, my, mz = mx, nmy, nmz

        cos_ry = math.cos(math.radians(ry))
        sin_ry = math.sin(math.radians(ry))
        nmx = mx * cos_ry - mz * sin_ry
        nmz = mx * sin_ry + mz * cos_ry
        mx, my, mz = nmx, my, nmz

        cos_neg_orx = math.cos(math.radians(-Orx))
        sin_neg_orx = math.sin(math.radians(-Orx))
        nmz = mz * cos_neg_orx - my * sin_neg_orx
        nmy = mz * sin_neg_orx + my * cos_neg_orx
        mx, my, mz = mx, nmy, nmz

        cos_ory = math.cos(math.radians(Ory))
        sin_ory = math.sin(math.radians(Ory))
        nmx = mx * cos_ory - mz * sin_ory
        nmz = mx * sin_ory + mz * cos_ory
        mx, my, mz = nmx, my, nmz

        endPos = (begPos[0] + mx, begPos[1] + my, begPos[2] + mz)

        segmentLen = self._vecLen(begPos, endPos)
        width = copy(self.effectArgs.get("width", 0.5))
        offset = copy(self.effectArgs.get("offset", 0))

        if segmentLen < 0.1:
            self.length = 0
        if self.free:
            width = 0.001

        if self.free:
            width = 0.001
            self._freeFrames -= 1
            # 释放模式下快速缩减碎片数（每2帧删1个）
            if self._freeFrames % 2 == 0 and len(self.knifeList) > 1:
                oldFrag = self.knifeList.pop()
                self._modelPool.free(oldFrag[0], True)
            if self._freeFrames <= 0:
                self._modelPool.freeAll()
                self.knifeList = []
                self._cachedModelComp = None
                return

        direction = clientApi.GetDirFromRot(
            clientApi.GetRotFromDir(tuple(endPos[j] - begPos[j] for j in range(3))))

        bonePos = tuple(begPos[j] + direction[j] * offset for j in range(3))
        targetPos = tuple(bonePos[j] + direction[j] * width for j in range(3))

        modelId = self._modelPool.alloc()
        if modelId is None:
            return

        if self._cachedModelComp is None:
            self._cachedModelComp = compFactory.CreateModel(levelId)
        modelComp = self._cachedModelComp
        if modelComp:
            modelComp.SetTexture(self.effectArgs.get("texture", "open_knife_light"), modelId)
            if not hasattr(self, '_firstFragPrinted'):
                self._firstFragPrinted = True
                print("[刀光] createKnifeFrag 首个: modelId=%s bone=(%.1f,%.1f,%.1f) target=(%.1f,%.1f,%.1f)" % (
                    modelId, bonePos[0], bonePos[1], bonePos[2],
                    targetPos[0], targetPos[1], targetPos[2]))
        if self.effectArgs.get("bloom", False):
            modelComp.SetModelMaterial(modelId, "knife_light_bloom")

        newList.append([modelId, bonePos, targetPos])
        for x in oldList:
            newList.append(x)
        self.knifeList = newList

        # 尾部清理
        while len(self.knifeList) > max(1, self.length):
            lastFrag = self.knifeList[-1]
            self._modelPool.free(lastFrag[0], True)
            self.knifeList.pop()

    # ── Uniform 编码 → GPU（与原版 renderKnifeModel 逻辑一致）──

    def renderKnifeModel(self, fragModel, now, last, index, mixBeg, mixEnd):
        """将碎片数据编码进 4 个 vec4 Uniform"""
        Px, Py, Pz = compFactory.CreatePos(self.entityId).GetPos()
        sc = self.effectArgs.get("startColor", (1, 1, 1, 1))
        ec = self.effectArgs.get("endColor", (1, 1, 1, 0))

        nb = now[1]; ne = now[2]; lb = last[1]; le = last[2]

        modelComp = self._cachedModelComp
        if modelComp is None:
            modelComp = compFactory.CreateModel(levelId)
            self._cachedModelComp = modelComp
        if modelComp is None:
            return

        modelComp.SetFreeModelPos(fragModel, nb[0], nb[1], nb[2])
        modelComp.SetFreeModelScale(fragModel, 0.02, 0.02, 0.02)   # <-- 诊断：如果正方形缩小了，说明 shader 没控制位置
        modelComp.SetFreeModelRot(fragModel, 0, 0, 0)

        lp = round(1 - (index + 3) / float(len(self.knifeList)), 2)
        tp = round(1 - (index + 2) / float(len(self.knifeList)), 2)

        def _clamp(c, lo=0.01, hi=0.99): return min(max(round(c, 2), lo), hi)
        sr, sg, sb, sa = _clamp(sc[0]), _clamp(sc[1]), _clamp(sc[2]), _clamp(sc[3])
        er, eg, eb, ea = _clamp(ec[0]), _clamp(ec[1]), _clamp(ec[2]), _clamp(ec[3])

        # 混合位置编码
        mixEX = max(min(round(mixEnd[0] - Px, 2), 9.99), -9.99) * 100.0
        mixEY = max(min(round(mixEnd[1] - Py, 2), 9.99), -9.99) * 100.0
        mixEZ = max(min(round(mixEnd[2] - Pz, 2), 9.99), -9.99) * 100.0
        sv = [1000, 3000]
        mixEX = abs(mixEX) + sv[int(mixEX >= 0)]
        mixEY = abs(mixEY) + sv[int(mixEY >= 0)]
        mixEZ = abs(mixEZ) + sv[int(mixEZ >= 0)]

        sv2 = [0.1, 0.3]
        mixBX = max(min(round(mixBeg[0] - Px, 2), 9.99), -9.99) * 0.01
        mixBY = max(min(round(mixBeg[1] - Py, 2), 9.99), -9.99) * 0.01
        mixBZ = max(min(round(mixBeg[2] - Pz, 2), 9.99), -9.99) * 0.01
        mixBX = abs(mixBX) + sv2[int(mixBX >= 0)]
        mixBY = abs(mixBY) + sv2[int(mixBY >= 0)]
        mixBZ = abs(mixBZ) + sv2[int(mixBZ >= 0)]

        def _cp(v, val, lo=-9.999, hi=9.999): return max(min(round(v - val, 3), hi), lo)
        nbx = _cp(nb[0], Px); nby = _cp(nb[1], Py); nbz = _cp(nb[2], Pz)
        nex = _cp(ne[0], Px); ney = _cp(ne[1], Py); nez = _cp(ne[2], Pz)
        lbx = _cp(lb[0], Px); lby = _cp(lb[1], Py); lbz = _cp(lb[2], Pz)
        lex_ = _cp(le[0], Px); ley = _cp(le[1], Py); lez = _cp(le[2], Pz)

        sign = [-1, 1]

        # EXTRA_VECTOR1
        modelComp.SetExtraUniformValue(fragModel, 1, (
            nbx + sr * 0.0001 * sign[int(nbx >= 0)],
            nby + sg * 0.0001 * sign[int(nby >= 0)],
            nbz + sb * 0.0001 * sign[int(nbz >= 0)],
            lp * 100.0 + tp,
        ))

        # EXTRA_VECTOR2
        modelComp.SetExtraUniformValue(fragModel, 2, (
            nex + er * 0.0001 * sign[int(nex >= 0)],
            ney + eg * 0.0001 * sign[int(ney >= 0)],
            nez + eb * 0.0001 * sign[int(nez >= 0)],
            mixEX + mixBX,
        ))

        # EXTRA_VECTOR3
        modelComp.SetExtraUniformValue(fragModel, 3, (
            lbx + sa * 0.0001 * sign[int(lbx >= 0)],
            lby + ea * 0.0001 * sign[int(lby >= 0)],
            lbz,
            mixEY + mixBY,
        ))

        # EXTRA_VECTOR4
        modelComp.SetExtraUniformValue(fragModel, 4, (
            lex_,
            ley,
            lez,
            mixEZ + mixBZ,
        ))


# ==============================================================================
# KnifeLightRenderer — 每玩家刀光渲染器（替代原版 Renderer）
# ==============================================================================
class KnifeLightRenderer(object):
    """
    原生刀光渲染器 — 绑定到单个玩家
    独立管理 effect 生命周期，无 QuModLibs 依赖

    用法：
        renderer = KnifeLightRenderer(playerId)
        # 每 3 帧调用:
        renderer.tick()   # 如玩家在攻击 → 自动创建碎片
        # 停止时:
        renderer.stop()   # 进入淡出 → 自动清理
        # 销毁:
        renderer.destroy()
    """

    # ── 玩家骨骼名候选列表 ──
    # 来源: vanilla/models/entity/humanoid.custom.geo.json
    #   rightArm  pivot (-5, 22, 0)  parent=body
    #   rightItem pivot (-6, 15, 1)  parent=rightArm (含 locators: lead_hold)
    # 探测顺序: GetBoneWorldPos → GetBonePositionFromMinecraftObject → 粒子定位器
    BONE_CANDIDATES_ROOT = ["rightArm", "RightArm", "right_arm"]
    BONE_CANDIDATES_TIP = ["rightItem", "RightItem", "right_item", "rightHand"]

    # 探测重试策略
    PROBE_RETRY_MAX = 5      # 最多重试次数
    PROBE_RETRY_INTERVAL = 20  # 重试间隔（30tick/s ≈ 0.67秒）

    def __init__(self, entityId):
        self.entityId = entityId
        self.debug = False
        self._effect = None
        self._active = False
        self._releasing = False
        self._releaseTimer = 0

        # ── 骨骼名缓存 ──
        self._boneRoot = None
        self._boneTip = None
        self._bonesReady = False
        self._useEstimated = False  # True=骨骼API全挂，用兜底推算
        self._probeCount = 0
        self._probeCooldown = 0
        self._modelComp = None      # 缓存的 Model 组件（避免每帧 CreateModel）

    # ── 骨骼探测 ──

    def probe_bones(self):
        """
        探测玩家骨骼。先试 GetBoneWorldPos / GetBonePositionFromMinecraftObject，
        再试粒子定位器（一次性，不缓存到渲染路径）。全部失败后启用兜底推算。
        """
        self._probeCount += 1
        modelComp = compFactory.CreateModel(self.entityId)
        if modelComp is None:
            return False

        found = False

        # 根部探测 — 只用原生 API，不用粒子（太慢不可用于每帧渲染）
        for name in self.BONE_CANDIDATES_ROOT:
            pos = self._try_bone_api(modelComp, name)
            if pos is not None:
                self._boneRoot = name
                print("[刀光] ✓ 根部骨骼: %s" % name)
                found = True
                break

        # 尖端探测
        for name in self.BONE_CANDIDATES_TIP:
            pos = self._try_bone_api(modelComp, name)
            if pos is not None:
                self._boneTip = name
                print("[刀光] ✓ 尖端骨骼: %s" % name)
                found = True
                break

        if found:
            self._bonesReady = True
            self._useEstimated = False
            print("[刀光] ★ 骨骼探测完成 (第%d次): root=%s, tip=%s" % (
                self._probeCount, self._boneRoot, self._boneTip))
            return True

        # 原生 API 全挂 → 尝试粒子定位器最后确认
        if self._probeCount >= self.PROBE_RETRY_MAX - 2:
            found_particle = False
            for name in self.BONE_CANDIDATES_TIP[:1]:  # 只试一个尖端
                pos = self._get_bone_via_particle(name)
                if pos is not None:
                    found_particle = True
                    break
            if found_particle and self.debug:
                print("[刀光] 粒子定位器可行但每帧开销大，将使用兜底推算")

        if self._probeCount >= self.PROBE_RETRY_MAX:
            print("[刀光] ⚠ 骨骼 API 不可用，切换到兜底推算模式（从玩家朝向计算手部位置）")
            self._useEstimated = True
            self._bonesReady = True  # 标记为就绪（用兜底）
            return True

        self._probeCooldown = self.PROBE_RETRY_INTERVAL
        return False

    def _try_bone_api(self, modelComp, name):
        """用原生 API 获取骨骼位置（不加粒子定位器）"""
        try:
            pos = modelComp.GetBoneWorldPos(name)
            if pos is not None and len(pos) == 3 and any(v != 0 for v in pos):
                return pos
        except Exception:
            pass
        try:
            pos = modelComp.GetBonePositionFromMinecraftObject(name)
            if pos is not None and len(pos) == 3 and any(v != 0 for v in pos):
                return pos
        except Exception:
            pass
        return None

    def _get_bone_pos(self, boneName):
        """获取骨骼世界坐标（仅用原生 API，无粒子开销）"""
        if boneName is None:
            return None
        try:
            if self._modelComp is None:
                self._modelComp = compFactory.CreateModel(self.entityId)
            if self._modelComp is None:
                return None
            return self._try_bone_api(self._modelComp, boneName)
        except Exception:
            return None

    def _get_locator_positions(self):
        """获取两个定位器坐标。返回 (begPos, endPos) 或 (None, None)。"""
        if not self._bonesReady:
            if self._probeCooldown > 0:
                self._probeCooldown -= 1
                return None, None
            if self._probeCount >= self.PROBE_RETRY_MAX and not self._bonesReady:
                return None, None
            if not self.probe_bones():
                return None, None

        # 兜底推算模式 — 零 API 开销
        if self._useEstimated:
            return self._estimate_hand_positions()

        # 骨骼 API 模式
        beg = self._get_bone_pos(self._boneRoot)
        end = self._get_bone_pos(self._boneTip)
        if beg is None or end is None:
            # 骨骼突然不可用 → 切兜底
            self._useEstimated = True
            return self._estimate_hand_positions()
        return beg, end

    def _estimate_hand_positions(self):
        """
        兜底: 从玩家位置+朝向推算右手坐标。
        当所有骨骼 API 都不可用（原版玩家模型无骨骼暴露）时启用。
        """
        try:
            posComp = compFactory.CreatePos(self.entityId)
            rotComp = compFactory.CreateRot(self.entityId)
            if posComp is None or rotComp is None:
                return None, None

            px, py, pz = posComp.GetPos()
            rx, ry = rotComp.GetRot()  # (俯仰, 偏航)

            yaw = math.radians(ry)
            handY = py + 1.0
            fx = -math.sin(yaw)
            fz = math.cos(yaw)
            rightX = math.cos(yaw) * 0.3
            rightZ = math.sin(yaw) * 0.3

            # 根部 = 右肩高度
            beg = (px + rightX + fx * 0.3, handY + 0.2, pz + rightZ + fz * 0.3)
            # 尖端 = 右掌位置（更靠前）
            end = (px + rightX + fx * 1.0, handY, pz + rightZ + fz * 1.0)

            return beg, end
        except Exception:
            return None, None

    # ── 状态查询 ──

    def is_active(self):
        return self._active and not self._releasing

    # ── 核心 Tick ──

    def tick(self):
        """每帧渲染更新（由 ClientSystem 的 FRAME_SKIP 控制频率）"""
        begPos, endPos = self._get_locator_positions()
        if begPos is None or endPos is None:
            return
        dist = self._vecDist(begPos, endPos)
        if dist < 0.05:
            return  # 距离太短，跳过创建碎片

        # 首次 tick 打印手部坐标
        if not hasattr(self, '_tickDebugPrinted'):
            self._tickDebugPrinted = True
            print("[刀光] 手部坐标: beg=%s end=%s dist=%.2f estimated=%s" % (
                "(" + ",".join("%.2f" % v for v in begPos) + ")",
                "(" + ",".join("%.2f" % v for v in endPos) + ")",
                dist, self._useEstimated))

        if not self._active:
            self._start()

        # 淡出中仍然渲染——新碎片 width=0.001（不可见），旧可见碎片被逐步挤出链表
        self._effect.renderUpdate(begPos, endPos)

    def _start(self):
        """创建刀光效果"""
        if self._effect is not None:
            return
        eff = KnifeLightEffect()
        eff.entityId = self.entityId
        eff.effectArgs = {
            "startColor": (1, 1, 1, 0.7),    # 白色半透明（原版配色）
            "endColor": (1, 1, 1, 0.0),      # 尾部透明消失
            "length": 1.5,      # 拖尾长度（1.5×30=45 碎片，~2秒）
            "width": 1.5,       # 刀光宽度
            "offset": 0,
            "texture": "open_knife_light",
            "bloom": False,
            "rotate": (0, 0),
        }
        eff.onCreate()
        self._effect = eff
        self._active = True
        self._releasing = False
        self._releaseTimer = 0

    def stop(self):
        """停止渲染 → 进入淡出动画"""
        if self._releasing:
            return
        self._releasing = True
        if self._effect:
            self._effect.onFree()
        self._releaseTimer = 30  # ~3秒淡出后强制清理（30tick/s ÷ FRAME_SKIP=3 ≈ 10递减/s）

    def tick_free(self):
        """淡出进度检查 — 每 tick 调用"""
        if not self._releasing:
            return
        self._releaseTimer -= 1
        if self._releaseTimer <= 0 or (self._effect and len(self._effect.knifeList) <= 1):
            self._force_cleanup()

    def _force_cleanup(self):
        """强制清理效果"""
        if self._effect:
            self._effect.destroy()
            self._effect = None
        self._active = False
        self._releasing = False

    def destroy(self):
        self._force_cleanup()

    @staticmethod
    def _vecDist(a, b):
        return math.sqrt(sum((b[i] - a[i]) ** 2 for i in range(3)))