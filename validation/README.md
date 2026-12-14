# 用截图复现牌桌识别和决策

本目录包含 7 张来自同一版中文客户端的实拍样本，含 6 张完整牌桌和 1 张计分盘特写。按下表逐项查看画面，或在 Windows 上直接运行回归程序。所有输入来自仓库，不用启动游戏，自动操作只发给内存中的 Qt 测试窗口。

## 从项目根目录运行

```powershell
python -m pip install -r src\requirements.txt
python -B -E validation\verify.py
python -B -E validation\verify.py --full
```

默认流程检查 [25 张图片的 SHA-256](sha256.json)、全桌头像区域的覆盖、PNG 元数据、参考特征、计分盘、4 张合成牌桌的三种编码，以及两个引擎在原分辨率下的结果。`--full` 还会测试缩放、重绘、遮挡、来牌历史、不同牌面的悬停、多步操作和合成的和牌场景。检查失败会返回非零状态。

## 逐帧调试

[inspect_frame.py](inspect_frame.py) 在项目根目录执行。下面三行分别检查识别、指定引擎的建议和标记绘制。只接受下表中的六个完整牌桌名称，特写由 `verify.py` 单独验证。

```powershell
python -B -E validation\inspect_frame.py chi --state-only
python -B -E validation\inspect_frame.py riichi --engine kobalab
python -B -E validation\inspect_frame.py chi --engine rules --render local\chi.png
```

`--state-only` 不启动引擎，输出 `state`。指定引擎时额外输出配置名和校验后的 `advice`。`--render` 在内存中合成推荐标记，按显式路径创建新的 PNG，不覆盖已有图片。离屏文字使用 Windows 的中文字体。若没有生成建议，请先核对输出数据及引擎状态。

## 实拍样本与预期结果

[机器可读用例](cases.json) 里的 `board` 选取可验证字段，`advice` 列出期望的动作。手牌与索引均按画面从左到右排列，索引从 0 开始。`dora` 表示指示牌，`doraNames` 表示对应的宝牌。

| 输入 | 核对内容 | 应有的提示或状态 |
|---|---|---|
| [吃四万](frames/chi.png) | 上家打四万，东场自风西 | 用位置 0、1 的二三万吃，随后打七索 |
| [计分盘特写](frames/wind-detail.png) | 東 2 局，庄家在下方 | 东场自风东。局部图不能触发打牌 |
| [两组副露](frames/meld-wait.png) | 暗手 7 张，四五六索和七万刻子 | 等候摸牌 |
| [北为宝牌](frames/north-dora.png) | 西指示北，手里一张北，对家打六索 | 跳过碰牌，持有 1 张宝牌 |
| [四张九筒](frames/decline-kan.png) | 杠按钮和跳过按钮同时出现 | 不杠，随后打最右的二索 |
| [立直选牌](frames/riichi.png) | 五万和二万均可听牌 | 立直打五万，听三索，保留三色同顺 |
| [来牌来源](frames/pass-2m.png) | 对家打二万，左、右牌河末张分别为一索、八万 | 跳过碰牌。亮框和有效历史同时缺失时暂不建议 |

完整牌桌保留 1920 × 1032 的布局。前 23 行为统一覆盖的标题栏，裁掉后客户区为 1920 × 1009。四家头像、昵称和称号已用实色覆盖。特写保留 341 × 239 的原始尺寸，使用独立的标定参数。原始全图、个人日志与本地环境未放入仓库。

在首版的隐私处理检查中，用两套引擎将 6 张原图和对应公开图分别缩放到 1920、1600、1440、1366、1280 和 960 像素宽。72 对建议和布局均一致。`meld-wait`、`decline-kan` 在 960 像素宽时，移除头像使两幅画面都少了「上家副露待核」这一条警告。截图集用于回归，无法据此估计所有皮肤和客户端的识别率。

## 复现路径

| 文件 | 用途 |
|---|---|
| [inspect_frame.py](inspect_frame.py) | 检查一张截图的识别、决策和提示，不启用控制器 |
| [data.py](data.py) | 读取本地 PNG，校验摘要、元数据和匿名化区域 |
| [features.py](features.py) | 由实拍样本、[参考按钮](reference) 在内存中重新提取操作、风位及和牌特征，并逐数组比对 |
| [replay.py](replay.py) | 读图、识别、策略、提示层重绘及再次识别。检查亮框缺失和跨帧超时 |
| [sequences.py](sequences.py) | 由实拍画面生成选吃组合、副露后舍牌、立直选牌及和牌等过渡帧。通过测试指针复核按下与抬起 |
| [局部图与合成材料](details) | 万子数字、三家牌河、风位、面板、四张合成手牌等固定输入与人工核对图 |
| [应用层测试](../src/tests) | 固定牌形、计分、规则、子进程协议、急停、窗口切换与点击计划 |

完整流程包含 96 次截图分析、240 帧多步行为检查、108 次 Qt 模拟点击、12 种合成和牌按钮场景、37 种牌的普通和变色抬牌，以及 936 次换牌拒绝检查。后续菜单和和牌按钮通过合成图验证，未向真实游戏发送鼠标事件。

实拍图也参与了部分特征提取，不能作为独立的模型评测集。额外的按钮参考来自 [majsoul_wrapper](https://github.com/747929791/majsoul_wrapper/tree/d1667d527c3f8c44b37654deec8de46dad9d7f1f/action/template)，见 [原始 MIT 许可](reference/LICENSE)。其余来源见 [授权说明](../THIRD_PARTY.md)。

## 添加案例

1. 原始截图先放进根目录的 `local/originals/`，该目录已被 Git 忽略。检查聊天、玩家名、头像、房间号、桌面和图片元数据，覆盖完成后再导出 RGB PNG。
2. 在 [frames](frames) 增加公开图片，在 [cases.json](cases.json) 填入独立核实过的字段。新尺寸或布局需要一起更新 [data.py](data.py) 的遮挡坐标和客户区处理。
3. 用 `Get-FileHash -Algorithm SHA256` 获取新文件的摘要，加入 [sha256.json](sha256.json)，路径相对于本目录并使用正斜杠，摘要使用小写。
4. 运行完整验证，检查暂存文件和 GitHub 上的预览。自动校验只覆盖现有布局，仍需人工看图。
