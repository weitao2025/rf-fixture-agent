# 真实开源工程验证记录

> 验证日期：2026-12-31 · 工具版本：v0.2.0 · 环境：Windows 10 x64、Python 3.12、`lceda-pro` 4.1.128（嘉立创 EDA Pro 兼容版本）

本文记录用**网上真实、公开的开源硬件工程**对工具做的端到端分析验证，以及验证过程中发现并修复的问题。目标工程不随本仓库分发（仅保存在本地 `build/validation/`，已被 `.gitignore` 忽略）；本文保留验证命令、统计结果、截图与脱敏后的报告产物。

## 1. 验证对象

| 项目 | 内容 |
| --- | --- |
| 仓库 | [`Enter-tainer/gps_tracker`](https://github.com/Enter-tainer/gps_tracker)（Apache-2.0） |
| 验证时提交 | `34b56e6`（`feat(cli): add RFC 8628 Device Flow as default Cloudflare Access login (#96)`） |
| 工程路径 | `hardware/pcb/nrf52840 gps tracker/nrf52840 gps tracker.eprj3` |
| 工程内容 | nRF52840 GPS 追踪器；v1（Meshtastic 原型）与 v2.1（TraceveilV2）两版 PCB 及 6 份原理图；v2.1 由 EasyEDA Pro 4.1.105 保存（入口 `updated_at 2026-11-25`） |
| 工具读取对象 | 工程登记的 PCB 列表第一块 `PCB1`（v2.1）；其 4 层板为 94.996 × 29.997 mm（3740 × 1181 mil） |
| 选取理由 | 真实量产级 4 层无线/GNSS 硬件工程，包含射频天线网络、电源/电池网络、多层叠层、双面器件与大量过孔；文件由较旧版本 EDA 保存，恰好能检验工具的兼容性 |

获取方式（只取硬件 PCB 目录，不把第三方工程提交进本仓库）：

```powershell
git clone --depth 1 --filter=blob:none --sparse https://github.com/Enter-tainer/gps_tracker.git build/validation/gps_tracker
cd build/validation/gps_tracker
git sparse-checkout set hardware/pcb
```

## 2. 验证结果总览

| 命令 | 结果 | 耗时 | 关键数据 |
| --- | --- | --- | --- |
| `parse`（默认严格校验，修复后） | 成功 | 31.7 s | `legacy_compatible`；7 份源文档；原工程只读未变 |
| `parse --no-format-validation` | 成功 | 14.4–15.4 s | 与默认结果一致 |
| `parse` 快照统计 | — | — | 262 层 / 4 铜层 / 26 网络 / 35 器件 / 148 焊盘 / 376 段走线 / 0 圆弧 / 1 折线 / 4 覆铜 / 72 过孔；板厚 1.586 mm |
| `risk --no-llm --html --csv`（修复后） | 成功 | 14.5 s | 11 条规则全部执行、无规则错误、数据完整；0 条风险 |
| `risk` + 项目板级 profile | 成功 | 20.8 s | 3 条风险：HIGH 1 / LOW 1 / INFO 1（见 §4） |
| `analyze`（基线报告） | 成功 | 33.6 s | `run_id=20261231-102647-d824fc8b`，0 风险，DRC `0` |
| `run --dry-run "把 GPS_TX 顶层走线宽度从 10 mil 改成 12 mil。"` | 被预检拒绝 | 32.5 s | `PRECHECK_FAILED`：与相邻 GPS_RX 间距 0.4824 → 0.457 mm，低于 0.5 mm 安全约束（符合预期） |
| `run "把 GPS_TX 顶层走线宽度从 10 mil 改成 9 mil。"` | 成功 | 75.6 s | 4 条走线 10 → 9 mil；差分 modified=4；回读校验 `pass`；DRC `0 → 0`；原工程哈希不变 |
| GUI 加载工程预览 | 成功 | — | 26 网络 / 148 焊盘 / 0 风险；三个页签正常显示（见 `overview.png`） |

`run` 真实改版的证据（`run_id=20261231-102806-ced4d15f`）：

- `concrete_actions`：`change_trace_width`，net=`GPS_TX`，layer=1，4 个 LINE 图元，`before_width=10.0` → `target_width=9.0`；
- 回读差分：`{"added":0,"removed":0,"modified":4}`，`verification.status=pass`；
- DRC 对比：`before_total=0`、`after_total=0`、`status=pass`；
- 原始工程目录哈希：`source_hash_before == source_hash_after == fadfb8d8…`（只读副本机制有效）。

## 3. 验证中发现并修复的问题

### 问题 1：板框折线路径含命令字符时解析错位（严重，已修复）

- **现象**：修复前 `risk` 对该工程报 **144 条 `dfm_basic` CRITICAL（100 分）**，原因全是“焊盘到板边净距为负”（最远到 -74.14 mm）；板框 bbox 被算成 1259.74 × 4921 mil（32 × 125 mm），而焊盘/器件实际位于 3740 × 1181 mil（95 × 30 mm）范围内。
- **根因**：该工程的板框是一个带圆角的 polyline，EasyEDA 路径为 `[x0, y0, "L", x1, y1, ...]` 这种数字与命令字符混合的数组。`scripts/extract_snapshot.js` 原来的实现按“每两个数组元素取一对坐标”，遇到 `"L"` 时配对整体错位，板框几何被算乱。
- **修复**：数字开头的路径先过滤出所有有限数值再按顺序配对（与 Python 侧 `source_to_polygons` 的 best-effort 规则一致），`scripts/extract_snapshot.js` 与 `js/extract_snapshot.js` 同步修改。修复后板框 bbox 为 `3740 × 1181 mil = 94.996 × 29.997 mm`，144 条虚假 DFM 风险清零。
- **回归测试**：`tests/test_real_project_compat.py::test_extract_snapshot_outline_parser_drops_path_tokens`。

### 问题 2：旧版本 EDA 保存的工程被严格格式校验挡住（已修复）

- **现象**：默认 `parse`（及 GUI 预览）直接失败：`PROJECT_INVALID`（`工程源文件格式校验失败`），无法打开这个真实工程。
- **根因**：4.1.128 的 `format validate` 对 4.1.105 保存的文件报大量 `SCHEMA_REQUIRED` 等 schema 漂移错误。逐文件核对结果：两块 PCB 在 lenient 模式下均为 0 error；原理图中只有 `MCU.esch2` 在 lenient 下仍有 4 个错误（`DATA_NOT_JSON` 1、`REF_DANGLING` 3）。工具只读取和改写 PCB 文档，却被原理图的兼容性问题整体阻断。
- **修复**：`safety/project_guard.py` 增加 `PCB_SUFFIXES = {".epcb2"}` 策略——**PCB 文档校验失败仍是硬门禁**；原理图/面板文档的格式问题记录为 `tolerated` 告警并继续。`loader/normalizer.py` 在 `meta.format_validation.tolerated_documents` 中显式暴露被容忍的文档。原工程最终以 `legacy_compatible` 状态成功加载，且原文件字节未被修改。
- **回归测试**：`tests/test_real_project_compat.py`（原理图 schema 漂移被容忍、PCB 校验失败仍阻断）。

### 问题 3：阻抗不连续规则的原因文案与事实不符（已修复）

- **现象**：声明 `GPS_ANT` 为射频网络后，规则报 HIGH：`换层过孔附近缺少地回流过孔：最近 GND 过孔 1.15 mm，超过 2.00 mm 要求。内层 [15, 16] 缺少地铜几何。` —— 1.15 mm 并未超过 2.00 mm，实际触发原因是内层缺少可识别的地铜几何，文案误导工程师。
- **修复**：`rules/impedance_discontinuity.py` 按实际情况分别输出“超过要求 / 已满足间距要求（但内层缺少地铜几何） / 未读取到 GND 过孔”。
- **回归测试**：`tests/test_rules.py::test_impedance_discontinuity_missing_inner_plane_reason_is_accurate`。

## 4. 板级 profile 下的射频规则验证

默认网络命名正则（`^RF|^ANT|^GSM|...`）不会把 `GPS_ANT` 识别为射频网络，因此默认 0 条风险并不代表射频规则失效，而是**网表角色未被识别**。为该工程写了一个板级 profile（`docs/real-project-validation/nrf52840_gps_tracker.yaml`，放入 `config/board_profiles/` 后自动匹配工程名）：

```yaml
project: nrf52840 gps tracker
default_frequency_mhz: 1575.42
nets:
  GPS_ANT: {role: rf, roles: [rf], frequency_mhz: 1575.42}
  VBAT:    {roles: [power, high_current]}
  3.3V_AON: {roles: [power]}
  3.3V_SW:  {roles: [power, high_current]}
```

重新运行 `risk --no-llm` 得到 3 条风险，均围绕真实射频网络 `GPS_ANT`：

| 等级 | 分数 | 规则 | 原因（摘要） |
| --- | --- | --- | --- |
| HIGH | 78.1 | `impedance_discontinuity` | 换层过孔 `3fba3ad5cb6679bb`：最近 GND 过孔 1.15 mm（满足 ≤2 mm），但内层 [15, 16] 缺少可识别的地铜几何，换层回流路径不连续 |
| LOW | 37.5 | `ground_return_continuity` | GPS_ANT 沿线地铜覆盖率 25.0%，13.7 mm 内 12 个 GND 过孔，铜面跳变 0.0% |
| INFO | 10.0 | `impedance_50ohm` | 第 1 层附近未找到可识别的 GND 参考平面，无法计算 50Ω |

### 由此暴露的已知局限（建议后续增强，非本次修复范围）

1. **内电层 PLANE 的网络名未进入快照**：该工程内层 15/16 在 `.epcb2` 的 `LAYER` 记录中分别是 `PLANE/GND` 与 `PLANE/3V3`，但 `eda.pcb_Layer.getAllLayers()` 只返回默认名 `Inner1/Inner2`，快照没有内层平面几何，导致规则认为“内层缺少地铜”。后续可在加载阶段解析 `.epcb2` 的 `LAYER` 记录补充平面网络名，或让规则把“无几何的 PLANE 层”按待人工确认处理。
2. **`missing_planes` 判定偏严**：当前把“所有非 1/2 铜层都必须有地几何”当作换层回流条件，常见的 `Signal-GND-PWR-Signal` 四层板会因电源内层被列为缺失而触发 HIGH；建议仅检查射频过孔相邻的参考层是否为地（或明确声明为电源平面时不计入缺失）。
3. **射频网络识别依赖命名或 board profile**：如 `GPS_ANT` 这类不含默认前缀的射频网需通过板级 profile 声明角色；可在文档/CLI 增加“未识别到 RF 网络”的提示（当前 `data_gaps` 只检查数据缺失，不检查角色缺失）。

## 5. 验证产物

| 文件 | 说明 |
| --- | --- |
| `docs/real-project-validation/overview.png` | GUI 加载真实工程的界面截图（262 层 / 4 铜层 / 26 网络 / 0 风险） |
| `docs/real-project-validation/baseline_report.html` | 修复后默认规则的风险基线报告（0 条风险，板框正确） |
| `docs/real-project-validation/profile_baseline_report.html` | 加板级 profile 后的风险报告（3 条风险） |
| `docs/real-project-validation/profile_risk_findings.json` | 上述 3 条风险的结构化数据 |
| `docs/real-project-validation/nrf52840_gps_tracker.yaml` | 本次验证使用的板级 profile 示例 |
| `docs/real-project-validation/revision_report.html` | 真实改版（GPS_TX 10→9 mil）生成的完整报告 |
| `docs/real-project-validation/revision_change_log.json` | 真实改版的前后快照差分记录（4 条 LINE modified） |

## 6. 复现步骤摘要

```powershell
$env:PYTHONPATH = "src"
$proj = "build/validation/gps_tracker/hardware/pcb/nrf52840 gps tracker/nrf52840 gps tracker.eprj3"

python -X utf8 -m rf_fixture_agent --root . parse --project $proj --output build/validation/real_gps_parsed_strict.json
python -X utf8 -m rf_fixture_agent --root . risk --project $proj --output build/validation/real_gps_risk.json --html build/validation/real_gps_report.html --csv build/validation/real_gps_risk.csv --no-llm
python -X utf8 -m rf_fixture_agent --root . analyze --project $proj
python -X utf8 -m rf_fixture_agent --root . run --project $proj --instruction "把 GPS_TX 顶层走线宽度从 10 mil 改成 9 mil。" --no-llm
```

加板级 profile 的验证：把 `docs/real-project-validation/nrf52840_gps_tracker.yaml` 复制到 `config/board_profiles/` 后重跑 `risk` 即可。
