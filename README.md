# 听风日麻 · majsoul_assit

面向 Windows 上 Steam 版雀魂中文四人牌桌的本地日麻学习助手。它读取前台游戏画面，在桌面上标出建议操作，并显示进张、宝牌、牌型与风险提示。

[下载 Windows 版](https://github.com/ZhangsCode/majsoul_assit/releases/latest)　·　[使用说明](使用说明.md)　·　[开发文档](开发文档.md)　·　[截图与回归测试](validation/README.md)　·　[更新记录](CHANGELOG.md)

![立直建议示例，打五万听三索，保留三色同顺](立直提示示例.png)

**默认仅显示建议。** 可选的「自动打牌」会移动真实鼠标，启用后按 **F8** 或切出游戏即可接管。请遵守平台规则，仅在允许的环境中使用。自动化操作有误点、超时和账号风险。本项目与雀魂运营方无隶属关系。

## 快速开始

需要 Windows x64、Python 3.10 或更高版本和 Node.js 22 或更高版本。推荐使用 Python 3.12，并安装 Windows 中文 OCR 语言包。可从 [Releases](https://github.com/ZhangsCode/majsoul_assit/releases) 下载压缩包并解压，或在 PowerShell 中克隆本项目。

```powershell
git clone https://github.com/ZhangsCode/majsoul_assit.git
Set-Location .\majsoul_assit
```

在项目根目录创建独立环境并运行。下面的命令无需激活虚拟环境。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\RiichiLab\requirements.txt
.\.venv\Scripts\python.exe -B -E .\RiichiLab\overlay.py --version
.\.venv\Scripts\python.exe -B -E .\RiichiLab\overlay.py
```

以后可双击 [启动雀魂置顶提示.cmd](启动雀魂置顶提示.cmd)。切回游戏时保持牌桌完整可见。程序默认每秒采样一次，不读取游戏内存、拦截通信或保存对局截图。缺少中文 OCR 时会尝试字形和模板匹配。

## 从画面到建议

| 模块 | 入口 | 负责的工作 |
|---|---|---|
| 识别 | [TableReader](RiichiLab/recognition/reader.py) | 定位手牌、牌河、副露、指示牌、风位和操作按钮 |
| 决策 | [JsonEngine](RiichiLab/decision/engine.py) | 按 JSON Lines v1 协议调用引擎，返回动作、牌序与理由 |
| 提示 | [Panel](RiichiLab/presentation/panel.py) · [Markers](RiichiLab/presentation/markers.py) | 展示理由，在动作和牌面上画穿透鼠标的标记 |
| 可选执行 | [Planner](RiichiLab/execution/planner.py) · [Autoplay](RiichiLab/desktop/autoplay.py) | 检查两帧一致性、前台状态与落点，分步处理鸣牌、杠和立直 |

[共享接口](RiichiLab/core/contracts.py) 将牌局信息与屏幕坐标分开。默认使用「听风规则」，也可用 `--engine kobalab` 临时切换普通门清舍牌的评估引擎。增加本地模型可参考 [引擎配置](RiichiLab/engines.json) 和 [最小适配器](RiichiLab/examples/adapter.py)。截图无法提供完整对局历史，策略不保证全局最优。

## 不开游戏也能验证

在已安装依赖的环境下，从项目根目录运行。若已使用上面的虚拟环境，将 `python` 换成 `.\.venv\Scripts\python.exe`。

```powershell
python -B -E RiichiLab\verify.py
python -B -E validation\verify.py
python -B -E validation\verify.py --full
```

第一条运行单元测试和策略测试。第二条检查素材完整性、按钮与风位特征、合成牌桌，以及两套引擎对真实截图的判断。第三条增加多分辨率、遮挡、跨帧和模拟点击检查。测试不对游戏发送输入。

| 在画面里核对 | 可复现的输入与输出 |
|---|---|
| 上家打四万时，为什么建议吃后打七索 | [原尺寸脱敏牌桌](validation/frames/chi.png) · [提示图](吃牌提示示例.png) |
| 对家二万如何识别，什么时候放弃碰牌 | [来牌识别](来牌识别示例.png) · [牌河校正](三家牌河校正对比.png) |
| 西指示北、手握四张九筒时如何决策 | [碰杠示例](碰杠提示示例.png) · [期望字段](validation/cases.json) |

首版的完整样本与已知限制见 [验证说明](validation/README.md)。版本号保存在 [VERSION](RiichiLab/VERSION)。`python -B -E RiichiLab\tools\package.py` 会在测试通过后生成并逐项核对 Windows 压缩包。

## 许可证

原创代码和文档以 [MIT](LICENSE) 开源。识别模板、按钮参考、计分库和 PyQt5 等依赖保留各自的许可条件。对局截图中的第三方内容归相关权利人所有，详见 [授权与来源](THIRD_PARTY.md)。
