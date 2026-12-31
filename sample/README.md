# 示例工程

`gsm_harmonic_fixture/` 是用于演示和复现的 GSM 谐波测试工装板 `.eprj3` 工程。

它包含：

- `GSM_TX`、`PA_OUT`、`HARM_MEAS`、`VBAT`、`GND` 网络；
- J1/J2 端口与 TP1/TP2 测试点；
- 顶层/底层 GND 覆铜；
- 一段刻意设置的 RF 与大电流平行区域，用于演示风险命中。

该工程是比赛演示用例，不代表真实量产工装；真实生产板请提供实际 `.eprj3` 并由工程师复核结果。

## 四层 FCT 射频探针工装板

`fct_rf_probe_fixture_4l/` 是 `docs/sample-project-requirements.md` 定义的四层样例工程，用于验证：

- L1 微带以 L2 GND 为参考，PP 介质 0.20 mm、εr 4.2、铜厚 0.035 mm；
- L2/L3 以 `SIGNAL` 层 + 整层 `POUR` 表达 GND/VBAT 平面，确保外部 CLI 能读到真实覆铜图元；
- 8 mil RF 走线的一阶 50Ω 估算约 65Ω，目标线宽约 14 mil；
- 预埋风险：阻抗不匹配、L2/L1 参考地分割、TP1/TP2 探针净距不足、RF 探针缺少局部地、RF_TX/RF_HARM 谐波耦合；
- 组合自然语言改版：修正 RF_TX 线宽、新增 TP4、增加 `ISO_RF_TX_VBAT` 隔离地铜皮、平移 J1。

重新生成：

```powershell
$env:PYTHONPATH = "src"
python -m rf_fixture_agent --root . build-fct-demo --output sample --overwrite
python -m rf_fixture_agent --root . demo-fct
```

丝印 `SILK_RF_TX` 与禁布区 `KEEPOUT_RF` 仅用于演示“人工核验项”，固定规则引擎不会自动检测它们。
