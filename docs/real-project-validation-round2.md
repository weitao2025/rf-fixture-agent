# 真实工程验证（第二轮）：多工程 DFM 专项

> 目的：用**真实公开工程**（非自制样例）验证工具在 RX/DFM 场景下的可用性，重点检查现有 `dfm_basic` 是否漏检。
> 工具版本：v0.2.0（本轮修复后）；EDA：嘉立创 EDA 专业版 `lceda-pro 4.1.128.eafc08c8`；Windows。

## 1. 验证对象

| 工程 | 来源（均公开可查） | 说明 |
| --- | --- | --- |
| RA6E2 | [`easyeda/easyeda-viewer`](https://github.com/easyeda/easyeda-viewer) `samples/RA6E2-eprj3`（Apache-2.0，commit `7f63cd8`） | 2 层 53.34×22.86 mm MCU 开发板，含 4 个 PCB 文档、2 块板 |
| H610 | 同仓库 `samples/H610-eprj3` | 6 层 179.95×224.87 mm 电脑主板（LGA1700），1046 网络 / 6529 焊盘 / 32427 段走线 / 6646 过孔 |
| X86-PC | 同仓库 `samples/X86-PC-eprj3` | 4 层 179.95×224.87 mm X86 主板，1103 网络 / 6521 焊盘 / 37303 段走线 / 4542 过孔 |
| official-4layer | [`easyeda/using-easyeda-cli-to-design-pcb-with-ai`](https://github.com/easyeda/using-easyeda-cli-to-design-pcb-with-ai) `board/rev3-4layer` | 嘉立创 EDA 官方 CLI 案例板：4 层 96.52×49.53 mm LED 徽章板 |
| gps_tracker（回归） | [`Enter-tainer/gps_tracker`](https://github.com/Enter-tainer/gps_tracker)（Apache-2.0） | 第一轮已完整验证；本轮仅回归 `risk` |

> 说明：H610/X86-PC 的 `.epcb2` 源文件本身无法通过 4.1.128 `format validate`（悬空引用等历史缺陷，`strict` 与 `lenient` 均报错），属于"旧/脏"真实文件，只读分析时用 `parse --no-format-validation`；`risk` 本身不做格式校验。写入链路（`run`/`apply`）的强制校验保持不变。
> EasyEDA 客户端可以正常打开这些工程，说明它们仍是有效设计数据；工具把这些缺口如实记录为分析前提，不做静默修正。

## 2. 结果总览

| 工程 | parse 规模（铜层/网络/焊盘/走线/过孔） | 板框（mm） | risk 总数 | DFM 发现（聚合后） | 数据完整性 |
| --- | --- | --- | --- | --- | --- |
| RA6E2 | 2 / 46 / 175 / 485 线 + 192 弧 / 113 | 53.34 × 22.86 | **0**（修复前 174 条虚假 CRITICAL） | 0 | 完整 |
| H610 | 6 / 1046 / 6529 / 32427 / 6646 | 179.95 × 224.87 | 412（其中 DFM 3、test_port_isolation 407、harmonic 1、impedance 1） | **3**：MEDIUM / CRITICAL / HIGH | 不完整（叠层缺介质参数，见 §5） |
| X86-PC | 4 / 1103 / 6521 / 37303 线 + 8 弧 / 4542 | 179.95 × 224.87（修复前误算 398.22 × 404.32） | 480（其中 DFM 5、test_port_isolation 475） | **5**：MEDIUM×2 / HIGH×2 / CRITICAL | 完整 |
| official-4layer | 4 / 74 / 719 / 2475 / 380 | 96.52 × 49.53 | **0** | 0 | 完整 |
| gps_tracker（默认 profile） | — | — | **0** | 0 | 完整 |

各板 DFM 明细：

**H610**
- `CRITICAL`：11 个通孔焊盘最小环宽 < 0.10 mm，最差焊盘 `G2` 环宽 −0.622 mm（阻焊槽孔尺寸大于焊盘边；高度可疑，建议核对封装与板厂槽孔工艺）。
- `HIGH`：16 个过孔钻孔 6 mil（0.152 mm）< 0.20 mm 默认阈值（其余 6630 个为 8 mil / 0.203 mm）；需确认是否激光微孔/盲埋孔。
- `MEDIUM`：1177 条走线宽度 3.5 mil < 4.0 mil 默认最小线宽（高密度 BGA 扇出区）。
- 板边：走线/圆弧/过孔/焊盘到板边净距均 ≥ 0.30 mm（最小：走线 0.944 mm、过孔 0.305 mm、焊盘 1.328 mm）。

**X86-PC**
- `CRITICAL`：9 个通孔焊盘环宽 < 0.10 mm（1 个圆孔焊盘与钻孔等大 ≈ 0；8 个 `G7` 槽孔焊盘环宽 0.089 mm）。
- `HIGH`：29 条 3.0 mil、41 条 3.2 mil 细线；`MEDIUM`：11142 条 3.5 mil 细线（高密度主板真实的细线工艺风险）。
- `MEDIUM`：6 条 393.7 mil 宽走线高于 200 mil 上限（电源铜条，属提示性建议，已把"过宽"封顶为 MEDIUM）。
- 板边：全部 ≥ 0.30 mm（修复板框后凭空的"离板/越界"告警全部消失）。

**RA6E2 / official-4layer / gps_tracker**：所有 DFM 检查通过（含新增的 PTH 环宽：RA6E2 最小 0.249 mm；板边最小 0.445 mm）。

## 3. 本轮发现并修复的缺陷

| # | 缺陷 | 真实工程中的表现 | 修复 |
| --- | --- | --- | --- |
| 1 | 矩形路径 `R` 的 y 语义反了 | EasyEDA `['R', x, y, w, h]` 的 y 是**上边**，矩形向 `y−h` 延伸（`easyeda-viewer` 渲染器 `collectPathPts` 及 H610/X86 的 `DIMENSION` 标注均如此）。工具按 `y+h` 展开，导致 RA6E2 板框与铺铜整体偏移一个板高（900 mil，53.34×22.86 mm 的板子上焊盘/走线全落在框外）→ 174 条"焊盘到板边 −15.96 mm"虚假 CRITICAL | `extract_snapshot.js`（`scripts/` 与 `js/`）、`loader/normalizer.py`、`domain/geometry.py`、`execution/verifier.py` 统一为 y 上边语义；RA6E2 误报清零 |
| 2 | 折线路径含 `ARC` 命令时坐标错位 | X86-PC 板框路径形如 `[x0,y0,"L",x1,y1,"ARC",角度,ex,ey,...]`。此前"过滤数字再两两配对"把角度值混进坐标，板框被算成 398×404 mm（实为 180×225）→ 94 个过孔、30 条走线端点被误判越界或贴近板边 | 新增按词法解析 flat path（`ARC/CARC` 取端点、跳过角度），JS 与 Python（`flat_path_points`）一致；板框恢复正确，误报清零 |
| 3 | 大工程 PCB 索引等待过短 | H610 在 `open` 后约 34 s 才索引出 PCB，脚本固定 30 s（60×500 ms）重试 → 报 `NO_PCB` | `extract_snapshot.js` 与 `eda/session.py` 改为 120 s 时间预算轮询；H610/X86-PC 均成功 |
| 4 | 快照超过 CLI 8 MB 返回上限 | H610 快照 39–50 MB、X86-PC 29 MB，`invoke` 返回 `RESULT_TOO_LARGE` | 提取器传入临时输出路径，脚本用 `eda.sys_FileSystem.saveFileToFileSystem` 落盘后仅回传小确认；旧客户端无该 API 时回退内联返回 |
| 5 | `test_port_isolation` 复杂度失控 | 74 个 J 焊盘端口 × 32k 段走线，每对端口重复全量过滤并做全量两两平行检测 → H610 单规则 >60 s 不结束 | 线段按网络建索引、端口地回流距离预计算、网络对结果缓存；`parallel_candidates` 增加空间网格预筛（保持结果等价）。单规则 H610 2.4 s；整板 `risk`（含提取与报告）H610 63 s、X86-PC 48 s |
| 6 | 隔离覆铜 y 坐标偏移 | `add_isolation_copper` 把参数 `y` 当矩形底边（`center−w/2`），而 EDA 的 `R` 以 y 为上边 → 实际生成的隔离铜皮整体下偏一个铜皮宽度；规划器与校验器的板框检查/bbox 同样按底边假设 | 规划器改为 `y = center + w/2`（上边）、板框检查改为 `y−height ≥ min_y`，垂直走线的过孔位置同步修正；校验器期望 bbox 改为 `[y−height, y]` |

## 4. DFM 覆盖面的补齐（本轮重点）

| 检查项 | 修复前 | 修复后 | 默认阈值（`config/rules.yaml`） |
| --- | --- | --- | --- |
| 走线/圆弧/过孔到板边净距 | **只检查焊盘**；走线与过孔贴边/越界完全漏检 | 走线（两端点）、圆弧（两端点）、过孔（直径半径）均检查，按最差项聚合成 1 条发现 | `min_copper_to_edge_mm: 0.30` |
| 通孔焊盘环宽 | **只检查过孔环宽**，PTH 焊盘环宽漏检（且快照无孔径字段） | JS 通过 `pad.getState_Hole()` 读取孔径/槽孔尺寸并落盘；检查 PTH 焊盘环宽；**仅 `plated` 焊盘**（排除 NPTH 安装孔）；槽孔按两种相对方向取较大环宽 | `min_pad_annular_ring_mm: 0.10` |
| 过孔钻孔孔径 | 无 | 过孔钻孔低于阈值时聚合告警（提示确认微孔/盲埋孔工艺） | `min_via_drill_mm: 0.20` |
| 线宽超限 | 每条走线一条发现（H610 1177 条刷屏） | 按宽度值聚合为 1 条/宽度档（带数量与示例 ID） | `min_trace_width_mil: 4.0` / `max_trace_width_mil: 200.0` |
| 宽走线等级 | 400 mil 电源铜条被评为 CRITICAL（98.4 分） | "过宽"封顶 MEDIUM（35–55 分），作为电源路径提示性建议 | — |

> 注：当前仍不具备完整 DFM 的以下数据源——丝印/阻焊开窗/装配间距/拼版工艺边/Gerber 铜面；这些仍需在 EDA 原生 DRC 或板厂 DFM 工具中复核。`dfm_basic` 定位是"从几何快照可确定性计算的制造风险预筛查"。

## 5. 仍未处理的观察与限制（如实记录）

1. **通用板上 `test_port_isolation` 噪声大**：规则把所有 `J\d+` 焊盘当作测试端口（含无网络焊盘），H610/X86-PC 分别产生 407/475 条端口间距提示。这是该规则面向"射频工装测试端口"的语义；后续建议：仅对 profile 声明的 ports/test_points 或射频网络上的 J 焊盘生效。
2. **`rf_regex` 按命名推断射频网络**：H610 的 UART 网络 `RXD`/`TXD` 被 `^RX`/`^TX` 命中，产生 1 条 50Ω + 1 条谐波提示；**第三轮已收窄默认正则（移除 `^TX|^RX`）**，H610 风险总数由 412 降为 410；若板卡确实以 `TX/RX` 命名射频网络，请用板级 profile 声明 `rf` 角色（第一轮 gps_tracker 已示范 `GPS_ANT` 的写法）。
3. **H610 叠层缺介质数据**：`data_complete=false`、`MISSING_STACKUP`（工程叠层仅给出层名/厚度，缺介电常数），阻抗类结论按工具设计降级并标注。这是真实工程数据缺口，不是误报。
4. **大板报告体积**：H610/X86-PC 的 HTML 报告约 11–12 MB（内嵌铺铜多边形与 SVG），JSON 1.6–2.0 MB。功能正常，如需分享可只发摘要 JSON。
5. **`parse` 的格式校验策略**：H610/X86-PC 源文件需要 `--no-format-validation` 才能解析（真实历史脏数据）；若按默认策略会得到明确的 `PROJECT_VALIDATION_FAILED` 与原因，写入类命令仍严格阻断。

## 6. 复现命令

```powershell
$env:PYTHONPATH = "src"
# 解析（H610/X86-PC 为旧格式真实文件，只读分析时跳过严格校验）
python -X utf8 -m rf_fixture_agent --root . parse --project "<board>.eprj3" --output parsed.json
# 风险与 DFM（含 HTML/CSV）
python -X utf8 -m rf_fixture_agent --root . risk --project "<board>.eprj3" --output risk.json --html report.html --csv risk.csv --no-llm
# 单元测试（含本轮新增 DFM/几何回归）
python -X utf8 -m pytest -q
```

## 7. 归档产物

- `docs/real-project-validation/round2/validation_summary.json`：四块板快照统计、规则计数、DFM 发现明细
- `docs/real-project-validation/round2/ra6e2_report.html`：RA6E2 风险报告（0 发现）
- `docs/real-project-validation/round2/official_4layer_report.html`：官方四层板风险报告（0 发现）
- 单元测试新增：`tests/test_dfm_extended.py`（矩形路径 y 上边、ARC 词法、走线/过孔/焊盘板边、钻孔、PTH 环宽与槽孔方向、NPTH 排除、隔离覆铜上边语义、宽走线等级与聚合）
