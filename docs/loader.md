# 工程加载与解析模块

## 1. 目标

`rf_fixture_agent.loader` 是独立于改版动作和报告生成的工程读取层。它只做四件事：

1. 校验用户传入的 `.eprj3` 工程路径与入口 JSON；
2. 调用嘉立创 EDA Pro CLI 做源文件格式校验；
3. 打开 headless 会话并读取真实 PCB 图元；
4. 输出带明确单位的稳定结构化 JSON（同时保留 mil 与 mm）。

它不修改工程、不生成报告，也不使用任何预设演示数据冒充工程内容。

## 2. 真实调用链

```text
.eprj3 / 工程目录
  -> ProjectLoader.resolve_entry()
  -> ProjectLoader.inspect_entry()       # 入口 JSON 结构检查
  -> validate_project_sources()          # lceda-pro format validate
  -> LcedaSession (open --headless true)
  -> SnapshotExtractor
  -> js/extract_snapshot.js
  -> pcb_PrimitivePad.getAll()
     pcb_PrimitiveLine.getAll()
     pcb_PrimitiveArc.getAll()
     pcb_PrimitivePolyline.getAll()
     pcb_PrimitivePour.getAll()
     pcb_PrimitiveVia.getAll()
     pcb_PrimitiveComponent.getAll()
     pcb_Net.getAllNets()
     pcb_Layer.getAllLayers()
     pcb_Layer.getStackup()
  -> normalize_snapshot()
  -> 结构化 JSON
```

所有 `lceda-pro` 调用都通过 `src/rf_fixture_agent/eda/cli.py` 封装，包含显式
`--timeout`、JSON envelope 解析和异常映射。

### 2.1 源工程只读隔离

实测 `lceda-pro open` 会把 `.eprj3` 入口文件按 LF 归一化重写（CRLF -> LF），
直接打开用户工程会留下字节级改动。因此 `load()` 默认 `isolate_source=True`：
先把整个工程目录复制到临时目录，再打开副本提取快照，结束后临时目录自动删除。

- `meta.source_opened_via_copy`：本次是否通过副本打开（默认 `true`）；
- `meta.source_unchanged`：加载前后源工程树哈希是否一致（默认 `true`）；
- `meta.project_hash`：加载前源工程树哈希；
- 只有显式 `LoadOptions(isolate_source=False)` 才直接打开用户工程。

`analyze` 命令、`risk --csv` 以及示例脚本同样走副本路径，保证只读操作不改写源工程。

## 3. 官方 API 对应关系

| 输出字段 | 嘉立创 EDA Pro Editor API | 说明 |
| --- | --- | --- |
| `pads` | `eda.pcb_PrimitivePad.getAll()` + `pcb_PrimitiveComponent.getAllPinsByPrimitiveId()` | 独立焊盘和元件引脚焊盘都会读取，按图元 ID 去重 |
| `tracks.lines` | `eda.pcb_PrimitiveLine.getAll()` | 直线走线 |
| `tracks.arcs` | `eda.pcb_PrimitiveArc.getAll()` | 圆弧走线；保留角度并换算弧长 |
| `tracks.polylines` | `eda.pcb_PrimitivePolyline.getAll()` | 折线图元，保留 EasyEDA path 原始数组 |
| `pours` | `eda.pcb_PrimitivePour.getAll()` + `getCopperRegion()` | 覆铜边框、优先级、填充信息和路径 |
| `nets` | `eda.pcb_Net.getAllNets()` | 网络名、颜色、统计焊盘/走线/铜皮/过孔数量和布线长度 |
| `components` | `eda.pcb_PrimitiveComponent.getAll()` | 位号、封装、图层、坐标和旋转 |
| `vias` | `eda.pcb_PrimitiveVia.getAll()` | 过孔坐标和孔径 |
| `layers` | `eda.pcb_Layer.getAllLayers()` | 图层 ID、名称、类型、是否铜层 |
| `stackup` | `eda.pcb_Layer.getStackup()` | 叠层厚度、材料、介电常数、损耗角 |
| `board` | `pcb_PrimitivePolyline` 中板框层路径 | 板框轮廓与包围盒 |
| `drc` | `eda.pcb_Drc.checkDetailed({includeGroups:true})` | 可选读取，默认关闭 |

CLI 入口命令与本机验证：

```powershell
lceda-pro doctor
lceda-pro format validate --file <project>\pcb\PCB1.epcb2 --max-problems 200
lceda-pro open --path <project>.eprj3 --headless true
lceda-pro invoke --session <session-id> --code-file js/extract_snapshot.js --timeout 180000
```

## 4. 图层与坐标处理

### 4.1 图层

- 固定内置层 ID：`1` Top、`2` Bottom、`3/4` 丝印、`5/6` 阻焊、`7/8` 钢网、
  `9/10` 装配、`11` 板框、`12` 多层、`13` 文档、`14` 机械。
- 内层铜使用 `15..44`；`47..57` 是孔层、3D 壳层、飞线等特殊辅助层，不能
  当作铜层。实际活动铜层以 `pcb_Layer.getStackup()` 的
  `kind == "copper"` 为准。
- 每个图层输出 `kind`、`is_copper`、`active`、`coordinate_unit`，并在
  `stackup.layers` 中补充厚度（`thickness_mm`）、材料、`permittivity` 和
  `loss_tangent`。
- 焊盘、走线、铜皮均带 `layer_name`，避免只靠数字 ID 判断层。

### 4.2 坐标与线宽

嘉立创 EDA PCB API 的坐标和线宽原始单位为 **mil**。加载器统一保留原始
`*_mil` 字段，并输出 `*_mm` 字段：

```text
mm = mil * 0.0254
```

例如演示工程中 J1 焊盘：

```json
{
  "x_mil": 200.0,
  "y_mil": 1250.0,
  "x_mm": 5.08,
  "y_mm": 31.75,
  "width_mil": 100.0,
  "width_mm": 2.54
}
```

`pours[].outline`、`tracks.polylines[].path` 保留 EasyEDA 原始 path 数组，
同时给出 `outline_points_mil` / `outline_points_mm`、`path_points_*` 和
`*_bbox_mm`。路径中的非坐标参数（例如圆弧角度）不会被误换算。

## 5. 输出 JSON 结构

顶层字段：

```json
{
  "schema": "rf-fixture-agent/project-loader",
  "schema_version": "1.0.0",
  "meta": {},
  "project": {},
  "pcb": {},
  "board": {},
  "layers": [],
  "stackup": {},
  "nets": [],
  "components": [],
  "pads": [],
  "tracks": {"lines": [], "arcs": [], "polylines": [], "counts": {}},
  "pours": [],
  "vias": [],
  "drc": {},
  "counts": {},
  "warnings": []
}
```

`meta` 包含工程入口、工程树哈希、CLI 版本、CLI endpoint、session ID、提取时间、
格式校验证据、单位和加载选项。完整字段定义见
`src/rf_fixture_agent/loader/normalizer.py`。

## 6. 错误码与典型报错

| 错误码 | 触发条件 | 用户提示 |
| --- | --- | --- |
| `PROJECT_NOT_FOUND` | 路径不存在、空路径 | 检查 `.eprj3` 路径或所在目录 |
| `PROJECT_INVALID` | 入口 JSON 语法错误、缺少 profile/pcbs、缺少 pcb 源文件、format validate 失败 | 工程可能已损坏；在 EDA 中打开并另存后重试 |
| `PROJECT_OPEN_FAILED` | CLI 能启动但工程打不开或 JS 提取失败 | 检查 CLI 版本、工程可打开性，运行 `doctor` |
| `PROJECT_LOAD_FAILED` | 解析阶段未预期异常 | 保留错误详情并检查 CLI/脚本版本 |
| `CLI_UNAVAILABLE` | 找不到 `lceda-pro` | 加入 PATH 或配置 `config/app.yaml` |
| `CLI_COMMAND_FAILED` | CLI 超时或返回业务失败 | 查看 `details.command` 和 `details.response` |

工程损坏和文件不存在是两条不同的错误路径：

```text
缺失路径              -> PROJECT_NOT_FOUND
入口 JSON 语法错误    -> PROJECT_INVALID (reason=invalid_json)
缺少 pcb/*.epcb2      -> PROJECT_INVALID (reason=missing_pcb_source)
source format 校验失败 -> PROJECT_INVALID (cause=PROJECT_VALIDATION_FAILED)
```

## 7. 使用方式

### 7.1 CLI

```powershell
cd <project_root>
$env:PYTHONPATH = "src"

# 输出完整 JSON 摘要并写入文件
python -m rf_fixture_agent --root . parse `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --output sample\out\gsm_harmonic_fixture_parsed.json

# 直接输出到 stdout（可重定向）
python -m rf_fixture_agent --root . parse `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3
```

`load` 是 `parse` 的别名；`--with-drc` 会额外执行 DRC 读取，`--no-format-validation`
仅用于已确认安全的离线排查。

在本机 `lceda-pro 4.1.128.eafc08c8` 上读取 GSM 谐波演示工程的实测摘要：

```json
{
  "layers": 260,
  "copper_layers": 2,
  "nets": 5,
  "components": 0,
  "pads": 10,
  "tracks": 5,
  "polylines": 1,
  "pours": 2,
  "vias": 0
}
```

演示工程使用独立焊盘图元构建工装测试点，因此 `components` 为 0；真实含器件的
工程会从 `pcb_PrimitiveComponent.getAll()` 读取位号、封装和坐标。

### 7.2 Python 示例

```powershell
python examples\load_example.py --output sample\out\gsm_harmonic_fixture_parsed.json
```

核心代码：

```python
from rf_fixture_agent.loader import LoadOptions, load_project

payload = load_project(
    r"sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3",
    options=LoadOptions(validate_format=True, include_drc=False),
)
print(payload["counts"])
print(payload["pads"][0]["x_mm"], payload["pads"][0]["y_mm"])
```

## 8. 测试

```powershell
$env:PYTHONPATH = "src"

# 单元测试：路径错误、损坏入口、单位转换、图层补全、格式校验兼容
python -X utf8 -m pytest tests\test_loader.py -q

# 真实 CLI 集成测试（需要本机 lceda-pro）
$env:RF_FIXTURE_AGENT_RUN_CLI_TESTS = "1"
python -X utf8 -m pytest tests\test_loader.py -q -k real_cli
```

真实集成测试会跳过写操作，只读取演示工程并断言 `pads`、`nets`、`pours` 和
`meta.cli_connected`。

## 9. 已知边界

- 加载器只负责读取与解析，不负责修改工程；改版安全门禁仍在
  `safety/` 与 `orchestrator.py` 中。
- 非 `R/L/P/C/A` 的 EasyEDA path 命令会保留原始数组，但不计算点集和包围盒。
- `.eprj3` 采用文件夹工程格式（入口 JSON + `pcb/`、`sch/` 等源文件）；单文件
  变体不在本模块目标范围内。

### 9.1 辅助输入校验

`loader/auxiliary.py` 提供 BOM CSV、点位 CSV 与 Gerber 目录的只读校验，可通过
`validate-inputs` 命令与 `parse` 生成的快照做交叉检查。点位坐标必须显式标注
`x_mm/y_mm` 或 `x_mil/y_mil`；网络不存在、点位越界会直接报错。详见
[input-contract.md](input-contract.md)。

## 10. 官方文档依据

- 嘉立创 EDA Pro 扩展 API 参考：<https://prodocs.lceda.cn/api/reference/pro-api.html>
- 命令行客户端说明（安装目录内也自带 `docs/easyeda-cli.md` 与 `docs/cli-for-ai.md`）：
  <https://prodocs.easyeda.com/en/api/guide/cli.html>
- V3 设计文件格式（明确 PCB 文档坐标/长度使用 `mil`）：
  <https://github.com/easyeda/easyeda-format-skill>
- `.eprj3` 文件夹工程格式：
  <https://github.com/easyeda/easyeda-eprj3-format>

本项目按本机 `lceda-pro 4.1.128.eafc08c8` 的 `doc`/API 类型定义核对上述字段；
若客户端升级后帮助输出不同，应以新版本 CLI 的 `--help` 与 `doc` 输出为准。
