# 用截图复现牌桌识别和决策

本目录包含 13 张完整牌桌、计分盘特写、供托与本场特写，以及点击特效和倒计时的局部截图。按下表逐项查看画面，或在 Windows 上直接运行回归程序。所有公开测试输入来自仓库，不用启动游戏，模拟操作只发给内存中的 Qt 测试窗口。

## 从项目根目录运行

```powershell
python -m pip install -r src\requirements.txt
python -B -E validation\verify.py
python -B -E validation\verify.py --full
```

默认流程检查 [34 张图片的 SHA-256](sha256.json)、全桌头像区域的覆盖、PNG 元数据、参考特征、计分盘、4 张合成牌桌的三种编码，以及两个引擎在原分辨率下的结果。`--full` 还会测试缩放、重绘、遮挡、来牌历史、不同牌面的悬停、多步操作和合成的和牌场景。检查失败会返回非零状态。

## 逐帧调试

[inspect_frame.py](inspect_frame.py) 在项目根目录执行。下面的命令分别检查牌局识别、指定引擎、推荐标记、检测网格和首巡流局。程序接受下表中的十三个完整牌桌名称，特写由 `verify.py` 单独验证。

```powershell
python -B -E validation\inspect_frame.py pon-green --engine rules
python -B -E validation\inspect_frame.py chi --state-only
python -B -E validation\inspect_frame.py riichi --engine kobalab
python -B -E validation\inspect_frame.py chi --engine rules --render local\chi.png
python -B -E validation\inspect_frame.py dim-4p --state-only --grid local\dim-grid.png
python -B -E validation\inspect_frame.py nine-terminals --engine rules --render local\nine.png
```

`--state-only` 不启动引擎，输出 `state`。指定引擎时额外输出配置名和校验后的 `advice`。`--render` 在内存中合成推荐标记。`--grid` 为手牌加绿色框，牌河加蓝色框，副露正面加紫色框，已确认的来牌加金色框。图例中牌河按自家、下家、对家、上家排列。两种导出都要求新的 PNG 路径，不覆盖已有图片。离屏中文使用 Windows 字体，网格文字需要微软雅黑。

## 实拍样本与预期结果

[机器可读用例](cases.json) 里的 `board` 选取可验证字段，`advice` 列出期望的动作。手牌与索引均按画面从左到右排列，索引从 0 开始。`dora` 表示指示牌，`doraNames` 表示对应的宝牌。

| 输入 | 核对内容 | 应有的提示或状态 |
|---|---|---|
| [吃四万](frames/chi.png) | 上家打四万，东场自风西 | 用位置 0、1 的二三万吃，随后打七索 |
| [计分盘特写](frames/wind-detail.png) | 東 2 局，庄家在下方 | 东二局，自风东，余 64，四家为 27500、24600、24600、23300。局部图不能触发打牌 |
| [棒数特写](details/sticks-one.png) | 左红右黑 | 供托 0，本场 1。仅用于读数测试 |
| [两组副露](frames/meld-wait.png) | 暗手 7 张，四五六索和七万刻子 | 等候摸牌 |
| [北为宝牌](frames/north-dora.png) | 西指示北，手里一张北，对家打六索 | 跳过碰牌，持有 1 张宝牌 |
| [四张九筒](frames/decline-kan.png) | 杠按钮和跳过按钮同时出现 | 不杠，随后打最右的二索 |
| [立直选牌](frames/riichi.png) | 五万和二万均可听牌 | 立直打五万，听三索，保留三色同顺 |
| [来牌来源](frames/pass-2m.png) | 对家打二万，左、右牌河末张分别为一索、八万 | 跳过碰牌。亮框和有效历史同时缺失时暂不建议 |
| [白板加杠](frames/right-added-kan.png) | 右侧四张白板，左侧二万被鼠标悬停染蓝 | 下家 `5555z`，上家牌河保留二万，等待摸牌 |
| [下家吃牌](frames/right-chi.png) | 右上三张手牌横竖混排 | 下家 `456m`，等待摸牌 |
| [暗框四筒](frames/dim-4p.png) | 上家四筒外沿只剩淡色光，右侧另有四五六万和八万刻子 | 来牌是上家四筒，建议跳过 |
| [亮框八索](frames/bright-8s.png) | 上家八索外沿明显发亮 | 来牌是上家八索，建议跳过 |
| [下家打东](frames/right-east.png) | 右侧东与白板共用部分光带，左侧有索子图案 | 确认下家打东，跳过碰牌，听二索、五索，共 6 张未见 |
| [碰发后的七万](frames/pon-green.png) | 东二局，自风北，余 34 张。自家碰发，对家碰白，上家碰八筒 | 最左侧打七万，听二索、五索，共 8 张未见 |
| [点击特效和倒计时](details/click-effect.png) | 粉色樱花和白色数字 5 | 不产生荣和或组合菜单。换成一张真正的牌面时暂停 |
| [九种九牌](frames/nine-terminals.png) | 首巡 14 张暗手，左上九筒指示一筒，手里的一筒有斜向反光 | 9 种幺九无对，国士 4 向听，缺一索、九索、东、西。建议流局，零个手牌索引 |

![四张新增样本的局部和检测框](../docs/grid.png)

![下家打东的原画面局部与推荐跳过的标记](../docs/right-east.png)

完整牌桌保留 1920 × 1032 的布局。前 23 行为统一覆盖的标题栏，裁掉后客户区为 1920 × 1009。四家头像、昵称和称号已用实色覆盖。计分盘保留 341 × 239 的原始尺寸，棒数特写为 657 × 369，使用独立的标定参数。原始全图、个人日志与本地环境未放入仓库。

在首版的隐私处理检查中，用两套引擎将 6 张原图和对应公开图分别缩放到 1920、1600、1440、1366、1280 和 960 像素宽。72 对建议和布局均一致。`meld-wait`、`decline-kan` 在 960 像素宽时，移除头像使两幅画面都少了「上家副露待核」这一条警告。截图集用于回归，无法据此估计所有皮肤和客户端的识别率。

后续新增的六张样本在发布前另做了原图与脱敏图对照，覆盖两套引擎、10 种宽度（800 至 2560 像素），共 120 组。每组原图与脱敏图的牌局、布局、状态和建议一致。低分辨率仍可能读错其他弃牌或触发牌河待核，建议采用 1280 像素以上的窗口宽度。

## 计分盘、逐巡记牌与 JianYangAI

![供托和本场的独立特写，牌河起点与末张](../docs/readings.png)

[readings.py](readings.py) 核对 13 张牌桌的十种宽度，每种都覆盖带标题栏和纯客户区，共 260 组。人工标注包括局号、四家点数、余牌、供托和本场。另测遮挡、点数与供托不符、20 组棒数合成样本和 16 组旋转点数。实拍棒数仅有 0、1，数字特征部分来自同一批截图，回归结果不代表陌生牌桌的识别概率。

[test_history.py](../src/tests/test_history.py) 使用连续的结构化牌局核对顺序、重复帧、不同庄家、手牌变化、立直、鸣牌、杠和跨局重置。`dim-4p` 中能看见 57 张弃牌，下家有两组副露，初次读图只能确定各家顺序。`meld-wait` 的手部动画遮挡牌河，无法与余牌数对上，本帧不写历史。

安装[可选模型](../README.md#安装和使用-jianyangai)后执行下列命令。`--full` 还会运行 [jianyang.py](jianyang.py)，未安装时明确输出跳过原因。

```powershell
python -B -E validation\inspect_frame.py dim-4p --engine jianyang
python -B -E validation\inspect_frame.py decline-kan --engine jianyang
python -B -E validation\verify.py --full
```

该项单独核对 13 张全桌输入与各自标记重绘后的 26 次结果，与 1920、1280、960 像素宽下 126 帧、51 次模拟点击。三种策略完整运行共 218 次截图分析、750 帧多步回放、315 次离屏点击。四筒样本预期 JianYangAI 建议过，立直样本预期立直打五万，九筒样本预期暗杠，九种九牌样本预期明确交规则选择流局。测试只检查实际执行路径和输出一致性。

## 开局与多按钮回放

![上方为实拍九种九牌，下方为合成的国士一向听](../docs/nine-terminals.png)

`openings()` 保留首巡按钮、风位和指示牌。原图验证点击一次流局，另两组替换手牌，分别验证跳过后打三索做国士、打九索做七对子。[开局测试](../src/tests/opening.test.js) 还对照独立的 `xiangting_guoshi`，覆盖每个包含 9 至 13 种幺九的集合及其有对、无对两个版本，共 2,186 组。三种配置在九种九牌与国士路线上共用决策，不能将它们意见一致当作独立策略评估。

![实拍来牌与合成双排按钮，分别选上排吃和下排荣和](../docs/action-rows.png)

`menus()` 复用实拍上家四万、已审核的动作字形和附带许可的和牌参考图。测试三、四、五个按钮，分别核对跳过、上排吃、上排碰、下排荣和的实际落点。额外遮住、调暗、模糊或部分遮住「过」时，应暂停判断，不能只读下排。三个网络截图仅在本地核对菜单布局，不随仓库或压缩包分发，公开测试无需下载。三人桌的「拔北」不在动作词表中。

## 复现路径

| 文件 | 用途 |
|---|---|
| [inspect_frame.py](inspect_frame.py) | 检查一张截图的识别、决策和提示，不启用控制器 |
| [data.py](data.py) | 读取本地 PNG，校验摘要、元数据和匿名化区域 |
| [features.py](features.py) | 由实拍样本、[参考按钮](reference) 在内存中重新提取操作、风位、计分盘数字、棒数及和牌特征，并逐数组比对 |
| [replay.py](replay.py) | 读图、识别、策略、提示层重绘及再次识别。检查亮框缺失和跨帧超时 |
| [sequences.py](sequences.py) | 由实拍画面生成选吃组合、副露后舍牌、立直选牌、九种九牌、双排操作和和牌等过渡帧。通过测试指针复核按下与抬起 |
| [局部图与合成材料](details) | 万子数字、三家牌河、风位、面板、四张合成手牌等固定输入与人工核对图 |
| [应用层测试](../src/tests) | 固定牌形、计分、规则、子进程协议、急停、窗口切换与点击计划 |

[碰发回放](sequences.py)的第一帧来自脱敏实拍。顶栏保留旧版的「等待落点可用」，供复现原问题。后续固定桌面背景，合成移除七万后的十张暗手，再依次加上一筒、九筒和一万。每次悬停都叠加合成的二索、五索听牌窗。检查首张和后三巡的落点、按下与释放次数，并核对十张暗手期间没有输入。另用[状态机测试](../src/tests/test_after_pon.py)模拟碰牌前的操作、连续摸到同名牌和弃牌被鸣走后的摸牌历史。

基础两种策略完整回归包含 192 次截图分析、120 次多尺寸手牌与副露核对和 948 像素专项核对、624 帧多步行为检查、264 次 Qt 模拟点击、12 种合成和牌按钮场景和 36 个不完整菜单。另测 26 个一筒反光位置、108 次一筒换牌拒绝、37 种牌的普通和变色抬牌，以及 936 次抬牌时的换牌拒绝。后续菜单和和牌按钮通过合成图验证，未向真实游戏发送鼠标事件。

下家打东的样本还会单独移除三角形和两边的光带。证据不足又没有历史时不建议操作。完整图片要在 10 种宽度下读出相同的四家牌河。用 `python -B -E validation\inspect_frame.py right-east --engine rules --grid local\east-grid.png --render local\east.png` 可以同时导出检测框与建议图。

[回放程序](replay.py) 会额外抹去四筒和八索的绿色亮框，分别验证同一次响应中短暂熄灭时保留来牌、没有历史时停止建议。对家二万样本另测超时失效。[应用测试](../src/tests/test_grid.py) 还会模拟多张发光、纯绿背景、牌内绿色印刷、遮挡空格与赤五反光。

实拍图也参与了部分特征提取，不能作为独立的模型评测集。额外的按钮参考来自 [majsoul_wrapper](https://github.com/747929791/majsoul_wrapper/tree/d1667d527c3f8c44b37654deec8de46dad9d7f1f/action/template)，见 [原始 MIT 许可](reference/LICENSE)。其余来源见 [授权说明](../THIRD_PARTY.md)。

## 添加案例

1. 原始截图先放进根目录的 `local/originals/`，该目录已被 Git 忽略。检查聊天、玩家名、头像、房间号、桌面和图片元数据，覆盖完成后再导出 RGB PNG。
2. 在 [frames](frames) 增加公开图片，在 [cases.json](cases.json) 填入独立核实过的字段。新尺寸或布局需要一起更新 [data.py](data.py) 的遮挡坐标和客户区处理。
3. 用 `Get-FileHash -Algorithm SHA256` 获取新文件的摘要，加入 [sha256.json](sha256.json)，路径相对于本目录并使用正斜杠，摘要使用小写。
4. 运行完整验证，检查暂存文件和 GitHub 上的预览。自动校验只覆盖现有布局，仍需人工看图。
