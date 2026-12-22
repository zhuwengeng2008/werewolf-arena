# 训练场岗位操作手册 · Arena Lab V3.1.1

## 安装

核对 `Arena_Lab_V3_1_1.zip` 的 SHA-256，在全新目录解压后运行 `INSTALL_LAB.ps1`。脚本会校验包内清单、运行48项测试和四个模式各12局烟测。训练场安装不覆盖旧 V2.1，不修改 Agent，不调用真实模型。

## 常用入口

```powershell
$py = "$env:USERPROFILE\Desktop\David_Mattiness\.arena-venv312\Scripts\python.exe"
& $py -m arena_lab play --mode l4-v31 --seed 984000 --replay l4_v31_demo.json
& $py -m arena_lab play --mode stress-v31 --seed 987000 --replay stress_v31_demo.json
& $py -m arena_lab bot-compare --mode l4-v31 --seed 995000 --seeds 100 --report l4_v31_compare.json
```

旧 `l4`、`stress` 保留 V3.0 策略，便于逐局对照。所有回放仅用于离线复盘，含裁判底牌。

## 语料与行为统计

```powershell
& $py -m arena_lab corpus --input .\训练角色集.zip --output-dir corpus_run_01
& $py -m arena_lab field-audit --input .\训练角色集.zip --mode l4-v31 --model corpus_run_01\field_model.json --report field_audit_01.json
```

语料按房间 30/10/10 划分。拟合参数只来自前30局，验证与历史留出不能用于调参。已评估过的数据必须继续标成历史诊断。

## 交叉与分支

跨版本需要本地已授权的真实 R16/R18.1 源码、SDK 0.0.4、依赖和 LFS 对象。缺任何对象时停止，不自动联网或替换源码。`fork` 只接受训练场本地完整回放，原分支必须逐事件复现，替代票必须来自合法候选。

## 结果报告

按阵营、角色和战术类型列出胜负、票中狼、报验/金水/银水、冲锋/倒钩/切割/悍跳/临时变票、非法动作和信息隔离。不要把整体胜率、规则对手投票或公开前缀固定他人票反事实写成真实 Agent 胜率。

## 回退

停止训练进程，返回已验证的 V3.0 或旧 V2.1 目录继续使用原命令。保留新目录和证据，不执行 `git reset --hard`、强推、生产部署或模型配置修改。详见 `TRAINING_ROLLBACK.txt`。

新版好人采用独立身份视角的联合投票预测；继续冻结旧模式，不使用历史50局作为新盲测。中心研发者只把本训练场用于多对手闭环和反例评估，不把启发式价值当真值。
