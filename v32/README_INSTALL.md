# Arena Lab V3.2 安装

独立目录安装；不覆盖 V2.1/V3.0/V3.1.1，不提交 Git、不推送、不部署、不装依赖、不调用模型 API。

准备原始 `蒸馏集.zip`（SHA256 `031a587f2bdadb5e99878b3f9c18f2c7f16d03d865d72f0ea730df4506bd50cb`），与 V3.2 下载包同放桌面或 Downloads。外部代码不会由本包重新分发；执行时从经审查的原 ZIP 白名单按字节提取，排除 Git、身份牌、pickle 及不使用的模块，不启动原服务入口。须有合法研究使用权限。

解压 V3.2 ZIP 到新目录，执行（默认复用已有 `.arena-venv312`）：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\INSTALL_LAB.ps1
```

可显式指定解释器与源 ZIP：

```powershell
.\INSTALL_LAB.ps1 -Python "$env:USERPROFILE\Desktop\David_Mattiness\.arena-venv312\Scripts\python.exe" -ExternalArchive "$env:USERPROFILE\Downloads\蒸馏集.zip"
```

成功标志：`ARENA LAB V3.2 INSTALL AND TEST PASS`。若失败，不使用该目录，不覆盖旧训练场；保存报错。脚本不安装 SDK、NumPy 等依赖，缺依赖即停止。真实 Linux CPython 3.9.25 / SDK 0.0.4 是正式评测环境；Windows 3.12 环境只做本机安装专项及研究，不保证跨版本回放字节一致。Windows 脚本未实机运行。

Linux（已具备实际 SDK 0.0.4 和依赖）：

```bash
PYTHONHASHSEED=0 PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3.9 VERIFY_LAB.py --archive '/path/to/蒸馏集.zip'
```
