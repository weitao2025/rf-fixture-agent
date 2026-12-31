# 第六轮真实工程验证：真实产品板 + 核心板 + AI 工程样板 + 第三方生成文件兼容

- 日期：2026-12-31
- 样本：15 个新工程（6 个 GitHub 仓库，来源见 `round6/validation_summary.json`）
- 结论：**1 个新修复（只读 schema 容差）+ 1 个已确认的开放问题（第三方工程焊盘旋转丢失）+ 3 类行为被证实正确**；真实硬件板（NUCLEO DAQ、ESP32 音乐播放机）零误报。

## 一、样本与结果

| 工程 | 来源 / 许可 | 规模（网络/器件/焊盘/走线/过孔） | parse | risk（修复后） |
| --- | --- | --- | --- | --- |
| ESP32-S31 掌机（lovely-him） | CERN-OHL-P-2.0 | 仓库只存了 312 字节 PCB 存根（DOCHEAD+META） | ok | 0 条 + 5 个数据缺口（如实：MISSING_NETS/PADS/TRACKS/GROUND_NET/BOARD_OUTLINE） |
| NUCLEO-G474RE 双通道 DAQ 扩展板（michael-QQ7） | 无 LICENSE，本地只读 | 14/23/81/68/133，58.0×53.34 mm | ok | **0 条、数据完整** |
| ESP32 音乐播放机（iyangming） | 本地只读 | 51/61/274/1017/150，72×48 mm | ok | **0 条、数据完整** |
| DupontZero ESP32 30P 核心板（xzx071115-bit） | 本地只读 | 29/3/46/0/0，27.4×50.3 mm | ok | 2 CRITICAL（Type-C 屏蔽脚越板边，**真实**） |
| DupontZero STM32 40P 核心板 | 本地只读 | 8/15/77/69/46，65.4×75.7 mm，4 层 | ok | risk 待补跑（见环境限制） |
| agent-eda-flow case1 555+Type-C 呼吸灯 | 扩展 LICENSE | 8/10/26，40.64×25.4 mm | ok | 0 条、数据完整 |
| agent-eda-flow case2 **故障板**（故意 EMC 缺陷） | 同上 | 4 层，8/12/28/4/2，55.88×35.56 mm | ok | **2 CRITICAL**（ANT_FEED/ANT_MAIN 地回流：地铜覆盖 0%、0 个 GND 过孔）+ 2 INFO（50Ω 无参考平面） |
| agent-eda-flow case2 **修复板** | 同上 | 4 层，151 走线/12 过孔 | ok | 1 MEDIUM（覆盖 48.6%、1 过孔）+ 2 INFO —— **故障板 vs 修复板区分明确** |
| agent-eda-flow case3 rev_a / rev_b | 同上 | 6/6/18 与 8/7/20 | ok（rev_b parse 因 EDA 卡顿 300s 超时，risk 14s 成功） | 均 0 条 |
| agent-eda-flow case4 signoff 前/后 | 同上 | 4 层，10/9/28 | ok | 各 1 MEDIUM（ANT_MAIN 覆盖 60.0%/59.1%、0 个 GND 过孔）——signoff 后仍留有真实地回流提示 |
| CircuitPulse case1/2（USB+555、Buck） | README only | PCB 为存根（板框+网络，0 器件 0 焊盘） | parse 曾硬失败 → **本轮已修复为只读容忍** | 0 条 + `MISSING_PADS` |
| CircuitPulse case3–6 | 同上 | 仅原理图（无 pcb 目录） | 清晰报 `missing_pcb_index` | — |

## 二、本轮发现与修复

### 已修复：只读 `parse` 对第三方生成文件的 schema 缺陷硬失败，而 `risk` 却能通过

CircuitPulse 的 epcb2 由第三方工具写入，缺 35 个必填字段（`SCHEMA_REQUIRED`），另有 `REF_DANGLING`/`COMPANION_MISSING`/`REF_UNVERIFIABLE` 各 1。同一工程 `parse` 报"工程可能已损坏"，`risk` 却能正常分析——不一致。修复（`safety/project_guard.py`）：只读路径在严格校验错误码全部落在 `{SCHEMA_REQUIRED, REF_DANGLING, COMPANION_MISSING, REF_UNVERIFIABLE}` 白名单内时容忍并记录告警（`tolerated_reason` 说明为第三方生成差异）；出现任何其他错误码（如截断记录）仍然硬失败；写入类命令始终严格校验。与第五轮"跨版本 PCB 只读宽容"同哲学。新增 2 项回归测试（`tests/test_round5_fixes.py`，共 11 项）。

### 开放问题：第三方生成工程的焊盘旋转在运行时丢失

DupontZero ESP32 板的 TYPE-C-31-M-12 屏蔽脚焊盘源文件 `relativeAngle: 90`（`padAngle: 0`），运行时 `getState_Rotation()` 返回 **0**，快照宽高未按旋转交换 → 板边净距报 **−0.58 mm**；若旋转生效应为 **−0.28 mm**（越界判定不变，精度受影响）。对照组：

- EDA 保存的工程（music_player、USB-Hub）：源 `relativeAngle: 90` 的焊盘快照 rotation 正确为 90 ✓；
- 第三方生成工程（dupont、agent-eda-flow）：全部旋转丢失（快照全 0）✗。

影响面：仅影响"焊盘到板边净距"的数值精度与严重度分级；环宽检查按槽孔较优方向判定（旋转不变）、焊盘间距按中心距计算，均不受影响。修复需要运行时 A/B 探测（当前被沙箱阻断），列入待办。

### 行为证实正确（非误报、非缺陷）

1. **空 PCB 存根如实报缺口**：game_machine 仓库只存了空壳 PCB，工具报 5 个数据缺口而非崩溃或编造；
2. **仅原理图工程清晰报错**：CircuitPulse case3–6 无 pcb 目录 → `missing_pcb_index`；
3. **故障板 vs 修复板区分明确**：agent-eda-flow case2 的 0% vs 48.6% 地铜覆盖、0 vs 12 个 GND 过孔，直接映射为 2 CRITICAL vs 1 MEDIUM。

## 三、环境限制（本轮待办）

沙箱"程序黑名单"开始拦截 `WMIC.exe`，而 lceda-pro CLI 冷启动派生 server copy 必须经由 wmic（`SPAWN_OWNER_FAILED: spawn EPERM`）。此前所有运行都复用已存活的编辑器进程；孤儿进程被清理后无法再冷启动。需在 安全中心 → 命令安全 → 程序黑名单 中解除 `WMIC.exe` 后补跑：

1. `dupont_stm32` 的 risk；
2. `flow_c3_rev_b` 的 parse（EDA 卡顿 300s + 外层 420s 超时被杀，重试机制本身正常）；
3. 焊盘旋转语义运行时 A/B 探测（确认 `relativeAngle` 与 `padAngle` 在运行时的消费方式）并修复提取器。

## 四、测试与交付

- 单元测试：**295 passed, 4 skipped, 2 xfailed**。
- 摘要与明细：`docs/real-project-validation/round6/validation_summary.json`。
- 样本保留在 `build/validation/round6/`（本地验证，未随仓库分发无 LICENSE 文件）。
