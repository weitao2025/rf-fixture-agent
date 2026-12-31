# 射频专项风险评估规则说明

## 1. 定位

本规则引擎用于射频测试工装板的工程筛查，输入为嘉立创 EDA CLI 从真实 `.eprj3` 提取的 `DesignSnapshot`。评分用于排序和定位问题，不等同于 S 参数、场求解或实验室测量。

报告固定声明：

> 本评估为辅助参考，不等同 SI/PI 仿真。仅辅助评估，不能替代射频仿真或实验室测量。

本工具定位为**前置设计自查**：评估只依赖 `.eprj3` 工程与固定规则；HFSS/ADS/CST 仿真与 TDR 实测属于后续落地验证环节，不属于当前交付范围，也不是运行前提。

## 2. 单位与几何

- EDA PCB API 坐标和线宽单位：mil。
- 内部计算统一转 mm：`mm = mil * 0.0254`。
- 圆弧离散为折线，弦高误差默认不大于 `0.02 mm`。
- 线宽参与有效间距计算：

```text
edge_gap = centerline_distance - (width_a + width_b) / 2
```

## 3. 网络分类

网络角色由 `config/board_profile.yaml`（或 `config/board_profiles/<工程名>.yaml`）显式配置优先，其次由正则规则推断；profile 中可用 `exclude_roles: [rf]` 将某个网络从正则推断的角色中排除（例如 NFC 线圈 `ANT`）。未匹配到板级 profile 的工程只使用空 profile + 正则默认值，不会沿用 GSM 夹具 profile。

| 角色 | 默认识别 | 说明 |
| --- | --- | --- |
| RF | `^RF`、`RF_`、`^ANT`、`^GSM`、`^DCS`、`^PCS`、`^PA_`、`^LNA`、`^SMA`、`^CMW`、`^DUT` | 射频路径或端口；不再用裸 `TX*/RX*`（避免命中 UART/CAN/LED 网络） |
| 电源 | `VCC*`、`VDD*`、`PWR*`、`+5V`、`+12V` | 普通电源网络，用于 RF/电源平行耦合规则 |
| 大电流 | `VBAT*`、`VIN*`、`VBUS*`、`BAT*`、`VCC*`、`VDD*`、`PWR*`、`+5V`、`+12V` | 需要配置电流优先级；可与 `power` 角色同时存在 |
| 地 | `GND`、`AGND`、`PGND`、`DGND`、`EARTH`、`SHIELD`、`VSS` | 回流与屏蔽 |
| 测试端口 | 焊盘 `J<n>` 且网络为 RF（或 `board_profile.ports` 显式声明）；连接器封装 `U.FL`/`MMCX`/`BNC` 或连接器样式位号上的 `SMA`（`SMA_K/J...` 连接器封装）；`SMA` 二极管封装（如 `SMA_L4.3-W2.6-...`）不算端口 | 端口或探针 |

如果网络被用户配置为 RF 但没有频率信息，规则输出 `INFO` 级“频率未知”，不进行谐波阶次推断。

## 4. 通用几何特征

对任意两条不同网络的走线/圆弧离散段计算：

- 最小中心线距离 `d_center`；
- 有效边距 `edge_gap`；
- 平行判定角 `parallel_angle`，默认 10 度；
- 投影重叠长度 `parallel_length`；
- 层关系：同层、相邻层、远层；
- 最近的端点或焊盘距离。

只有同时满足以下条件才进入“显著并行”候选：

```text
parallel_length >= min_parallel_length_mm
edge_gap <= max_edge_gap_mm
```

## 5. 规则一：谐波耦合

### 数据

- RF 网络的基频 `f0`，可由 `board_profile.yaml` 指定；
- 谐波阶次 `n`，默认 2 到 3；
- `lambda_n = c / (n * f0 * sqrt(eps_eff))`；
- 并行长度、边距和层关系；
- 端口、测试点或暴露焊盘的命中情况。

### 评分

```text
electrical_ratio = parallel_length / lambda_n
length_score = clamp(electrical_ratio / 0.25, 0, 1)
gap_score = clamp((max_edge_gap - edge_gap) / max_edge_gap, 0, 1)
layer_score = 1.0 (same) / 0.7 (adjacent) / 0.2 (far)
order_factor = 1.0 (2nd) / 0.8 (3rd) / 0.6 (higher)

score = 100 * order_factor *
        (0.45 * length_score + 0.35 * gap_score + 0.20 * layer_score)
```

### 输出

- 坐标：最严重并行段的中点；
- 原因：谐波频率、并行长度、边距、层关系；
- 建议：增加间距、缩短平行段、地屏蔽、低通滤波、检查端接。

## 6. 规则二：射频与大电流走线近距离/并行串扰

### 数据

- RF 网络和 `high_current` 网络；
- 大电流网络的线宽；
- 可选的已知电流 `current_a`；
- 平行或非平行近距离、最小边距、并行长度和层关系。

### 评分

```text
current_score = clamp(current_a / reference_current_a, 0, 1)
（没有电流时使用线宽相对参考线宽的比值）
proximity_score = clamp((max_proximity - minimum_edge_gap) / max_proximity, 0, 1)
length_score = clamp(parallel_length / reference_parallel_length_mm, 0, 1)

score = 100 *
        (0.55 * proximity_score + 0.25 * length_score + 0.20 * current_score) *
        layer_factor

默认 max_proximity = 2.0 mm；非平行但最小边距小于阈值的线段也会命中。
```

### 输出

- 风险位置：并行段中点；
- 原因：RF 网络、电流网络、线宽、并行长度、边距；
- 建议：正交跨线、拉开间距、增加地回流、加宽大电流路径。

## 7. 规则三：地回流连续性

### 数据

- RF 走线中心线；
- 参考地铜区域（优先使用 `getCopperRegion()` 的实际铜面，无法取得时用覆铜边框并降低置信度）；
- 相邻铜层中实际存在 GND 覆铜/焊盘/走线的参考平面（顶层微带 + 底层地铜按相邻参考平面计入回流覆盖率）；
- 地过孔位置和密度；
- 叠层与介质厚度；
- 走线是否跨越地铜缺口。

### 评分

沿 RF 走线按固定步长采样：

```text
coverage_ratio = 有地铜覆盖的采样点 / 总采样点
via_score = clamp(1 - actual_stitch_density / required_stitch_density, 0, 1)
split_penalty = 跨越缺口或分割区的采样比例

score = 100 *
        (0.50 * (1 - coverage_ratio) +
         0.30 * via_score +
         0.20 * split_penalty)
```

### 输出

- 风险位置：最差采样点；
- 原因：覆盖率、过孔间距、缺口位置；
- 建议：补地铜、增加缝合地孔、避免跨分割、缩短回流路径。

## 8. 规则四：测试端口隔离

### 数据

- 端口器件或测试焊盘：`board_profile.ports` 声明的端口、RF 网络上的 `J<n>` 焊盘，以及 `U.FL/MMCX/BNC` 连接器封装与连接器位号上的 `SMA` 封装；通用板上的普通排针 `J*` 与 SMA 二极管封装不计入；
- 端口到端口的最小边距；
- 端口馈线的并行长度；
- 共用回流和地铜覆盖；
- 端口暴露铜面积。

### 评分

```text
distance_score = clamp((required_distance - actual_distance) / required_distance, 0, 1)
feed_score = clamp(parallel_length / reference_length, 0, 1)
return_score = 共用回流且地过孔不足 ? 1 : 0

score = 100 *
        (0.50 * distance_score +
         0.30 * feed_score +
         0.20 * return_score)
```

### 输出

- 风险位置：端口间最近点；
- 原因：端口间距、平行馈线长度、共用回流；
- 建议：增大端口间距、地墙/地铜隔断、分离回流、减少平行馈线。

## 9. 规则五：探针干扰风险

### 数据

- 测试焊盘或探针焊盘（仅 RF 网络上的测试焊盘，或 `board_profile.test_points` 声明的测试点；非 RF 未声明的 TP 焊盘不计入）；
- 所属网络是否为 RF；
- 支线长度；
- 探针焊盘直径/暴露面积；
- 最近地焊盘或地过孔的距离；
- 最高关注频率对应的 `lambda / 20`。

### 评分

```text
stub_score = clamp(stub_length / (lambda / 20), 0, 1)
ground_score = clamp((required_ground_distance - actual_ground_distance) / required_ground_distance, 0, 1)
size_score = clamp(pad_diameter / reference_pad_diameter, 0, 1)
rf_bonus = 0.2 (if net is RF)

score = 100 * min(1,
        0.45 * stub_score +
        0.30 * ground_score +
        0.25 * size_score +
        rf_bonus)
```

### 输出

- 风险位置：探针焊盘中心；
- 原因：支线长度、地距离、焊盘尺寸、RF 网络；
- 建议：缩短支线、减小焊盘、增加局部地、远离敏感线。

## 9.1 规则六：RF 与电源走线平行耦合

### 数据

- `rf` 角色网络和 `power` 角色网络；
- 同层/相邻层/远层的平行段；
- 平行长度、有效边距、电源线宽。

### 评分

```text
length_score = clamp(parallel_length / reference_parallel_length_mm, 0, 1)
gap_score = clamp((max_edge_gap - edge_gap) / max_edge_gap, 0, 1)
width_score = clamp(power_width_mil / reference_width_mil, 0, 1)
layer_factor = 1.0 (same) / 0.7 (adjacent) / 0.2 (far)

score = 100 * (0.50 * length_score + 0.30 * gap_score + 0.20 * width_score) * layer_factor
```

默认阈值：`max_edge_gap_mm=3.0`、`min_parallel_length_mm=2.0`、`reference_parallel_length_mm=20.0`、`reference_width_mil=40.0`。低于 15 分不输出。

## 9.2 规则七：射频端口附近地铜连续性

### 数据

- 射频端口（J1/J2、SMA/U.FL/MMCX/BNC 封装或 `board_profile.ports`）；
- 端口同层 3 mm 环状采样点（默认 48 个）；
- 相邻 GND 参考平面的环状覆盖率（按 0.75 权重计入，避免“顶层端口 + 完整底层地”被误判为 CRITICAL）；
- 最近 GND 铜皮/焊盘/走线距离；
- 3 mm 内的 GND 过孔数量；
- 若工程没有任何 GND 几何，输出 `HIGH / 80 / confidence=C` 的数据不足风险。

### 评分

```text
coverage_score = 1 - covered_samples / total_samples
distance_score = 1.0 if nearest_ground is None else clamp(nearest_ground / required_ground_distance, 0, 1)
via_score = clamp(1 - ground_via_count / required_ground_vias, 0, 1)

score = 100 * (0.70 * coverage_score + 0.20 * distance_score + 0.10 * via_score)
```

默认：`ring_radius_mm=3.0`、`copper_search_radius_mm=0.5`、`required_ground_distance_mm=2.0`、`via_search_radius_mm=3.0`、`required_ground_vias=2.0`。

`metrics.same_layer_coverage_ratio` 与 `metrics.reference_plane_coverage_ratio` 分别记录同层与参考平面的覆盖率，`reference_layers` 记录实际参与计算的相邻铜层 ID。

## 9.3 规则八：测试点周围避让

### 数据

- `pad_type=TEST`、位号 `TP*` 或 `board_profile.test_points` 配置的测试点；
- 同层异网焊盘、走线、过孔的最小净距；
- 测试点之间的最近净距；
- 测试点到板框的距离。

### 评分

```text
clearance_score = clamp((min_copper_clearance - actual_clearance) / min_copper_clearance, 0, 1)
spacing_score = clamp((min_test_pad_spacing - actual_spacing) / min_test_pad_spacing, 0, 1)
edge_score = clamp((board_edge_margin - actual_edge_margin) / board_edge_margin, 0, 1)

score = 100 * (0.55 * clearance_score + 0.25 * spacing_score + 0.20 * edge_score)
```

默认：`min_copper_clearance_mm=0.5`、`min_test_pad_spacing_mm=2.0`、`board_edge_margin_mm=1.0`。规则不把 EDA 覆铜 outline 当作障碍，因为 outline 常覆盖整板；实际 fill 的热焊盘避让应在工程侧确认。

## 9.4 规则九：50Ω 阻抗筛查

### 数据

- RF 网络（由 `board_profile.yaml` 或 `net_classes.rf_regex` 识别）；
- 真实叠层：铜层 ID、介质厚度、介电常数、铜厚；
- 信号层相邻的 GND 参考平面（必须存在真实 GND 铜几何）；
- 目标阻抗 `50Ω` 与允许容差（默认 ±10%）。

### 模型与评分

```text
单参考平面：Hammerstad/Jensen 微带线一阶估算
双参考平面：对称带状线一阶估算
error_ratio = abs(Z0 - 50) / 50

若 error_ratio > tolerance：
    score = min(100, 15 + (error_ratio - tolerance) * 250)
```

规则还会用二分法按同一阶模型反算目标线宽，写入 `metrics.target_width_mil`，作为改版建议的量化依据。

### 数据缺口

- 叠层缺少铜层、介质厚度或介电常数：输出 `INFO`、`confidence=C`、`metrics.data_gap=true`，不静默假定阻抗；
- 某信号层附近找不到真实 GND 参考平面：按层输出 `INFO`、`confidence=C` 的数据缺口。

本规则明确是一阶工程筛查，不是场求解器结果；如需更高置信度，可在后续落地验证阶段用 HFSS/ADS/CST 或 TDR 复核连接器 launch、过孔和实际蚀刻（不属于当前交付范围）。

## 9.5 规则十：阻抗不连续筛查

### 数据

- RF 网络的真实走线段（含线宽与层）；
- 真实过孔：RF 换层过孔与 GND 回流过孔；
- 内层地铜几何：用于判断参考面是否连续。

### 检查项

1. **线宽突变**：同一 RF 网络、同一层、端点相接（容差 0.02 mm）的两段走线，宽度比 ≥ `width_step_ratio`（默认 1.5）时命中；过短线段（< `min_segment_length_mm`）和极细线（< `min_step_width_mil`）跳过。
2. **换层回流缺失**：RF 过孔在 `max_return_via_distance_mm`（默认 2.0 mm）范围内没有 GND 过孔，或内层缺少地铜几何时命中。

```text
width_step_ratio = max(w_a, w_b) / min(w_a, w_b)
score_width_step = min(100, 40 + (width_step_ratio - ratio_limit) * 30)
score_return_via = min(100, 100 * (0.75 * normalized_distance + plane_penalty) + 10)
```

### 数据缺口

- 工程中读不到任何 GND 过孔时，`metrics.data_gap=true`、`confidence=C`，输出“无法确认回流路径”的提示，而不是静默判定合格；
- 内层无地铜会写入 `metrics.inner_layers_without_ground`。

本规则只用于筛查阻抗突变与回流断点；过渡段形状、过孔 stub、反焊盘寄生如需更高置信度，可在后续落地验证阶段用 HFSS/ADS/CST 或 TDR 复核。

配置见 `config/rules.yaml`：

```yaml
impedance_discontinuity:
  enabled: true
  width_step_ratio: 1.5
  min_step_width_mil: 1.0
  min_segment_length_mm: 0.5
  connection_tolerance_mm: 0.02
  max_return_via_distance_mm: 2.0
```

## 9.6 规则十一：基础 DFM

### 检查项

- 最小走线宽度（默认 `4 mil`）与最大走线宽度（默认 `200 mil`，按宽度值聚合；宽走线提示封顶 MEDIUM）；
- 测试点最小直径（默认 `0.5 mm`）与最大直径（默认 `3.0 mm`）；
- 过孔最小环宽（默认 `0.10 mm`，整板聚合为一条并给出数量/最差值）与过孔最小钻孔（默认 `0.20 mm`，低于时提示确认微孔/盲埋孔工艺）；
- PTH 通孔焊盘最小环宽（默认 `0.10 mm`，支持槽孔按较优方向判定，NPTH 与无网络机械安装孔不检查；孔径来自 `getState_Hole()`）；
- 焊盘、走线、圆弧、过孔到板边最小距离（默认 `0.30 mm`；焊盘按 `width/height` 与旋转计算真实轴向半宽）；
- 没有真实板框（`board_outline` 为空）时不合成板边、跳过板边类检查，由 `MISSING_BOARD_OUTLINE` 数据缺口提示。
- 所有阈值比较带 1 µm 数值容差（`_MM_EPS = 1e-3`），恰好等于阈值（如 0.30 mm 板边净距）不因 float 舍入误报。

### 说明

基础 DFM 只覆盖可由 `DesignSnapshot` 确定性计算的项目；阻焊开窗、拼板、装配和板厂特殊工艺仍需人工确认。测试点直径检查只作用于 `pad_type=TEST`、`TP*` 或 `board_profile.test_points` 配置的焊盘。

## 10. 评分与置信度

### 严重等级

| 分数 | 等级 |
| ---: | --- |
| 0-19 | INFO |
| 20-39 | LOW |
| 40-59 | MEDIUM |
| 60-79 | HIGH |
| 80-100 | CRITICAL |

### 置信度

- A：叠层、网络、铜面、过孔、端口信息齐全；
- B：缺少部分铜面实际区域或电流数据；
- C：缺少频率/叠层/地信息，结果只能作为提示。

置信度为 C 的风险不得单独作为“通过/失败”依据，只能提示补数据。

### 10.1 约束优先级与冲突处理

自动改版按以下硬约束优先级执行，任何软目标都不能突破硬约束：

1. 板框/坐标边界、短路与铜间距、线宽工艺上下限、最大平移/旋转；
2. 四类动作的安全子集（锁定走线、多分支端点、无法安全放置的隔离铜等）；
3. 50Ω 阻抗、DFM 建议和耦合优化等工程目标。

例如：为满足 50Ω 目标需要把 RF 线宽从 12 mil 加宽到 110 mil，但加宽后会突破与相邻网络的最小铜间距时，`ActionPlanner` 直接抛出 `PRECHECK_FAILED`，不会生成“满足阻抗但短路”的方案。正确做法是移动相邻铜/改层/重新布线，再重新评估；报告中的目标线宽只是量化建议，不是强制执行值。

评估层不会静默取舍规则冲突。`assess/conflicts.py` 会检测并输出：

- `IMPEDANCE_TARGET_EXCEEDS_MAX_WIDTH` / `IMPEDANCE_TARGET_BELOW_MIN_WIDTH`：阻抗目标线宽超出工艺/DFM 上下限；
- `IMPEDANCE_WIDTH_VS_CLEARANCE`：阻抗加宽会压缩异网铜间距；
- `DFM_PAD_MIN_VS_PROBE_EXPOSURE`：DFM 最小焊盘与探针寄生/相邻干扰目标冲突；
- `PORT_ISOLATION_VS_PROBE_ACCESS`：端口隔离与探针测试点密度冲突。

每条冲突记录包含 `rule_ids`、`message`、`details`、`resolution_policy` 和 `auto_resolved=false`，HTML 报告单列“规则冲突（未自动取舍）”表。上述执行层门禁是独立的安全策略，不是评估层替工程师做取舍。详见 [rule-basis-and-conflicts.md](rule-basis-and-conflicts.md)。

## 11. 去重与聚合

- 同一规则、同一网络对、相同层且坐标距离小于聚合半径的命中合并；
- 保留最高分和所有证据坐标；
- 报告中显示规则命中数量和唯一风险点数量；
- 不做跨规则压制，避免谐波问题掩盖地回流问题。

## 12. 免责声明

所有报告固定显示：

> 本评估为辅助参考，不等同 SI/PI 仿真。本报告为基于几何与网络规则的工程筛查，仅辅助评估，不能替代射频仿真或实验室测量。仿真与 TDR 实测属于后续落地验证环节，不属于当前交付范围；本工具只依赖 `.eprj3` 工程文件与固定规则校验。
