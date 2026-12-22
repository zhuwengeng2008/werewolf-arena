# Arena Lab V3.2 · 异质 Agent 联赛

旧 `python -m arena`、`python -m arena_lab` 全部保留，源码及旧 V3.1.1 指纹不变。新命令空间 `python -m arena_hetero`。

## 1. 版本与配置

- `001`：原 `werewolf/app.py` 的 `decide` + `Games`，经 AST 仅排除卡图服务/HTTP启动，原函数未修改；关闭 LLM 网关。
- `003`：原 `main.py` 的 Application + 默认 Strategy（不是遗留 SDK 模板）。
- `003-v25`：原 v2.5 策略参数，`tells/decision_layer/structured/honor_vote_pledge/amplify_public_red/factual_speech=True`，T52/T66关闭，远程 EvidenceTool关闭；数字模型 `np.load(...,allow_pickle=False)`，`tell_model` JSON，启动校验模型存在。非原作者线上配置声明。
- `004`：SDK0.0.4四角色类的真实 `perceive/interact`，所有 `ask_llm` / `BasicRoleAgent.llm_caller` 返回空答。未调用原应用启动探针、卡图或调试服务。
- `r181`：本项目真实 ASGI 角色服务（旧 Worker），限定 `config/r181_reference.json` 中已核验的36份运行文件（文本允许CRLF）；冻结参考完整 Git tree `b207a0bdd62ea7210e2a324b4158b6d4fa838364`。本机其他版本不能冒用 `r181`。
- `candidate`：显式指定的、已审查可信本项目候选源目录，要求兼容 V3.1.1 Worker；用于后续 R18.2 配对。不得传入不可信 Python 工程。
- `l4`, `stress`, `l4-v31`, `stress-v31`：旧对手不变。
- `002`：未接入，SDK0.0.20及缺模块，不能冒充可运行。

外部 001/003/004 是原始**本地决策路径**，不是完整原 HTTP 服务、真实LLM或线上部署证明。每座位独立进程，原始接口所需的女巫标点/目标表示以及004狼队起始名单作等价转换。001自身 `Games.perceive` 不处理 wolf_speech；保留其原行为，不擅自替原作者增强。原始输出和裁判收到值都保留；不纠正非法策略目标。第三方进程临时HOME、白名单环境、禁网络及Python文件写入/子进程审计；非恶意代码OS安全沙箱，不适合执行未经审查的源码。

## 2. Windows 零API运行

从新安装目录打开 PowerShell（使用实际已验证解释器和原始压缩包）:

```powershell
$py = "$env:USERPROFILE\Desktop\David_Mattiness\.arena-venv312\Scripts\python.exe"
$expected = '031a587f2bdadb5e99878b3f9c18f2c7f16d03d865d72f0ea730df4506bd50cb'
$src = Get-ChildItem -LiteralPath @("$env:USERPROFILE\Desktop", "$env:USERPROFILE\Downloads") -Filter '*.zip' -File -ErrorAction SilentlyContinue | Where-Object { (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash -eq $expected } | Select-Object -First 1
if (!$src) { throw 'External archive missing' }
$archive = $src.FullName
$env:PYTHONUTF8='1'; $env:PYTHONHASHSEED='0'; $env:PYTHONDONTWRITEBYTECODE='1'; $env:OPENBLAS_NUM_THREADS='1'; $env:OMP_NUM_THREADS='1'
$run = Join-Path $env:USERPROFILE ('Desktop\ArenaV32_Run_' + (Get-Date -Format 'yyyyMMdd_HHmmss'))
New-Item -ItemType Directory -Path $run -ErrorAction Stop | Out-Null
& $py -m arena_hetero mix --archive $archive --count 60 --seed 1130000 --out (Join-Path $run 'mix.json')
if ($LASTEXITCODE -ne 0) { throw 'Match error' }
& $py -m arena_hetero.dataset --report (Join-Path $run 'mix.json') --output-dir (Join-Path $run 'dataset')
if ($LASTEXITCODE -ne 0) { throw 'Dataset error (check invalid actions)' }
```

对抗固定两代版本（本机正式源必须符合冻结参考）:

```powershell
$base = "$env:USERPROFILE\Desktop\David_Mattiness"
& $py -m arena_hetero duel --archive $archive --agent-root $base --a r181 --b 003-v25 --seed 1131000 --count 80 --out (Join-Path $run 'duel.json')
```

若基线源码不同：先只读核对Git tree、使用原 `arena_lab snapshot` 导出已确认 R18.1 的历史快照，再把 `--agent-root` 指向该独立快照；不得修改生产仓库使之匹配。A/B 交叉分配好/狼阵营，记录两臂及按种子聚类的区间。

后续中心研发者评估已审查的 R18.2 候选，`--candidate-root` 指向独立源码树；不安装到正式仓库。执行示例（参数需指向已实际存在的候选树）：

```powershell
& $py -m arena_hetero paired --archive $archive --agent-root $base --candidate-root $candidate --a candidate --b r181 --group rotate --opponents 001,003,003-v25,004,l4-v31,stress-v31 --seed 1132000 --count 30 --out (Join-Path $run 'paired.json')
```

`rotate` 为每个seed的六个单席；`good`、`wolf` 为整阵营；保留相同seed/座位/阵营及其他对手，分别记录旧胜转败/旧败转胜。以上全为无模型回答；真实及时/超时专测继续使用旧 `arena_lab` 工具。不要把所有模式胜率混在一起。

## 3. 分叉与数据接口

`fork` 支持本地 mix 报告，要求源码、Python、对手、配置指纹一致，重新执行原始完整轨迹并验证，随后从头运行并在选定的合法 vote ordinal 覆盖裁判实票。`--game-index` 为报告中游戏序号，`--ordinal` 为该场全部 action 事件中的0基序号；目标必须在合法choices中。例：先从 `mix.json` 找出含 vote 的游戏/动作，再执行 `python -m arena_hetero fork --archive ... --replay ... --game-index ... --ordinal ... --target ... --out ...`。若使用 r181/candidate，也必须提供同一源。自身策略内部仍记录原本意图，分叉改变的是执行动作，不是改写全部内部信念。禁止对真实线上回放使用此闭环功能。

`arena_hetero.dataset` 接受完整本地 mix/duel/paired 报告，先复核通知、合法视角哈希及终局交付；任何非法动作拒绝整个导出，不挑除失败局。输出 `observations.jsonl`（仅合法 view 和 opaque sample_id）、`labels.jsonl`（离线标签、策略、group_id、split、实际动作、底牌、阵营胜负）和清单。训练输入只允许 `view`，不得把 sample_id、group_id、seed、赛后身份和胜负输入在线策略。相同seed的不同对抗臂绑定同一划分。生成数据仅为模拟代理行为数据，不能直接当作实际对手校准。

## 4. 研究纪律

原始回放/标签含底牌与私有通知，仅离线评分、训练，不向其他座位分发。冻结新留出种子及未参与开发的策略配置。对手越强不等于生产 Agent 变强；混合队伍同一局多个seat胜利统计有关联，不据此做独立置信区间。无额外真实模型 API 授权，不调用网络。保留旧评测和发布红线；这不是 R18.2 发布包。
