# majsoul_assit

**majsoul_assit 是一款面向雀魂麻将（Mahjong Soul）的模块化游戏助手。** 它从游戏画面识别牌局，由本地引擎给出决策，再将建议标到牌桌上。按需启用控制模块后，助手可用鼠标完成打牌。**识别、决策、提示、控制四个模块都可以单独替换。**

内置实现只通过前台可见画面和 Windows 标准鼠标输入与游戏交互。无需登录助手、配置代理或接入游戏私有接口，不读取游戏内存，不拦截网络通信，不向客户端注入代码。

[下载 Windows 版](https://github.com/ZhangsCode/majsoul_assit/releases/latest)　·　[软件架构](#软件架构)　·　[安装与启动](#安装与启动)　·　[替换决策引擎](#替换决策引擎)　·　[开发指南](开发文档.md)　·　[验证集](validation/README.md)　·　[更新记录](CHANGELOG.md)

![实拍回放。上家打四万时，金色箭头指向吃牌按钮和手里的二万、三万，建议吃后打七索](吃牌提示示例.png)

上图取自 [一张真实牌桌截图](validation/frames/chi.png)。上家打出四万，手里有二、三、五、五、六、七万，可以组成多种顺子。默认日麻规则建议用二万、三万吃，随后打七索。这样可以留下五五六七万、四筒刻子和二三四索，听五万、八万，两种牌共 6 张未见。下面用这一帧说明四个模块如何协作。

> **默认仅提示。按 F8 开启自动打牌，再按 F8 关闭。** 开启后会移动真实鼠标。切出游戏只暂停输入，回到牌桌后自动继续。当前主要适配 Windows 上 Steam 版中文四人桌。画面识别和自动操作可能违反平台规则，请仅在允许的环境中使用。

**v0.6.0 开始，F8 同时控制自动打牌、结算和再来一场。** 想在本场结束时停下，请在续局确认前按 F8 切回仅提示。[查看各页落点](#终局与再来一场)

**v0.5.3** 修正侧面牌河的灰边干扰。在[上家六索的截图](validation/frames/left-six.png)中，第 7 张是六索，第 11 张是二索，修正后为 1 向听、5 种 15 张。若只有一张弃牌需要确认，顶栏会指出它在牌河中的位置。

**v0.5.2** 增加「短录像去反光」，修复对家连续吃牌时的万子误读，以及两张宝牌反光导致的建议切换和落点失效。[双宝牌案例](validation/frames/double-dora.png)中，JianYangAI 选择中，日麻规则选择三万。助手按所选引擎复核牌面，顶栏会标明实际决策来源。

**v0.5.1** 修复碰牌后舍牌反复抬起和后续摸切卡住的问题。[碰发的实拍样本](validation/frames/pon-green.png)中，助手会重新定位最左边的七万。后续每次摸牌都重新核对目标和牌面。

在助手面板的「决策引擎」里切换日麻规则、Kobalab 牌效或 [JianYangAI](#安装和使用-jianyangai)。计分盘显示当前局号、风位、余牌、四家点数、供托和本场。把鼠标停在「逐巡记录」或「分家记录」上，可以核对本局已经看见的弃牌。

![选择 JianYangAI 后的实拍回放。东四局余十三张，上家打四筒，面板显示建议跳过和三家的候选待牌](界面预览.png)

## 软件架构

![识别模块把牌局送入决策引擎，屏幕坐标留在本地。校验后的建议分别交给提示和可选的控制模块](docs/architecture.png)

[桌面入口](src/overlay.py) 负责组装模块，[Session](src/desktop/session.py) 管理前台窗口、采样和结果时效，[Pipeline](src/core/pipeline.py) 执行一次识别与决策。接口集中在 [core/contracts.py](src/core/contracts.py)。

| 模块 | 接口与当前实现 | 输入和输出 | 替换时需要保留的约定 |
|---|---|---|---|
| 识别 | `Recognizer` · [TableReader](src/recognition/reader.py) | 一帧图像 → `Observation` | 手牌与位置逐张对齐，风位不明时保留空值 |
| 决策 | `DecisionEngine` · [JsonEngine](src/decision/engine.py) | `Board` → 动作、牌序、理由 | 只按牌局决策，索引保持屏幕顺序 |
| 提示 | `Presenter` · [Panel](src/presentation/panel.py) 和 [Markers](src/presentation/markers.py) | 窗口区域和 `Analysis` → 面板、箭头 | 切出或结果过期时清除旧标记 |
| 控制 | `Controller` · [Autoplay](src/desktop/autoplay.py) | 已校验的建议、位置和新画面 → 逐步操作 | 明确启用，支持急停，先核对上一步是否生效 |

一次识别会生成两份用途不同的数据。`Board` 记录手牌、牌河、计分盘、指示牌和本局可确认的事件，`Layout` 保存本帧的牌框、按钮位置、可选状态和组合菜单。发送给外部引擎的请求中只含 `Board` 的协议字段。引擎不能用回复中的坐标指定鼠标落点。

更换引擎只需配置本地程序和协议适配器。更换识别、提示或控制的实现，需要在 Python 入口重新组装对应对象。只需要推荐时可省略控制器，`Session` 的 `player` 参数默认为空。

## 安装与启动

| 环境 | 要求 |
|---|---|
| 操作系统 | Windows x64，建议把完整游戏窗口放在同一台显示器内 |
| Python | 3.10 及以上，推荐 3.12。依赖见 [requirements.txt](src/requirements.txt) |
| Node.js | 22 及以上。用于规则、Kobalab 牌效和建议复核。JianYangAI 在本地 Python 子进程中推理 |
| 文字识别 | 建议安装 Windows 中文 OCR 和微软雅黑。中文 OCR 不可用时会尝试字形与模板匹配 |

从 [Releases](https://github.com/ZhangsCode/majsoul_assit/releases/latest) 下载以 `-windows.zip` 结尾的发行包和同名的 `.sha256` 校验文件。发行包包含源码、启动脚本和离线验证集，Python、Node.js 和 Python 依赖需另行安装。以 v0.5.3 为例，解压前可用 `Get-FileHash -Algorithm SHA256 -LiteralPath .\majsoul_assit-v0.5.3-windows.zip` 核对校验文件中的摘要。

完整解压后，在包含 `README.md` 的项目根目录打开 PowerShell。若选择用 Git 获取源码，先运行以下两行。

```powershell
git clone https://github.com/ZhangsCode/majsoul_assit.git
Set-Location .\majsoul_assit
```

创建独立环境，检查版本，先用仓库内的截图试运行。

```powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r .\src\requirements.txt
node --version
& $py -B -E .\src\overlay.py --version
& $py -B -E .\validation\inspect_frame.py chi --engine rules
```

输出中应包含 `"action": "吃"`、`"indices": [0, 1]` 和 `"followTile": "7s"`。启动桌面助手时运行下一行，或双击 [启动雀魂置顶提示.cmd](启动雀魂置顶提示.cmd)。下文的 `$py` 沿用上面的 PowerShell 变量。

```powershell
& $py -B -E .\src\overlay.py
```

## 识别牌桌

![实拍牌桌上的五个识别区。左上为宝牌指示牌，中央为计分盘与来牌，右下为操作区，底部为手牌](docs/board.png)

图中彩框是说明标注。实际采样只取前台游戏窗口的可见客户区，排除标题栏。截图以 BGR 像素数组交给识别模块。程序核对窗口标题、进程名和客户区位置，切出、最小化或暂停时停止采集。正常运行期间不会把牌桌画面写入磁盘。

**短录像去反光** 在「牌桌提示」中默认开启。宝牌同步闪光时，助手会从最近一秒的画面里挑出反光较少的一帧。逐张确认位置和笔画后，只用它补清受光带影响的牌。来牌光圈、按钮、点数和点击位置仍取自最新画面。刚切回牌桌或录像里没有清晰帧时，直接识别当前画面。

[短录像缓存](src/desktop/clip.py)以约 125 毫秒为间隔补充采样，最多保留 8 帧，缓存上限 48 MiB。窗口尺寸越大，能同时保留的帧数越少。暂停、切出、改变窗口或关闭选项时清空。关闭后保留单帧反光识别。

| 关注点 | 如何读取 | 对决策的影响 |
|---|---|---|
| 手牌和副露 | [轮廓与模板匹配](src/recognition/tiles.py) 区分 34 种普通牌和 3 种赤五。[副露识别](src/recognition/melds.py) 处理横牌、暗杠牌背和加杠叠牌 | 暗手张数加三倍副露组数应为 13 或 14。自家副露不可靠时暂停决策 |
| 场风与自风 | [计分盘识别](src/recognition/winds.py) 先定位「局」字，再结合庄家标记与四角字形判断 | 每帧重新读取。风位未知时显示问号，控制模块等待 |
| 局号、余牌和点数 | [计分盘数字](src/recognition/scoreboard.py) 分别识别中央青色数字和四周金色数字 | 复核立直所需的 1,000 点和至少 4 张余牌。JianYangAI 还会使用牌局阶段和顺位 |
| 供托、本场 | 先找两根棒，再读各自乘号后的数字 | 每根红棒计 1,000 点。黑棒显示本场数，单独传给策略 |
| 弃牌历史 | [逐帧记牌](src/recognition/history.py) 按本局的牌河变化记录新增弃牌、可确认的摸牌和鸣牌 | 被吃碰的牌保留原弃牌记录，进入副露后不再重复增加可见张数 |
| 宝牌 | [左上角取样](src/recognition/table.py) 读取翻开的指示牌，由引擎换算实际宝牌 | 本例二索指示三索。西指示北，北指示东。赤五另计 |
| 操作区 | [按钮网格](src/recognition/menu.py) 逐格测量两排按钮，[本地 OCR](src/recognition/actions.py) 补查独立按钮，[组合识别](src/recognition/choices.py) 读取第二层选牌 | 按钮位置和图像都通过复核后才点击。支持四人桌的九种九牌，不处理三人桌拔北 |
| 来牌与来源 | [来牌跟踪](src/recognition/tracking.py) 优先检查亮框，必要时比较连续牌河变化 | 无法确认谁打了哪张牌时，暂停相关鸣牌建议 |

### 一张截图能还原多少信息

![三张不同实拍的中央计分盘、左上角供托和本场、两侧牌河的起点与末张](docs/readings.png)

- [中央特写](validation/frames/wind-detail.png) 显示东二局，自风东，余 64 张。自家 27,500 点，下家 24,600 点，对家 24,600 点，上家 23,300 点。计分盘特写可单独验证读数，不能触发操作。
- [左上角特写](validation/details/sticks-one.png) 显示 0 供托、1 本场。标准四人桌上，四家点数之和加上供托点数应为 100,000。立直支付动画尚未结束时，读数可能暂时对不上，此时点数留空。
- [东四局](validation/frames/dim-4p.png) 剩 13 张。上家弃牌以一万开始，末张是亮框四筒。下家弃牌以一索开始。画面里共有 57 张弃牌，下家已吃四五六万、碰八万。单帧能还原每家自己的顺序，无法确定此前两次鸣牌发生在哪一巡。

从开局开始观察时，程序会对照庄家、牌河张数和余牌变化。顺序明确就显示「逐巡记录」。漏帧或中途接入导致各家先后不确定时，显示「分家记录」。手部动画造成多张缺牌时，暂缓更新，等待下一张清晰画面。未判断摸切或手切，协议传 `tsumogiri: null`。记录只在本机内存中保存，换局时重建。

### 侧家和对家的牌怎样转正

牌河中的牌存在旋转和透视变形。识别器根据牌桌位置估算倾斜，对局部四边形做近似透视校正，再按座位旋转并匹配模板。远端万子会额外核对上半部数字。下图展示 [同一帧](validation/frames/pass-2m.png) 的三个取样区域。

![对家牌面旋转 180 度后读为二万，左侧上家逆时针旋转 90 度读为一索，右侧下家顺时针旋转 90 度读为八万](三家牌河校正对比.png)

### 亮框闪烁时，怎样知道谁刚出了牌

![四张实拍局部。暗框指向上家四筒，亮框指向上家八索。右侧两组副露分别识别出四张白板和四五六万。底部展示四筒案例的逐张手牌框](docs/grid.png)

图中两张来牌来自不同牌局。左边的 [四筒](validation/frames/dim-4p.png) 只剩淡青色的左边和底边，右边的 [八索](validation/frames/bright-8s.png) 正好处于明亮阶段。两局都可以吃，内置引擎都建议跳过，因为开门后还没有把握做出役。这个判断只适用于图中的手牌。

1. [网格定位](src/recognition/grid.py) 按手牌间距和桌面透视估计各格位置，用实际牌纸和图案核对。沿两侧桌边拆开粘连副露，避开头像。鼠标悬停使同种弃牌变蓝时，再复核一次牌面。
2. [来牌跟踪](src/recognition/tracking.py) 检查牌的外沿，要求多条边有亮框特征，且目标为相应牌河的末张。再核对手牌与可用按钮，例如「吃」只能来自上家。
3. 亮框完全变暗时，程序可以对照连续画面中的新增弃牌。同一响应窗口内，最近一次可靠判断最多沿用 1.45 秒。证据冲突、手牌或按钮变化时放弃旧判断。仅提示模式遇到未确认的响应时，约 190 毫秒后补读，尽量避开反复采到暗帧。

初次看到的画面完全没有亮框，且缺少可核对的牌河变化时，助手会显示「没看清谁刚出了牌」，不自动吃、碰、杠或跳过。

### 从一张图查看结构化结果

```powershell
& $py -B -E .\validation\inspect_frame.py chi --state-only
& $py -B -E .\validation\inspect_frame.py chi --engine rules --render .\local\chi.png
& $py -B -E .\validation\inspect_frame.py dim-4p --state-only --grid .\local\dim-grid.png
```

第一行只运行识别。第二行还运行引擎，使用与桌面相同的绘制代码导出标记图。第三行绘制手牌、四家牌河、可见副露和已确认来牌的检测框，便于排查漏牌。已有同名文件时需换一个文件名。三个命令均离线运行，可选样本见 [验证集](validation/README.md)。

## 决策与提示

默认引擎比较向听数、有效进张、振听、役种、宝牌和对手立直风险。进张张数从可见信息估算，未见牌可能位于他家手中或王牌中。规则无法还原所有牌局事件，也不保证整场最优。

### 九种九牌时，流局还是做国士无双

![实拍中有九种幺九、没有对子，建议流局。合成例子有十一种和一对白板，建议跳过并打三索](docs/nine-terminals.png)

只有四人桌开局实际出现「流局」和「跳过」，手牌和牌河也符合首巡条件，助手才会给出九种九牌建议。九种指的是**不同**的幺九牌。万、筒、索的 1 和 9 加上七种字牌，一共 13 种。国士无双需要每种至少一张，其中一种再多一张作对子。

| 牌例 | 三种牌形的向听数 | 提示和操作 |
|---|---|---|
| [实拍开局](validation/frames/nine-terminals.png) · 9 种，无对 | 国士 4，七对子 6，普通型 6 | **流局**。还缺一索、九索、东、西和一个对子。九筒指示一筒，手里有一张宝牌 |
| 合成 · 11 种，白板成对 | 国士 1，七对子 5，普通型 6 | **跳过，打三索**。缺发和中，摸到其中一种就能听另一种。按本帧可见信息，两种共 8 张未见 |
| 合成 · 9 种，已有五对 | 国士 3，七对子 1，普通型 3 | **跳过，打九索**。按七对子保留五对 |

[开局判断](src/decision/rules/opening.js) 和 [舍牌策略](src/decision/rules/policy.js) 先比较三种牌形。默认在最佳牌形达到 **2 向听或更近** 且还有未见进张时继续，否则建议流局。若国士缺少的某一种牌已经四张可见，就排除这条路线再算。这个阈值是教学用的经验规则，尚未计算点差、顺位和连庄价值。

自动模式下，「流局」只点一次，然后等下一局。「跳过」会先点操作栏，确认按钮消失、手牌和建议仍一致，再打标记的牌。保留国士时，后续可吃碰杠的局面也会重新评估门清价值。可用以下命令复现上表第一行。

```powershell
& $py -B -E .\validation\inspect_frame.py nine-terminals --engine rules --render .\local\nine.png
```

### 吃碰杠和同时出现时怎么选

![同一张四万，左侧四个按钮时金框选上排吃，右侧五个按钮时金框选下排和](docs/action-rows.png)

上面两手牌只差一张索子。左边用五六万吃四万，打七索，听三索和六索。右边手里的索子已经成顺，四万能和，优先荣和。两图均为合成回放，使用同一张实拍的上家弃牌。

程序从右下角的「跳过」定位，向左查三格，放不下的继续查上排两格。每个按钮独立识别，位置由本帧测得。单排用金色箭头，双排用金框圈住当前建议，避免箭头遮住上方按钮。若上排可见但「跳过」被挡住，会先显示「操作待确认」并补读。

### 什么时候跳过

![对家打二万的亮框与建议跳过的金色箭头](来牌识别示例.png)

绿色亮框由游戏显示，指出最新弃牌。金色箭头由助手绘制，指出建议操作。这个例子已确认对家打出二万，碰后不能降低向听数，所以明确建议跳过。「没看清谁刚出了牌」表示证据不足，此时不作相同推断。

![下家打东的实拍局部。倒三角与暗框共同指向东，保留东作雀头可继续听二索、五索](docs/right-east.png)

在 [下家打东](validation/frames/right-east.png) 的例子中，暗框沿东和白板的两侧延伸。程序同时核对牌上方的倒三角与两侧光带，并排除邻牌索子的绿色图案。手牌为三四索、两张东、三张南，另有发的刻子和二三四筒。保留东作雀头可继续听二索和五索。两张二索已见，剩下的两张二索和四张五索共 6 张未见。碰东后需要再舍一张，原来的两面听会被拆开。

### 为什么保留四张九筒

![西指示北时建议跳过碰六索。持有四张九筒时，当前规则选择跳过暗杠并打二索](碰杠提示示例.png)

[暗杠案例](validation/frames/decline-kan.png) 中，杠后按可见牌估计会少一张进张，保留九筒还可参与顺子。当前规则未完整模拟岭上补摸与新宝牌对全桌的影响，这条建议只适用于图中局面。

![同一帧九筒暗杠选择。日麻规则建议跳过后打二索，JianYangAI 建议暗杠九筒](docs/kan-comparison.png)

选择 JianYangAI 后，这一帧建议**暗杠九筒**。默认规则选择**跳过，打二索**。本地复核显示两条路线都为 1 向听，分别有 8 张与 9 张未见进张。开杠路线按补摸前的牌形计算，不能直接用这一张之差判断整局收益。图中已清除原实拍上的旧提示，再按本次实际回复绘制。

### 立直时选哪一张

![立直打五万后，二三四万、二三四筒和二三四索可以组成三色同顺](立直提示示例.png)

[立直案例](validation/frames/riichi.png) 中，打二万和五万都听三索。打五万可以保留三色同顺的 2 番。顶栏给出理由，手牌上方标出选择，立直按钮上方标出操作顺序的第一步。

## 控制与接管

| 仅提示 | 启用自动打牌后 |
|:---:|:---:|
| ![仅提示模式的面板，自动打牌未选中](界面预览.png) | ![启用控制后，等待返回雀魂的面板](validation/details/panel-auto.png) |

**F8 是全局开关**，在助手运行期间有效，面板的「自动打牌」与它同步。想手动操作时，请在自动模式下按一次 F8 或取消勾选。切出、移动鼠标、缩放窗口、长时间等候或识别失败都不会关闭已开启的模式。切出雀魂时暂停点击，回到游戏后重新识别。退出助手会释放 F8，再次启动默认仅提示。

![吃牌控制流程，先点吃，再确认消耗组合，最后重新定位七索。后两帧为合成验证画面](docs/sequence.png)

在开头的例子中，七索原来是第 13 张手牌。吃牌消耗两张牌后，七索出现在第 11 张。控制器会核对新增副露与剩余手牌，再从新画面找到七索。若只出现一个合法组合且游戏直接完成吃牌，控制器可以跳过中间菜单，继续核对新牌面。

| 阶段 | 当前实现 |
|---|---|
| 识别与决策 | 仅提示通常每秒一次，未确认响应时会补读。自动模式约每 225 毫秒一次。上次分析未结束时跳过本次决策。短录像补帧只用于核对牌面 |
| 确认 | [Planner](src/execution/planner.py) 需要两帧一致，间隔为 140 至 1050 毫秒。一次只提出一个目标 |
| 落点 | [图像复核](src/execution/visual.py) 检查手牌、按钮与计分盘。移到手牌后约 8 毫秒复核，按钮与组合约 95 毫秒。落点未到时原地再核对一次，前台、位置与画面均通过才按下 |
| 点击 | 从采样至按下超过 680 毫秒时放弃本次输入。[WindowsPointer](src/desktop/pointer.py) 每次只对核对过的前台落点单击 |
| 回读 | 首次点击后手牌已减少或自家牌河已出现舍牌，就结束本步。只有移开鼠标后原牌仍处于新抬起状态，连续两帧复核通过，才允许确认一次。按钮和组合菜单只点一次 |
| 中断与恢复 | 鼠标移动、画面过期、未知弹窗或落点受阻时取消本次点击，重新核实后继续。普通动作约 4.5 秒未确认时清除过期步骤，保留上次提交记录以免重复点击 |

### 终局与再来一场

![结算、获得奖励、再来一场和续局确认的四种落点](docs/settlement.png)

排名、段位和羁绊页共用右下角的黄色「确认」。出现「获得奖励」时点标题中间。看到蓝色「再来一场」和黄色「确认」并排时，优先点蓝色按钮。弹出「再来一场」匹配询问后，点左侧「确认」，沿用原场次进入匹配。助手不会自行选择房间或购买物品。

每次都在当前画面重新找按钮。同一页只点一次，页面内容明显变化后可继续点相同位置。[六张实拍样本](validation/settlement)与[回放测试](src/tests/test_settlement.py)随包提供。

## 替换决策引擎

![引擎接口。Board 转换为 state，选定的本地引擎返回 advice，宿主校验动作并保留坐标控制权](docs/engine.png)

### 切换策略

面板顶部直接选择引擎，切换成功后将名称保存在本机 `local/engine.local.json`。切换时撤下旧提示并取消待执行动作，模型准备完成后重新读图。切换失败会保留原引擎并显示原因。F8 状态保持不变，重启时始终从仅提示模式开始。

| 配置 | 负责的决策 |
|---|---|
| [rules](src/decision/rules/policy.js) | 日麻规则。新安装默认选择，覆盖舍牌、鸣牌、立直、和牌和九种九牌，核算向听、进张、打点及立直风险 |
| [kobalab](src/decision/kobalab.js) | Kobalab 牌效。用 `@kobalab/majiang-core` 计算常规门清舍牌。遇到操作、特殊牌型、副露、防守或疑点时交给日麻规则 |
| [jianyang](src/decision/jianyang/policy.py) | JianYangAI。使用本地多人策略和 228 个待牌分类器，选择舍牌、立直、吃、碰、杠或过。和牌、九种九牌、国士路线及必要字段不全的情况由规则处理，面板标明本帧来源 |

[engines.json](src/engines.json) 的 `active` 用于没有本机偏好时的默认选择。命令行 `--engine` 仅覆盖本次启动。已有实例时请直接使用面板。离线回放可随时单独运行。

### 安装和使用 JianYangAI

[MajsoulAI](https://github.com/747929791/MajsoulAI) 所用的 [JianYangAI 策略分支](https://github.com/747929791/MahjongAI/tree/55cd73ba909ecc869ebd940ea0a8441d81cda55c) 可以在本机运行。这里保留本项目的识别、提示和控制，通过本地管道调用决策程序，无需在线 AI 服务、API 密钥或上游游戏客户端。

1. 按上文准备 Python、Node.js 和依赖。阅读 [第三方来源与许可说明](THIRD_PARTY.md)。公开包提供适配器、校验清单与安装工具，上游策略文件和模型单独获取。
2. 双击 [安装JianYangAI.cmd](安装JianYangAI.cmd)，或执行下面第一行。首次从 GitHub 下载约 806 MB，转换后的五组参数约 268 MB，保存在 `local/jianyang/`。如果网络中断，重新执行会复用已完成且校验通过的模型组。
3. 用第二行离线复现上家打四筒的牌局。预期 `engine` 为 `jianyang`，`advice.strategy` 为 `JianYangAI`，`action` 为「过」。在助手面板选择 JianYangAI 即可使用。第三行可临时指定启动引擎。

```powershell
& $py -B -E .\src\tools\install_jianyang.py
& $py -B -E .\validation\inspect_frame.py dim-4p --engine jianyang
& $py -B -E .\src\overlay.py --engine jianyang
```

已有固定版本上游源码及模型时，可给安装命令加 `--source "D:\MahjongAI"`，直接从本地目录导入。安装以外的推理过程离线完成。

**怎么读「可能待牌」**　模型根据可见弃牌、副露和立直状态列出候选。每家先显示至多两张，悬停查看完整列表。候选只表示模型排序靠前，不能证明对手听牌，列表外的牌也可能放铳。切出时面板以「上次预测」标示保留的读数。

### 用一手牌核对协议

默认适配器通过标准输入输出传递 UTF-8 JSON Lines。每个请求和回复各占一行。以下请求来自开头的吃牌样本，回复保留了本例需要的字段。

```json
{"version":1,"id":1,"state":{"hand":"235567m444p2347s","melds":[],"concealedKan":[],"round":"E","seat":"W","rivers":["4z","6z","4z1m","1s4m"],"calls":["","","",""],"riichi":[false,false,false,false],"dora":"2s","actions":["吃","过"],"last":{"seat":3,"tile":"4m"},"warnings":[],"handNumber":2,"remaining":64,"points":[23700,25000,25000,26300],"riichiSticks":0,"honba":0,"eastOnly":true,"callGroups":[[],[],[],[]],"riichiAt":[null,null,null,null],"history":{"ordered":true,"events":[{"step":1,"kind":"discard","seat":2,"tiles":"4z","riichi":false,"tsumogiri":null},{"step":2,"kind":"discard","seat":3,"tiles":"1s","riichi":false,"tsumogiri":null},{"step":3,"kind":"discard","seat":0,"tiles":"4z","riichi":false,"tsumogiri":null},{"step":4,"kind":"discard","seat":1,"tiles":"6z","riichi":false,"tsumogiri":null},{"step":5,"kind":"discard","seat":2,"tiles":"1m","riichi":false,"tsumogiri":null},{"step":6,"kind":"discard","seat":3,"tiles":"4m","riichi":false,"tsumogiri":null}]}}}
```

```json
{"version":1,"id":1,"advice":{"ok":true,"action":"吃","indices":[0,1],"followTile":"7s","name":"二三四万","reason":"鸣后有役可听牌","strategy":"日麻规则","shanten":0,"kinds":2,"total":6}}
```

- `m p s z` 分别是万、筒、索、字牌，赤五写成 `0m / 0p / 0s`。`indices` 从零计数，必须对应原始手牌顺序。
- 四家顺序为自己、下家、对家、上家。`last.seat = 3` 表示上家。场风与自风使用 `E / S / W / N`，未知时为 `null`。
- `ok: false` 表示本帧无法给出建议。`action: "过"` 则会在存在跳过按钮时产生明确的跳过建议。两种结果会影响不同的控制行为。
- [校验层](src/core/validation.py) 检查动作、牌码、来牌、索引和基本牌形。引擎仍须负责策略与完整规则判断。包括超时、错误处理和各动作必填字段在内的契约见 [开发指南](开发文档.md)。

### 接入其他策略

[本地 JianYangAI 适配器](src/decision/jianyang) 给出了完整实现，包括校验模型、还原可见局面、保留赤五索引，以及把鸣牌与后续舍牌交回桌面端。开发其他策略时可参考下面的步骤。

1. 从 [最小适配器](src/examples/adapter.py) 开始，在 `decide(state)` 中把牌码、座次、风位、可选操作转换成目标后端接受的格式。
2. 核对目标引擎是否依赖逐巡事件、分数、本场、供托等字段。截图快照可能跨过摸切或鸣牌，缺失必需信息时返回 `{"ok":false,"message":"缺少必要的牌局历史"}`。
3. 把模型选出的动作映射回当前手牌的零起始索引。保留赤五与普通五的区别，吃碰时同时给出 `followTile`。
4. 将适配器登记在 `engines.json` 的 `engines` 中。先用固定牌局和离线截图检查，再评估是否用于桌面提示。第三方程序以本机用户权限运行，接入前请核对源码、许可和数据去向。

下面是可直接用于检查通信的示例配置。把 `example` 成员加入现有 `engines` 对象，保留现有配置和 `active`。示例只报告连接状态，接好策略后才会返回打牌建议。

```json
{
  "example": {
    "label": "本地适配器",
    "command": ["{python}", "-B", "-E", "examples/adapter.py"],
    "timeoutMs": 700
  }
}
```

```powershell
& $py -B -E .\validation\inspect_frame.py chi --engine example
```

## 验证与故障定位

```powershell
& $py -B -E .\src\verify.py
& $py -B -E .\validation\verify.py
& $py -B -E .\validation\verify.py --full
```

| 想验证什么 | 从哪里开始 |
|---|---|
| 策略、动作合法性、替换接口与急停 | [应用和引擎测试](src/tests) |
| 计分盘、供托、本场和出牌顺序 | [读数回归](validation/readings.py)、[逐巡记牌测试](src/tests/test_history.py) |
| 实际模型与策略切换 | [JianYangAI 专项测试](src/tests/test_jianyang.py)、[实拍对照](validation/jianyang.py)、[面板切换](src/tests/test_engine_menu.py) |
| 真实牌桌的手牌、风位与推荐结果 | [16 张全桌样本和 1 张计分盘特写](validation/frames) 和 [预期结果](validation/cases.json) |
| 国士向听、是否流局、多人响应和双排按钮 | [开局策略测试](src/tests/opening.test.js) 和 [操作复核](src/tests/test_opening.py) |
| 手牌漏检、赤五反光和亮框干扰 | [网格与亮框正反例](src/tests/test_grid.py) |
| 画面缩放、重绘后再识别及来牌超时 | [截图回放](validation/replay.py) |
| 吃牌组合、立直、和牌及鼠标抬牌 | [多帧测试](validation/sequences.py) |

安装模型后，完整截图回归覆盖 254 次识别与决策、320 组计分盘与棒数检查、150 次多尺寸牌框核对及 948 像素专项检查、852 帧连续回放和 342 次 Qt 模拟点击。未安装模型时跳过可选推理测试。另有 36 个遮挡或变暗的双排菜单用例和 2,186 组国士向听交叉核对。测试输入送到离屏组件，未向真实游戏发送测试点击。部分画面参与了特征提取，结果用于检查改动是否引入回退，不能换算成所有客户端的识别准确率。

**没有提示** 时，先核对游戏在前台、牌桌完整可见，再看面板中的状态。**有建议但没点击** 时，检查 F8 是否可用、按钮和手牌是否遮挡、风位是否明确。**更换引擎后没有结果** 时，优先用 `inspect_frame.py` 核对当前配置和返回的错误信息。更多情况见 [使用说明](使用说明.md) 和 [验证说明](validation/README.md)。

## 开源与依赖

原创代码及文档采用 [MIT](LICENSE) 许可。牌面模板来自 [majsoul-vision](https://github.com/sdtafxy/majsoul-vision)，部分按钮参考来自 [majsoul_wrapper](https://github.com/747929791/majsoul_wrapper)，计分与牌效使用 [majiang-core](https://github.com/kobalab/majiang-core)。游戏画面和商标归相应权利人所有。PyQt5 等第三方组件有各自的使用和再分发条件，详见 [授权与来源](THIRD_PARTY.md)。

本项目与游戏运营方无隶属或合作关系。
