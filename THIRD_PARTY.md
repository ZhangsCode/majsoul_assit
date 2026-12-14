# 授权与来源

[MIT 许可证](LICENSE) 适用于听风日麻原创的代码与文档。保留各上游的版权声明，第三方资源以各自的许可证及使用条件为准。

| 组件 | 采用的内容 | 版本与许可 |
|---|---|---|
| [majsoul-vision](https://github.com/sdtafxy/majsoul-vision/tree/70b7dc8407aedbb46166e587da397d4564c7f255/templates) | 37 张牌面匹配模板 | `70b7dc8` · [MIT](RiichiLab/recognition/LICENSE) |
| [majsoul_wrapper](https://github.com/747929791/majsoul_wrapper/tree/d1667d527c3f8c44b37654deec8de46dad9d7f1f/action/template) | 和牌按钮识别特征，吃、立直、跳过、荣和与自摸参考图 | `d1667d5` · [MIT](RiichiLab/recognition/LICENSE-majsoul_wrapper) |
| [@kobalab/majiang-core](https://github.com/kobalab/majiang-core) | 计分、规则、山牌、手牌和向听库 | `1.4.1` · [MIT](RiichiLab/decision/vendor/majiang-core/LICENSE) |

特征与模板见 [识别资源说明](RiichiLab/recognition/SOURCE.md)，库文件列表见 [决策依赖说明](RiichiLab/decision/vendor/majiang-core/SOURCE.md)。

## 运行依赖

Windows 发行包包含项目源码和可从 [C# 源码](RiichiLab/recognition/ocr/LocalOcr.cs) 编译的本地 OCR 小程序。Python、Node.js、Qt、各 Python 依赖及 Windows 中文 OCR 均由使用者另行安装。具体库见 [requirements.txt](RiichiLab/requirements.txt)。

[PyQt5](https://www.riverbankcomputing.com/software/pyqt/intro) 提供 GPLv3 与商业许可。使用 GPL 版本分发组合程序时，须遵守相应的 GPL 许可义务。打包和再分发前也请核对 [Qt](https://www.qt.io/licensing/) 与其他依赖的许可。项目自身的 MIT 授权不会改变这些条件。

## 游戏画面与标识

雀魂、Mahjong Soul 及游戏内的图像、字形、界面和商标归相关权利人所有。对局截图、局部裁片与派生识别特征用于说明和复现识别问题，项目不对这些第三方内容另行授予 MIT 许可。本项目与游戏运营方无隶属或合作关系。请遵守所用平台的服务条款。
