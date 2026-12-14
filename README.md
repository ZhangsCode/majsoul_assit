# 听风日麻

面向 Windows 上 Steam 版雀魂中文四人牌桌的本地学习助手。双击 [启动雀魂置顶提示.cmd](启动雀魂置顶提示.cmd) 后，默认仅显示建议。需要代为点击时，在面板勾选「自动打牌」并切回游戏。**F8 停止，切出游戏也会关闭自动打牌。**

[使用说明](使用说明.md)　·　[开发文档](开发文档.md)　·　[引擎配置](RiichiLab/engines.json)　·　[程序入口](RiichiLab/overlay.py)

## 从源码运行

在这个文件夹打开 PowerShell。目标环境为 Windows x64、Python 3.10 及以上、Node.js 22 及以上，推荐启用 Windows 中文 OCR。已装好依赖的电脑可跳过安装命令。

```powershell
Set-Location .\RiichiLab
python -m pip install -r requirements.txt
python -B -E verify.py
python -B -E overlay.py
```

开发时直接修改 `RiichiLab` 内的文件。关闭助手后重新启动可加载改动。更换引擎可修改 `engines.json` 或启动时附加 `--engine kobalab`。运行 `python -B -E tools\package.py` 会先跑回归测试，再生成上级目录下的 `dist\听风日麻-Windows.zip` 并逐文件比对。

## 模块入口

| 任务 | 实现 |
|---|---|
| 定义数据和替换接口 | [core/contracts.py](RiichiLab/core/contracts.py) |
| 读取牌桌、按钮和组合 | [recognition/reader.py](RiichiLab/recognition/reader.py) |
| 调用本地引擎 | [decision/engine.py](RiichiLab/decision/engine.py) |
| 绘制提示和面板 | [presentation/panel.py](RiichiLab/presentation/panel.py) |
| 编排分步动作 | [execution/planner.py](RiichiLab/execution/planner.py) |
| 计时、复核与发送鼠标输入 | [desktop/autoplay.py](RiichiLab/desktop/autoplay.py) · [desktop/pointer.py](RiichiLab/desktop/pointer.py) |
| 离线验证 | [tests](RiichiLab/tests) · [verify.py](RiichiLab/verify.py) |

程序只在前台牌桌识别通过时计划点击。实际操作受动画、按钮样式、遮挡和系统输入影响。请先在平台允许的练习环境中核对，遇到不确定的操作及时按 F8 接管。
