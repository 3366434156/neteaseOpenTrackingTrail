// __multiversion__
// 信号：加载代码会自动添加 #version 100 或 #version 300 es
precision highp float;

// ═════════════════════════════════════════════════════════════════════════╗
// ║  OpenTrackingTrail — 刀光片段着色器（完全注释版）                         ║
// ═════════════════════════════════════════════════════════════════════════╝
// 
// 【本文件职责】
//   1. 从 EXTRA_VECTOR 解码颜色和进度信息
//   2. 根据进度值在纹理上做 V轴滚动采样
//   3. 在 startColor ↔ endColor 之间按进度做颜色混合
//   4. 根据 BLOOM 宏控制透明度（泛光 vs 普通）
//
// 【数据编码回顾】
//   EXTRA_VECTOR1 = [now_begin.x,   now_begin.y,   now_begin.z,   progress_encoded]
//                      ↑位置           ↑位置          ↑位置          ↑进度（w分量）
//   EXTRA_VECTOR2 = [now_end.x,     now_end.y,     now_end.z,     mix_encoded]
//                      ↑位置+颜色     ↑位置+颜色      ↑位置+颜色     ↑混合信息
//   EXTRA_VECTOR3 = [last_begin.x,  last_begin.y,  last_begin.z,  mix_encoded]
//                      ↑位置+alpha   ↑位置+alpha    ↑位置          ↑混合信息
//   EXTRA_VECTOR4 = [last_end.x,    last_end.y,    last_end.z,    mix_encoded]
//                      ↑位置          ↑位置          ↑位置          ↑混合信息
//
// 【颜色编码（Python端 → 解码规则）】
//   颜色值 r,g,b,a ∈ [0.01, 0.99]（2位小数）
//   编码：位置 = 位置截断值 + 颜色*0.0001*符号
//   解码：abs(原始值 - 截断值) * 10000
//
//   例如 startColor.r = 0.5, 位置=1.234
//   → EXTRA_VECTOR1.x = 1.234 + 0.5 * 0.0001 = 1.23405
//   → 解码颜色：abs(1.23405 - 1.234) * 10000 = 0.00005 * 10000 = 0.5 ✓
//
// 【进度编码（w分量）】
//   EXTRA_VECTOR1.w = last_progress * 100 + target_progress
//   例如：last_progress=0.45, target_progress=0.56 → w = 45.56
//   解码：int(w) * 0.01 = 45 * 0.01 = 0.45 = last_progress
//         w - int(w)     = 0.56     = target_progress
//
// ═════════════════════════════════════════════════════════════════════════╝

#include "uniformExtraVectorConstants.h"
#include "fragmentVersionCentroidUV.h"
#include "uniformEntityConstants.h"
#include "uniformPerFrameConstants.h"

#include "uniformShaderConstants.h"
#include "util.h"

// ── 纹理采样器 ──
LAYOUT_BINDING(0) uniform sampler2D TEXTURE_0;  // 主纹理：刀光贴图
LAYOUT_BINDING(1) uniform sampler2D TEXTURE_1;  // 备用纹理（未使用）

varying vec4 light;      // 来自顶点着色器的光照值
varying vec4 fogColor;   // 来自顶点着色器的雾效值


void main()
{
	// ═══════════════════════════════════════════════════════════════════
	// ★★★ 第1步：解码进度值 ★★★
	// ═══════════════════════════════════════════════════════════════════
	// EXTRA_VECTOR1.w = last_progress*100 + target_progress
	//
	// 解码：
	//   last_progress   = int(EXTRA_VECTOR1.w) * 0.01     ← 整数部分是 last_progress
	//   target_progress = EXTRA_VECTOR1.w - int(...)        ← 小数部分是 target_progress
	//
	// 例如 w = 45.56：
	//   last_progress   = int(45.56) * 0.01 = 45 * 0.01 = 0.45
	//   target_progress = 45.56 - 45.0 = 0.56
	//
	// 含义：
	//   - progress 描述碎片在拖尾中的位置
	//   - progress=1.0 = 最新（靠近骨骼）= 在纹理的Y=1边缘
	//   - progress=0.0 = 最旧（靠近尾部）= 在纹理的Y=0边缘
	//   - 随着拖尾延伸，UV.v 从 target_progress 向 last_progress 滚动
	//     ↑ 形成拖尾"渐消"效果

	float last_progress   = float(int(EXTRA_VECTOR1.w)) * 0.01;
	//  ↑ 旧碎片进度（纹理V轴起点）→ 拖尾的"尾部"位置

	float target_progress = EXTRA_VECTOR1.w - float(int(EXTRA_VECTOR1.w));
	//  ↑ 新碎片进度（纹理V轴终点）→ 拖尾的"头部"位置

	// ═══════════════════════════════════════════════════════════════════
	// ★★★ 第2步：UV采样（水平翻转 + V轴滚动）★★★
	// ═══════════════════════════════════════════════════════════════════
	//
	// uv.x = 1.0 - uv.x：
	//   → 水平翻转纹理（因为刀光平面默认朝向可能反了，翻转修正）
	//
	// uv.y = mix(last_progress, target_progress, uv.y)：
	//   → 线性插值滚动：
	//     当 uv.y=0（三角形顶点1）→ uv.y=target_progress（拖尾头部，最新）
	//     当 uv.y=1（三角形顶点2）→ uv.y=last_progress（拖尾尾部，渐消）
	//   → 纹理沿V轴拉伸，覆盖整个碎片（从头部到尾部）
	//
	//   UV 纹理坐标系：
	//     (0,1)────(1,1)
	//       │  碎片   │          每碎片在 Y方向占一个区间
	//       │  纹理   │        [last_progress, target_progress]
	//     (0,0)────(1,0)

	vec4 color = texture2D(TEXTURE_0, vec2(1.0 - uv.x, mix(last_progress, target_progress, uv.y)));

	// ═══════════════════════════════════════════════════════════════════
	// ★ 透明度剔除 ★
	// ═══════════════════════════════════════════════════════════════════
	// 纹理的 alpha ≤ 0 时丢弃该像素（不做任何颜色输出）
	// 这确保了刀光纹理的透明区域不会遮挡视线
	if (color.a <= 0.0){
		discard;
	}

	// ═══════════════════════════════════════════════════════════════════
	// ★★★ 第3步：解码颜色值 ★★★
	// ═══════════════════════════════════════════════════════════════════
	//
	// 【颜色解码公式】
	//   decoded_color = abs(raw_value - truncated_value) * 10000.0
	//
	//   其中：
	//     raw_value       = 原始EXTRA_VECTOR分量（如 1.23405）
	//     truncated_value = float(int(raw_value*1000.0))*0.001 = 1.234
	//     diff            = 0.00005
	//     decoded         = 0.00005 * 10000 = 0.5  ← 颜色恢复！
	//
	// start_color 从 EXTRA_VECTOR1(xyz)=now_begin 和 EXTRA_VECTOR3.x=start_a 解码
	// end_color   从 EXTRA_VECTOR2(xyz)=now_end   和 EXTRA_VECTOR3.y=end_a   解码

	// ── start_color: 刀光起点颜色 ──
	//  r,g,b 编码在 EXTRA_VECTOR1.x,y,z（now_begin 位置）的小数位
	//  a     编码在 EXTRA_VECTOR3.x（last_begin.x）的小数位
	highp vec4 start_color = vec4(
		// r = 从 EXTRA_VECTOR1.x 的小数第4位解码
		abs(EXTRA_VECTOR1.x - float(int(EXTRA_VECTOR1.x * 1000.0)) * 0.001) * 10000.0,
		// g = 从 EXTRA_VECTOR1.y 的小数第4位解码
		abs(EXTRA_VECTOR1.y - float(int(EXTRA_VECTOR1.y * 1000.0)) * 0.001) * 10000.0,
		// b = 从 EXTRA_VECTOR1.z 的小数第4位解码
		abs(EXTRA_VECTOR1.z - float(int(EXTRA_VECTOR1.z * 1000.0)) * 0.001) * 10000.0,
		// a = 从 EXTRA_VECTOR3.x（last_begin.x）的小数第4位解码
		abs(EXTRA_VECTOR3.x - float(int(EXTRA_VECTOR3.x * 1000.0)) * 0.001) * 10000.0
	);

	// ── end_color: 刀光终点颜色 ──
	//  r,g,b 编码在 EXTRA_VECTOR2.x,y,z（now_end 位置）的小数位
	//  a     编码在 EXTRA_VECTOR3.y（last_begin.y）的小数位
	highp vec4 end_color = vec4(
		abs(EXTRA_VECTOR2.x - float(int(EXTRA_VECTOR2.x * 1000.0)) * 0.001) * 10000.0,
		abs(EXTRA_VECTOR2.y - float(int(EXTRA_VECTOR2.y * 1000.0)) * 0.001) * 10000.0,
		abs(EXTRA_VECTOR2.z - float(int(EXTRA_VECTOR2.z * 1000.0)) * 0.001) * 10000.0,
		abs(EXTRA_VECTOR3.y - float(int(EXTRA_VECTOR3.y * 1000.0)) * 0.001) * 10000.0
	);

	// ═══════════════════════════════════════════════════════════════════
	// ★★★ 第4步：颜色混合 ★★★
	// ═══════════════════════════════════════════════════════════════════
	//
	// color.rgb *= mix(end_color.rgb, start_color.rgb, mix(progress));
	//
	//   混合因子 = mix(last_progress, target_progress, uv.y)
	//   → 当 uv.y=0（头部）→ 混合因子=target_progress（大值，偏新）
	//     → color.rgb *= end_color.rgb（更多终点色）
	//   → 当 uv.y=1（尾部）→ 混合因子=last_progress（小值，偏旧）
	//     → color.rgb *= start_color.rgb（更多起点色）
	//
	//   典型效果：从根部的亮色渐变到尾部的暗/透明色

	color.rgb *= mix(end_color.rgb, start_color.rgb, mix(last_progress, target_progress, uv.y));

	// ═══════════════════════════════════════════════════════════════════
	// ★★★ 第5步：透明度处理 ★★★
	// ═══════════════════════════════════════════════════════════════════
	//
	// #ifdef BLOOM（泛光模式）:
	//   alpha=0.05（固定极低透明度）→ GPU渲染时叠加产生"发光"
	// #else（普通模式）:
	//   alpha *= mix(end_a, start_a, mix(progress))
	//   → 纹理alpha × 按进度混合的颜色alpha → 沿拖尾渐消

#ifdef BLOOM
		// 泛光模式：alpha=0.05（≈不可见，但叠加后产生发光效果）
		color.a = 0.05;
#else
		// 普通模式：纹理alpha × 颜色alpha混合
		color.a *= mix(end_color.a, start_color.a, mix(last_progress, target_progress, uv.y));
#endif
	
	// ── 最终输出 ──
	gl_FragColor = color;
}