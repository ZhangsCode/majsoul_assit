# 授权与来源

[MIT 许可证](LICENSE) 适用于 `majsoul_assit` 原创的代码与文档。保留各上游的版权声明，第三方资源以各自的许可证及使用条件为准。

| 组件 | 采用的内容 | 版本与许可 |
|---|---|---|
| [majsoul-vision](https://github.com/sdtafxy/majsoul-vision/tree/70b7dc8407aedbb46166e587da397d4564c7f255/templates) | 37 张牌面匹配模板 | `70b7dc8` · [MIT](src/recognition/LICENSE) |
| [majsoul_wrapper](https://github.com/747929791/majsoul_wrapper/tree/d1667d527c3f8c44b37654deec8de46dad9d7f1f/action/template) | 和牌按钮识别特征，吃、立直、跳过、荣和与自摸参考图 | `d1667d5` · [MIT](src/recognition/LICENSE-majsoul_wrapper) |
| [@kobalab/majiang-core](https://github.com/kobalab/majiang-core) | 计分、规则、山牌、手牌和向听库 | `1.4.1` · [MIT](src/decision/vendor/majiang-core/LICENSE) |

特征与模板见 [识别资源说明](src/recognition/SOURCE.md)，库文件列表见 [决策依赖说明](src/decision/vendor/majiang-core/SOURCE.md)。

## 可选的 JianYangAI 策略与模型

[MajsoulAI](https://github.com/747929791/MajsoulAI) 指向 Jianyang Tang 的 [MahjongAI](https://github.com/erreurt/MahjongAI)。本项目的[独立适配器](src/decision/jianyang) 使用 [747929791/MahjongAI 的固定提交](https://github.com/747929791/MahjongAI/tree/55cd73ba909ecc869ebd940ea0a8441d81cda55c)。该策略仓库未标明独立开源许可证，不能据前端项目的 MIT 许可推断策略与权重的授权范围。

本仓库与发行包只提供自行编写的适配器、安装工具和[摘要清单](src/decision/jianyang/manifest.json)。运行[可选安装工具](src/tools/install_jianyang.py) 时，使用者从上游获取 8 个 Python 模块和 228 个分类器，或从指定本地目录导入。保留上游模块中的版权信息，原文件和转换后参数由原权利人享有相应权利。请自行核对适用条款和所需授权，分发时不要把本地安装目录加入项目包。

## 可选 Mortal 和 Akagi 服务

- [Equim-chan/Mortal](https://github.com/Equim-chan/Mortal) 和 [shinkuan/Akagi-MjaiBot-Mortal](https://github.com/shinkuan/Akagi-MjaiBot-Mortal/tree/9b3936b3f32cab4c4f74330d1891fc4b069bee11) 采用 [AGPL-3.0](https://github.com/shinkuan/Akagi-MjaiBot-Mortal/blob/9b3936b3f32cab4c4f74330d1891fc4b069bee11/LICENSE)。可选安装器从后者单独取得源文件、`libriichi` 原生扩展、权重、README 和许可证。上游代码及其运行依赖适用各自许可。权重的独立训练出处及再分发权未另行核实。分发组合软件前需自行核对适用义务。
- 模型在独立进程中运行。仓库与 ZIP 不附第三方模型代码、权重和原生扩展。文件摘要用于核对固定版本，无法证明第三方代码安全或模型强度。PyTorch、Requests 与 NumPy 需在用户环境安装。
- [Akagi v3](https://github.com/shinkuan/Akagi/blob/6f5ee73a82f12fbb1121a1f2c3e3f62e2987c81d/src/bot/api.rs) 仅作为通信协议参考。服务授权、费用、数据处理和模型供应由该第三方决定。项目与服务商、Mortal 作者及游戏运营方无隶属关系。

## 运行依赖

Windows 发行包包含项目源码和可从 [C# 源码](src/recognition/ocr/LocalOcr.cs) 编译的本地 OCR 小程序。Python、Node.js、Qt、各 Python 依赖及 Windows 中文 OCR 均由使用者另行安装。具体库见 [requirements.txt](src/requirements.txt)。

[PyQt5](https://www.riverbankcomputing.com/software/pyqt/intro) 提供 GPLv3 与商业许可。使用 GPL 版本分发组合程序时，须遵守相应的 GPL 许可义务。打包和再分发前也请核对 [Qt](https://www.qt.io/licensing/) 与其他依赖的许可。项目自身的 MIT 授权不会改变这些条件。

## 游戏画面与标识

雀魂、Mahjong Soul 及游戏内的图像、字形、界面和商标归相关权利人所有。对局截图、局部裁片与派生识别特征用于说明和复现识别问题，项目不对这些第三方内容另行授予 MIT 许可。本项目与游戏运营方无隶属或合作关系。请遵守所用平台的服务条款。
