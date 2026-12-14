# 更新记录

## [0.2.0](https://github.com/ZhangsCode/majsoul_assit/releases/tag/v0.2.0)　2026-12-14

- 程序名、面板、配图、发行包与工程目录统一使用 `majsoul_assit`。源码移至 `src/`，脚本调用入口更新为 `src/overlay.py`，根目录的双击启动文件保持可用。
- 按识别、决策、提示和控制整理技术说明，明确 `Controller` 与 `Pointer` 两层替换接口。决策通信继续兼容 JSON Lines v1。
- 加入 [单帧调试](validation/inspect_frame.py)，支持仅识别、指定本地引擎和导出标记图。修复 Qt 离屏预览缺少中文字体时顶栏文字为空的问题。
- 补充 [架构图](docs/architecture.png)、[牌桌标注](docs/board.png)、[引擎边界](docs/engine.png) 和 [分步控制图](docs/sequence.png)。MajsoulAI 仅作后端适配示例，未内置第三方模型。

升级时关闭先前版本并完整解压至新目录。安装过旧版快捷方式或自行编写脚本的用户请核对源码路径。

## [0.1.0](https://github.com/ZhangsCode/majsoul_assit/releases/tag/v0.1.0)　2026-12-14

首次公开发布 Windows 桌面版，决策接口采用 JSON Lines v1。

- 从前台画面识别手牌、四家牌河、副露、风位、宝牌指示牌和可用动作。
- 提供日麻规则和 Kobalab 牌效两个本地配置，支持替换识别、决策、展示与鼠标驱动。
- 显示舍牌、吃碰杠、立直、跳过及和牌提示。自动操作默认关闭，启用后可按 F8 接管。
- 收录六张脱敏牌桌、一张计分盘特写、识别参考图、合成测试牌面和离线回归程序。

仅针对 Windows 中文四人桌。小窗口、遮挡、皮肤及动画可能影响识别。离屏测试覆盖输入请求与本地 Qt 事件，真实客户端的响应仍取决于现场环境。
