# 模板来源

目录 `templates/` 中的 37 张识别模板来自 [sdtafxy/majsoul-vision](https://github.com/sdtafxy/majsoul-vision/tree/70b7dc8407aedbb46166e587da397d4564c7f255/templates)。原项目以 MIT 许可发布，版权和完整许可见同目录下的 `LICENSE`。

本地实现由 `table.py`、`tiles.py` 和 `melds.py` 完成牌桌定位、近似透视校正、牌面匹配与牌组校验。`action_features.npz` 保存从用户提供的实拍中提取的「吃」「碰」「杠」「立直」「跳过」「流局」六种按钮降采样灰度特征。[menu.py](menu.py) 生成笔画掩膜并在单排或双排网格内核对各个按钮。`winds.py` 使用 `wind_features.npz` 中的「局」定位特征和风位字形特征，来自用户提供的计分盘画面。应用运行时仅加载局部识别特征，不会保存对局截图。公开的[脱敏验证集](../../validation/README.md) 可通过 [features.py](../../validation/features.py) 在内存中重建按钮与风位特征。


## 和牌按钮识别特征

`win_features.npz` 中两组局部灰度特征与两组底板和笔画颜色分区特征来源于 [747929791/majsoul_wrapper](https://github.com/747929791/majsoul_wrapper/tree/d1667d527c3f8c44b37654deec8de46dad9d7f1f/action/template) 的 `hu.png` 和 `zimo.png`。版权归 Yue Qin，MIT 许可全文见 [LICENSE-majsoul_wrapper](LICENSE-majsoul_wrapper)。使用 [build_win_features.py](../tools/build_win_features.py) 可从[随包的参考目录](../../validation/reference) 或上述固定版本的本地模板目录重新生成特征，脚本先核对两张源图的 SHA-256。

执行部分参考该项目将动作按钮和二次组合分步处理的思路，实际定位使用当前帧的手牌框、按钮匹配和菜单识别。无需安装或运行该项目，应用不会连接其网络模块。
