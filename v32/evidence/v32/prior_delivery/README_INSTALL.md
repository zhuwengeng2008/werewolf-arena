# Arena Lab V3.1.1 安装指南

独立训练场完整包，不覆盖原 V2.1、V3.0 或 Agent 仓库。V3.1 未通过评审，保留为历史对照。使用新目录。

1. 核验交付消息中的 ZIP SHA-256，解压到桌面新目录。
2. 从新目录运行 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\INSTALL_LAB.ps1`。自动优先使用已有 `.arena-venv312`，否则 `py -3`；也可传 `-Python` 指定现有解释器。
3. 只在看到 `ARENA LAB V3.1.1 INSTALL AND TEST PASS` 后使用新模式。安装校验清单、冻结源码、48项测试及四模式各12局烟测。无安装依赖、无真实API调用、无生产Git修改。

Linux独立复验：`PYTHONHASHSEED=0 PYTHONDONTWRITEBYTECODE=1 python3.9 VERIFY_LAB.py`，检查完整清单及全部测试，然后按README运行四模式烟测。正式验收使用实际3.9.25及固定hashseed；Windows安装专项可使用已有3.12，不等同正式验收。SDK/历史版本联赛需要本地对应依赖和真实Git/LFS对象；缺失直接停止。

异常：保留日志并停止使用新目录，返回既有训练场。无需git revert、提交、推送或魔搭部署。不覆盖旧数据。详见TRAINING_ROLLBACK.txt。
