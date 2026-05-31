// __multiversion__
// 信号：加载代码会根据平台自动添加 #version 100 或 #version 300 es
precision highp float;

// ═════════════════════════════════════════════════════════════════════════╗
// ║  OpenTrackingTrail — 刀光顶点着色器（完全注释版）                         ║
// ═════════════════════════════════════════════════════════════════════════╝
// 
// 【本文件职责】
//   1. 从 Python 端通过 SetExtraUniformValue 传入的 4 个 vec4 中解码位置数据
//   2. 根据当前顶点的 x（根部↔尖端）和 z（历史帧混合因子）计算最终世界坐标
//   3. 将计算结果传给 gl_Position，由 GPU 光栅化
//
// 【数据编码回顾（Python → Uniform → 这里解码）】
//   参见 Client.py 中的 renderKnifeModel() 方法
//
//   EXTRA_VECTOR1 = [now_begin.x, now_begin.y, now_begin.z, progress_encoded]
//   EXTRA_VECTOR2 = [now_end.x,   now_end.y,   now_end.z,   mix_end_encoded]
//   EXTRA_VECTOR3 = [last_begin.x, last_begin.y, last_begin.z, mix_end_encoded2]
//   EXTRA_VECTOR4 = [last_end.x,   last_end.y,   last_end.z,   mix_end_z_encoded]
//
//   位置解码：float(int(EXTRA_VECTOR1.x * 1000.0)) * 0.001
//     → 截断小数到第3位，恢复原始位置（因为颜色编码在第4位小数）
//
//   颜色解码：abs(EXTRA_VECTOR1.x - float(int(EXTRA_VECTOR1.x*1000.0))*0.001) * 10000.0
//     → 提取第4位小数 × 10000 = 原始颜色值（0.0~0.99）
//
// ═════════════════════════════════════════════════════════════════════════╝

#include "vertexVersionCentroidUV.h"
#include "uniformExtraVectorConstants.h"

#include "uniformWorldConstants.h"
#include "uniformEntityConstants.h"
#include "uniformPerFrameConstants.h"
#ifdef USE_SKINNING
#include "uniformAnimationConstants.h"
#endif

#line 13

// ── 顶点属性输入 ──
attribute mediump vec4 POSITION;   // 顶点本地坐标（模型空间），x∈[0,1]根部→尖端，z∈[0,1]历史混合
attribute vec2 TEXCOORD_0;         // UV坐标（来自模型，但本shader未直接使用）
attribute vec4 NORMAL;             // 法线（来自模型，本shader未直接使用）

#if defined(USE_SKINNING)
#ifdef MCPE_PLATFORM_NX
attribute uint BONEID_0;           // NX平台骨骼ID（uint类型）
#else
attribute float BONEID_0;          // 其他平台骨骼ID（float类型，整数存储）
#endif
#endif

#ifdef COLOR_BASED
	attribute vec4 COLOR;           // 顶点颜色（如果启用）
	varying vec4 vertColor;         // 传递给片段着色器
#endif

varying vec4 light;                // 光照颜色（传递给片段着色器）
varying vec4 fogColor;             // 雾效颜色（传递给片段着色器）

#ifdef USE_OVERLAY
	// 在特定Android设备上绘制马时，overlay颜色会出现垃圾数据
	// 将overlay颜色改为高精度似乎可以修复测试设备上的问题
	varying highp vec4 overlayColor;
#endif

#ifdef TINTED_ALPHA_TEST
varying float alphaTestMultiplier;
#endif

#ifdef GLINT
varying vec2 layer1UV;
varying vec2 layer2UV;
varying vec4 tileLightColor;
varying vec4 glintColor;
#endif

#ifdef RNGL_LIGHT
uniform vec4 HIDE_COLOR;           // 自定义灯光方向（当启用RNGL_LIGHT时）
#endif


// ═════════════════════════════════════════════════════════════════════════╗
// ║  光照强度计算（原版MC光照逻辑，本项目未修改）                              ║
// ═════════════════════════════════════════════════════════════════════════╝
const float AMBIENT = 0.45;       // 环境光强度
const float XFAC = -0.1;         // X方向光照系数
const float ZFAC = 0.1;          // Z方向光照系数

float lightIntensity(vec4 position, vec4 normal) {
#ifdef FANCY
#if defined(NETEASE_SKINNING) && defined(USE_SKINNING)
	MAT4 boneMat = GetBoneMatForNetease(int(BONEID_0));
    vec3 N = normalize( boneMat * NORMAL ).xyz;
#else//NETEASE_SKINNING
	vec3 N = normalize( WORLD * normal ).xyz;
#endif
	N.y *= TILE_LIGHT_COLOR.w; // TILE_LIGHT_COLOR.w 包含光照方向

	// 处理双面多边形的背面剔除
#ifdef FLIP_BACKFACES
#if defined(NETEASE_SKINNING) && defined(USE_SKINNING)
	vec3 viewDir = normalize( boneMat * POSITION ).xyz;
#else //NETEASE_SKINNING
	vec3 viewDir = normalize((WORLD * position).xyz);
#endif
	if( dot(N, viewDir) > 0.0 )
		N *= -1.0;
#endif

#ifdef RNGL_LIGHT
	vec3 lightDir = normalize(HIDE_COLOR.xyz);  // 灯光方向使用世界坐标
	float dLight = max(0.0, dot(N, lightDir));  // 方向光漫反射
	return dLight * (1.0-AMBIENT-0.2) + AMBIENT+0.2;  // 原始范围 [0.65, 1.0]
#else
	float yLight = (1.0+N.y) * 0.5;
	return yLight * (1.0-AMBIENT) + N.x*N.x * XFAC + N.z*N.z * ZFAC + AMBIENT;
#endif // RNGL_LIGHT

#else
	return 1.0;
#endif
}

#ifdef GLINT
vec2 calculateLayerUV(float offset, float rotation) {
	vec2 uv = TEXCOORD_0;
	uv -= 0.5;
	float rsin = sin(rotation);
	float rcos = cos(rotation);
	uv = mat2(rcos, -rsin, rsin, rcos) * uv;
	uv.x += offset;
	uv += 0.5;
	return uv * GLINT_UV_SCALE;
}
#endif


#ifdef USE_UV_FRAME_ANIM
uniform vec4 UV_FRAME_ANIM_PARAM;	// (gridRowInverse, gridColInverse, gridCol, curFrame)

vec2 calculateFrameAnimUV(vec2 uv, float gridRowInverse, float gridColInverse, float gridCol, float curFrame) {
	float curRow = floor(curFrame * gridColInverse + 0.1);
	float curCol = curFrame - curRow * gridCol;	
	return (uv + vec2(curCol, curRow)) * vec2(gridColInverse, gridRowInverse);
}
#endif

// ═════════════════════════════════════════════════════════════════════════╗
// ║  Smooth — 平滑过渡函数（类似 smoothstep）                                   ║
// ═════════════════════════════════════════════════════════════════════════╝
// 输入：value ∈ [0, 1]
// 输出：平滑过渡曲线
//   当 value < 0.5（即原value/1.0*2.0 < 1.0）：
//     返回 pow(value*2, 2) / 2 = 2*value²（缓入）
//   当 value >= 0.5：
//     返回 (-pow(value*2-2, 2) + 2) / 2 = -2*(value-1)² + 1（缓出）
// 效果：S形曲线，让刀光四边形在两个历史帧之间的过渡更平滑
float Smooth(float value){
	float Progress = value / 1.0 * 2.0;   // 映射到 [0, 2]
	if (Progress < 1.0){
		// 缓入阶段：二次函数
		Progress = pow(value / 1.0 * 2.0, 2.0);
	}
	else{
		// 缓出阶段：二次函数（镜像）
		Progress = -pow(value / 1.0 * 2.0 - 2.0, 2.0);
		Progress += 2.0;
	}
	Progress *= 0.5;
	return Progress;
}

// ═════════════════════════════════════════════════════════════════════════╗
// ║  ★★★ main() — 顶点着色器入口点 ★★★                                       ║
// ═════════════════════════════════════════════════════════════════════════╝
// 
// 【核心原理】
//   模型的每个顶点只有本地坐标 POSITION(x, y, z)
//     x ∈ [0, 1] → 刀光"根部"(0) ↔ "尖端"(1)
//     z ∈ [0, 1] → 历史帧混合因子（0=完全上一帧，1=完全当前帧）
//
//   我们需要将 (x, z) 映射到世界坐标，使得：
//     - x=0, z=0 → last_begin（上一帧根部世界坐标）
//     - x=1, z=0 → last_end  （上一帧尖端世界坐标）
//     - x=0, z=1 → now_begin（当前帧根部世界坐标）
//     - x=1, z=1 → now_end  （当前帧尖端世界坐标）
//
//   然后在 last↔now 之间做双线性插值（用 Smooth 函数平滑）
//
// ═════════════════════════════════════════════════════════════════════════╝
void main()
{
	POS4 entitySpacePosition;
	POS4 entitySpaceNormal;

	// ── ★★★ 第1步：从 EXTRA_VECTOR 解码世界坐标 ★★★ ──
	// 编码规则（Python端）：
	//   now_begin_pos = (nx, ny, nz)
	//   存入 EXTRA_VECTOR1.x = nx * 1000（整数部分=位置，小数第4位=颜色）
	//   解码：float(int(EXTRA_VECTOR1.x*1000.0))*0.001
	//         int() 截断小数 → 只保留整数部分（位置）
	//         *0.001 还原回原始坐标
	//
	// 例如：位置=1.234，颜色r=0.5
	//   编码：1.234 + 0.5*0.0001 = 1.23405
	//   解码位置：int(1.23405*1000)=int(1234.05)=1234 → 1234*0.001=1.234 ✓
	//   解码颜色：abs(1.23405 - 1.234)*10000 = 0.00005*10000 = 0.5 ✓

	vec3 now_begin_pos = vec3(
		float(int(EXTRA_VECTOR1.x * 1000.0)) * 0.001,   // now_begin.x
		float(int(EXTRA_VECTOR1.y * 1000.0)) * 0.001,   // now_begin.y
		float(int(EXTRA_VECTOR1.z * 1000.0)) * 0.001     // now_begin.z
	);
	vec3 now_end_pos = vec3(
		float(int(EXTRA_VECTOR2.x * 1000.0)) * 0.001,   // now_end.x
		float(int(EXTRA_VECTOR2.y * 1000.0)) * 0.001,   // now_end.y
		float(int(EXTRA_VECTOR2.z * 1000.0)) * 0.001     // now_end.z
	);
	vec3 last_begin_pos = vec3(
		float(int(EXTRA_VECTOR3.x * 1000.0)) * 0.001,   // last_begin.x
		float(int(EXTRA_VECTOR3.y * 1000.0)) * 0.001,   // last_begin.y
		float(int(EXTRA_VECTOR3.z * 1000.0)) * 0.001     // last_begin.z
	);
	vec3 last_end_pos = vec3(
		float(int(EXTRA_VECTOR4.x * 1000.0)) * 0.001,   // last_end.x
		float(int(EXTRA_VECTOR4.y * 1000.0)) * 0.001,   // last_end.y
		float(int(EXTRA_VECTOR4.z * 1000.0)) * 0.001     // last_end.z
	);

	// ── ★★★ 第2步：从 EXTRA_VECTOR 的 w 分量解码混合信息 ★★★ ──
	// EXTRA_VECTOR2.w 的编码格式（Python端）：
	//   w = mix_end_x + mix_begin_x
	//   其中 mix_end_x = abs(encoded_val) + ValueDict[int(val>=0)]
	//   ValueDict = [1000, 3000]（1000=正号标记，3000=负号标记）
	//
	// 解码步骤：
	//   1. EXTRA_VECTOR2.w * 0.001 → 缩小1000倍，分离整数和小数部分
	//   2. int(EXTRA_VECTOR2.w * 0.001) → 整数部分 = mix_end 的符号标记（1或3）
	//   3. EXTRA_VECTOR2.w*0.001 - float(int(...)) → 小数部分 = mix_end 的实际值
	//   4. *10.0 → 还原（因为编码时除了10）
	//
	// EXTRA_VECTOR3.w 和 EXTRA_VECTOR4.w 同理（存储 mix_begin 信息）
	//
	// 最终得到：
	//   EXTRA_VECTOR5_type  = 符号标记 - 2（得到 -1, 0, 1 的方向标志）
	//   EXTRA_VECTOR5_value = 实际混合值
	//   （具体对应关系见 Python 端 encode 逻辑，这里直接沿用原版变量名）

	// ── 解码 EXTRA_VECTOR2.w（对应 mix_end_x + mix_begin_x）───
	vec3 EXTRA_VECTOR5_type = vec3(
		float(int(EXTRA_VECTOR2.w * 0.001)) - 2.0,    // mix_end 方向标志
		float(int(EXTRA_VECTOR3.w * 0.001)) - 2.0,    // mix_begin 方向标志（副本1）
		float(int(EXTRA_VECTOR4.w * 0.001)) - 2.0     // mix_begin 方向标志（副本2）
	);
	vec3 EXTRA_VECTOR5_value = vec3(
		(EXTRA_VECTOR2.w * 0.001 - float(int(EXTRA_VECTOR2.w * 0.001))) * 10.0,
		(EXTRA_VECTOR3.w * 0.001 - float(int(EXTRA_VECTOR3.w * 0.001))) * 10.0,
		(EXTRA_VECTOR4.w * 0.001 - float(int(EXTRA_VECTOR4.w * 0.001))) * 10.0
	);

	// ── 解码 EXTRA_VECTOR2.w 的小数部分（对应 mix_begin 信息）───
	// 编码时：mix_begin_x = abs(encoded) + ValueDict[int(val>=0)]，ValueDict=[0.1, 0.3]
	// 解码时需先 ×10 再取小数部分
	vec3 EXTRA_VECTOR6_type = vec3(
		float(int((EXTRA_VECTOR2.w - float(int(EXTRA_VECTOR2.w))) * 10.0)) - 2.0,
		float(int((EXTRA_VECTOR3.w - float(int(EXTRA_VECTOR3.w))) * 10.0)) - 2.0,
		float(int((EXTRA_VECTOR4.w - float(int(EXTRA_VECTOR4.w))) * 10.0)) - 2.0
	);
	vec3 EXTRA_VECTOR6_value = vec3(
		(EXTRA_VECTOR2.w * 10.0 - float(int(EXTRA_VECTOR2.w * 10.0))) * 10.0,
		(EXTRA_VECTOR3.w * 10.0 - float(int(EXTRA_VECTOR3.w * 10.0))) * 10.0,
		(EXTRA_VECTOR4.w * 10.0 - float(int(EXTRA_VECTOR4.w * 10.0))) * 10.0
	);

	// ── ★★★ 第3步：计算混合后的"尖端"位置 ★★★ ──
	// now_z_end_pos = mix_end 方向标志 × mix_end 实际值
	// 用途：在 now_end 和 last_end 之间做更精细的插值
	vec3 now_z_end_pos = EXTRA_VECTOR5_type * EXTRA_VECTOR5_value;

	// ── ★★★ 第4步：计算混合后的"根部"位置 ★★★ ──
	// now_z_begin_pos = mix_begin 方向标志 × mix_begin 实际值
	// 用途：在 now_begin 和 last_begin 之间做更精细的插值
	vec3 now_z_begin_pos = EXTRA_VECTOR6_type * EXTRA_VECTOR6_value;

	// ── ★★★ 第5步：缩放顶点坐标 ★★★ ──
	// POSITION.z 和 POSITION.x 来自模型文件（open_knife_light_mesh.json）
	// 模型空间中 z∈[0,1] 是混合因子，x∈[0,1] 是根部→尖端
	// 乘以 0.01641 将模型单位映射到世界单位（经验值，与刀光长度匹配）
	POSITION.z *= 0.01641;
	POSITION.x *= 0.01641;

	// ── ★★★ 第6步：计算方向向量 ★★★ ──
	// direct_last = 上一帧刀光方向（last_end - last_begin 的归一化向量）
	// direct_now  = 当前帧刀光方向（now_end - now_begin 的归一化向量）
	// direct_now_z = 混合后的方向（now_z_end - now_z_begin 的归一化向量）
	vec3 direct_last = normalize(last_end_pos - last_begin_pos);
	vec3 direct_now  = normalize(now_end_pos - now_begin_pos);
	vec3 direct_now_z = normalize(now_z_end_pos - now_z_begin_pos);

	// ── ★★★ 第7步：计算"上一帧相对当前帧的偏移" ★★★ ──
	// last_self_pos = last_begin - now_begin（上一帧根部相对当前帧根部的偏移）
	// z_self_pos   = now_z_begin - now_begin（混合根部相对当前帧根部的偏移）
	vec3 last_self_pos = (last_begin_pos - now_begin_pos);
	vec3 z_self_pos   = (now_z_begin_pos - now_begin_pos);

	// ── ★★★ 第8步：根据 x 坐标（根部↔尖端）缩放世界坐标 ★★★ ──
	// POSITION.x ∈ [0, 0.01641]（模型空间根部→尖端）
	// 乘以长度（now_begin 到 now_end 的距离）将其映射到世界空间宽度
	POSITION.x *= length(now_begin_pos - now_end_pos);

	// ── ★★★ 第9步：双线性插值计算最终顶点位置 ★★★ ──
	// 这是最核心的数学运算！
	//
	// POSition1 = mix(direct_now * x, last_self_pos + direct_last * x, z)
	//   → 在"当前帧方向"和"上一帧偏移方向"之间按 z 做线性混合
	//   → x 越大（越靠近尖端），direct_now*x 的贡献越大
	//   → z 越大（越靠近当前帧），direct_now 的贡献越大
	//
	// POSition2 = mix(direct_now * x, z_self_pos + direct_now_z * x, z)
	//   → 同上，但用混合方向和混合偏移（更精细的控制）
	//
	// 最终：POSITION.xyz = mix(POSition2, POSition1, pow(z, 2.0))
	//   → 用 Smooth(z²) 做最终混合（S形曲线，让过渡更平滑）
	//   → z² 使得根部（z小）更偏向 POSition2，尖端（z大）更偏向 POSition1

	vec3 POSition1 = mix(direct_now * POSITION.x, last_self_pos + direct_last * POSITION.x, POSITION.z);
	vec3 POSition2 = mix(direct_now * POSITION.x, z_self_pos + direct_now_z * POSITION.x, POSITION.z);
	POSITION.xyz = mix(POSition2, POSition1, pow(POSITION.z, 2.0));

	// ── 骨骼变换（原版MC逻辑，本项目未修改）───
#ifdef USE_SKINNING
#ifdef NETEASE_SKINNING
		MAT4 boneMat = GetBoneMatForNetease(int(BONEID_0));
		entitySpacePosition = boneMat * POSITION;
		entitySpaceNormal = boneMat * NORMAL;
#else
	#if defined(LARGE_VERTEX_SHADER_UNIFORMS)
		entitySpacePosition = BONES[int(BONEID_0)] * POSITION;
		entitySpaceNormal = BONES[int(BONEID_0)] * NORMAL;
	#else
		entitySpacePosition = BONE * POSITION;
		entitySpaceNormal = BONE * NORMAL;
	#endif
#endif
#else
	// 无骨骼动画：直接变换
	entitySpacePosition = POSITION * vec4(1, 1, 1, 1);
	entitySpaceNormal = NORMAL * vec4(1, 1, 1, 0);
#endif

	// ── 投影变换：世界坐标 → 裁剪坐标 ──
	POS4 pos = WORLDVIEWPROJ * entitySpacePosition;
	gl_Position = pos;

	// ── 光照计算 ──
#ifdef RNGL_UNLIT
	float L = 1.0;
#else
	float L = lightIntensity(entitySpacePosition, entitySpaceNormal);
#endif

#ifdef USE_OVERLAY
	L += OVERLAY_COLOR.a * 0.35;
#endif

#ifdef TINTED_ALPHA_TEST
	alphaTestMultiplier = OVERLAY_COLOR.a;
#endif

	light = vec4(vec3(L) * TILE_LIGHT_COLOR.xyz, 1.0);

#ifdef COLOR_BASED
	vertColor = COLOR;
#endif
	
#ifdef USE_OVERLAY
	overlayColor = OVERLAY_COLOR;
#endif

#ifndef NO_TEXTURE
	uv = TEXCOORD_0;
#endif

#ifdef USE_UV_ANIM
	uv.xy = UV_ANIM.xy + (uv.xy * UV_ANIM.zw);
#endif

#ifdef USE_UV_FRAME_ANIM
	uv = calculateFrameAnimUV(uv, UV_FRAME_ANIM_PARAM.x, UV_FRAME_ANIM_PARAM.y, UV_FRAME_ANIM_PARAM.z, UV_FRAME_ANIM_PARAM.w);	
#endif

#ifdef GLINT
	glintColor = GLINT_COLOR;
	layer1UV = calculateLayerUV(UV_OFFSET.x, UV_ROTATION.x);
	layer2UV = calculateLayerUV(UV_OFFSET.y, UV_ROTATION.y);
	tileLightColor = TILE_LIGHT_COLOR;
#endif

	// ── 雾效计算 ──
	fogColor.rgb = FOG_COLOR.rgb;
	fogColor.a = clamp(((pos.z / RENDER_DISTANCE) - FOG_CONTROL.x) / (FOG_CONTROL.y - FOG_CONTROL.x), 0.0, 1.0);
}
