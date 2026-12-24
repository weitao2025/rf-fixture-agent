# CLI 可行性实测记录

日期：2026-12-22

## 1. 环境

- 可执行文件：`D:\APP\lceda-pro\lceda-pro.exe`
- 版本：`4.1.128.eafc08c8`
- 桥接状态：`connected: true`
- 版本匹配：`versionMatch: true`
- 当前模式：`ONLINE`
- 本机工程：功能验证时未发现现成 `.eprj3` 样板

## 2. 官方示例

从公开仓库获取 `easyeda/eprj3-format` 的 `example/eprj3-example` 工程。

工程入口：

```text
eprj3-example/eprj3-example.eprj3
```

工程内包含：

- `sch/Schematic1/*.esch2`
- `pcb/PCB1.epcb2`
- `panel/Panel1.epan2`

## 3. 格式校验

对官方示例 PCB 执行：

```text
lceda-pro format validate --file pcb/PCB1.epcb2 --max-problems 20
```

结果：

- 文件共 565 条记录，包含 SYMBOL、FOOTPRINT、DEVICE、PCB 多个 DOCHEAD；
- 严格模式报告 5 个 `SCHEMA_REQUIRED` 错误和 2 条信息；
- 原因是官方示例使用较早版本字段，属于历史兼容数据；
- 说明实现时需要支持 `--lenient` 模式，并区分“历史兼容警告”和真实结构损坏。

## 4. 打开工程

```text
lceda-pro open --path <...>/eprj3-example.eprj3 --headless true
```

返回：

```json
{
  "ok": true,
  "value": {
    "sessionId": "0405908c-1a32-42b3-92e5-efd9157bd152",
    "headless": true
  }
}
```

工程树读取结果：

- 工程名：`eprj3-example`
- PCB：`PCB1`，UUID `31fcc6617aca97ff`

## 5. 真实图元读取

执行一次 JS 会话读取，结果：

| 对象 | 数量 |
| --- | ---: |
| 图层 | 260 |
| 网络 | 2 |
| 器件 | 12 |
| 焊盘 | 25 |
| 直线走线 | 2 |
| 圆弧走线 | 0 |
| 覆铜边框 | 2 |
| 折线 | 1 |

真实样例：

```json
{
  "component": {
    "designator": "C1",
    "x": 288.8892,
    "y": 267.7908,
    "rotation": 90
  },
  "pad": {
    "number": "1",
    "net": "GND",
    "layer": 12,
    "x": 499.2,
    "y": 348.6
  },
  "line": {
    "net": "GND",
    "layer": 1,
    "start": [288.8893, 348.6491],
    "end": [499.2387, 348.6491],
    "width": 10
  },
  "pour": {
    "net": "GND",
    "layer": 1,
    "name": "POUR1",
    "priority": 0
  }
}
```

## 6. 叠层读取

`pcb_Layer.getStackup()` 返回真实叠层，示例摘要：

- 顶层铜：1.379 mil
- FR4 介质：59.449 mil，介电常数 4.5
- 底层铜：1.378 mil
- 总厚度：62.994 mil

这些字段可直接用于射频规则中的介质波长估算。

## 7. DRC 调用

`pcb_Drc.checkDetailed({ includeGroups: true })` 正常返回：

```json
{
  "state": "failed",
  "totalCount": 15,
  "failedItems": 0
}
```

说明 DRC 可用于改版后的回归门禁，但基线工程本身可能存在违规，不能把“绝对通过”作为唯一条件，应比较修改前后新增违规。

## 8. 对架构的影响

1. 采用 `open --headless true` 作为批处理会话模式；
2. 所有 JS 提取代码通过 `--code-file` 传入，避免 Windows 命令行长限制；
3. `format validate` 需要支持严格和宽松两种模式；
4. 正式流程必须重新打开保存后的工程再读取，不能只依赖编辑会话内存；
5. DRC 门禁采用“新增违规”而不是“总违规为零”；
6. 官方示例可作为 CLI 适配器集成测试样本，但不能作为射频演示结果。
