# Arena Lab V3.1.1 使用指南

独立于正式 Agent 的战略训练扩展。旧 V2.1 的 `arena/`、原V2.1测试和README全部原字节保留。解压至全新目录，不覆盖原训练场、历史回放、Agent 仓库或虚拟环境；不提交、不推送、不重新部署。`python -m arena` 原命令仍可用。V3.1.1 修复并增强上下文策略模式，不改裁判和正式 Agent。新版命令 `python -m arena_lab`。只对可信本地代码运行；所有完整回放含裁判底牌，仅可离线复盘，禁止直接喂给线上 Agent。

## 1. 安装

按交付消息核验 ZIP SHA256，解压到桌面独立目录。执行 `INSTALL_LAB.ps1`。默认优先复用桌面 David_Mattiness/.arena-venv312，亦可传 `-Python "绝对路径\python.exe"`；不存在时使用 Windows Python Launcher 的 `py -3`。需要 Git 与 Python >=3.9。安装脚本校验文件哈希、运行48项标准库测试及四个模式各12局烟测，不安装依赖、不使用 API、不更改 Git。通过标识 `ARENA LAB V3.1 INSTALL AND TEST PASS`。真实 Agent 联赛额外要求既有 SDK 0.0.4 和各历史 Agent 的全部运行依赖；独立正式验收使用 Linux CPython 3.9.25。Windows 未实机验证。

以下命令均在新训练场目录运行。先设置 `$env:PYTHONHASHSEED = "0"`，正式离线复验使用实际 Linux CPython 3.9.25。使用绝对路径 `$py = "$env:USERPROFILE\Desktop\David_Mattiness\.arena-venv312\Scripts\python.exe"`，若此解释器不存在，改用自己的现有兼容解释器。每次输出文件/目录使用新名字，不覆盖历史证据。

## 2. 动态对手（完全离线）

```powershell
& $py -m arena_lab play --mode l4-v31 --seed 984000 --replay l4_v31_demo.json
& $py -m arena_lab play --mode stress-v31 --seed 987000 --replay stress_v31_demo.json
& $py -m arena_lab bot-compare --mode l4-v31 --seed 984000 --seeds 800 --report l4_v31_vs_l2.json
```

L4、stress 是 V3.0 兼容代理策略，不是强度等级的数学证明。`l4-v31`、`stress-v31` 在合法公开输入内解析站边、质疑、金水/银水锚点和改票，并对新的公开票向重新计算归票。新增语义严格区分身份判断、支持、撤回、转述；好人联合投票预测按假定的其他玩家身份及公开信息构造，不借用自己的私人查验。狼人上下文模式仍保留有公开压力才切割、悍跳世界线延续和临时变票。六种风格随公开信息和自己合法私有信息改变起跳、保护、归票、冲票、卖狼和用药。stress 保留异常好人诈身份。内部联合身份分布、行为情景及未决局势估值有启发式成分；不得将 Bot 投票作为正确答案。`config/field_model.json` 只含30局拟合集识别行为的频数和平滑值（Beta(1,1)），不是已完成概率校准的身份模型。

## 3. 实际历史 Agent 源码对抗

```powershell
$repo = "$env:USERPROFILE\Desktop\David_Mattiness"
& $py -m arena_lab snapshot --repo $repo --revision ac1e421b5e5a3a7fbb79484ba2218f705c5a52da --output snapshots/R16
if ($LASTEXITCODE -ne 0) { throw "R16 snapshot failed" }
& $py -m arena_lab snapshot --repo $repo --revision b207a0bdd62ea7210e2a324b4158b6d4fa838364 --output snapshots/R181
if ($LASTEXITCODE -ne 0) { throw "R18.1 snapshot failed" }
& $py -m arena_lab duel --a-root snapshots/R181 --b-root snapshots/R16 --seed 982000 --seeds 24 --answers mixed --python $py --report R181_vs_R16.json
```

快照仅从本地 Git 导出跟踪的 `werewolf/` 和 `requirements.txt`，核验 Git blob 及 LFS 实际内容。缺历史对象或实际 LFS 数据则报错停止，不 fetch、不 checkout、不自动修复仓库。历史资源若与当前工作区不一致，须已有本地 LFS 对象。选择历史版本时以实际树与报告的源码清单为准。任意未来版本可传入自己已验证的源码根目录，但不能把手填版本名当成 Git 证明。

`duel` 同一发牌和种子互换两代阵营，六席均用实际 SDK/ASGI；每席独立子进程。`timely` 为确定性 TacticalBot 替身（不理解原 Prompt 的语义），`empty` 返回空，`timeout` 执行真实有界调用包装器但将研究超时阈值缩短至20ms，测试晚到答复隔离。`mixed` 轮换三者。模型替身不是真实 Qwen；评测固定研究配置见 report 的 config，非生产配置证明。源码需支持现有 SDK、ASGI 和有界调用接口，其他不兼容历史版本应显式失败，不自动替换成规则 Bot。传入的 Python 必须具备对应依赖。实际模型调用被本地替换，子进程不继承 API Key，普通 Python 网络操作另设拒绝审计；不是执行不可信仓库的 OS 安全沙箱。退出前核验源码指纹，错误/非法动作不能静默丢局，报告含动作、提示词摘要、模型替身探测及超时标签，不记录真实模型回答。

## 4. 正式策略非退化配对

```powershell
& $py -m arena_lab paired --a-root snapshots/R181 --b-root snapshots/R16 --group rotate --mode l4 --seed 990000 --seeds 3 --answers mixed --python $py --report same_seat.json
& $py -m arena_lab play --mode stress --seed 991200 --agent-root "2=snapshots/R181" --answer timeout --python $py --replay mixed_demo.json
```

A 为候选，B 为基准。rotate 每 seed 轮换六席；good-team 和 wolf-team 分别替换整个好人阵营或狼队，其余为同种子同风格的动态 Bot。`--agent-root` 可重复指定不同座位的真实历史源码。配对报告提供实际改动作、基准胜/候选胜、旧胜转败和旧败转胜、非法动作、角色与回答模式分层。`duel` 的换阵营胜负不能代替 `paired` 的同角色非退化门槛。工程师必须检查全部预定义子组、零旧胜转败、合法性和信息隔离，另做 L1/L2/L3 原回归与真实历史反例；新对手不能单独替代所有门槛。当前不是自动训练生产参数的工具；没有自动晋级或部署。

## 5. 本地闭环反事实

```powershell
& $py -m arena_lab play --mode l4 --seed 985000 --replay local_base.json
$r = Get-Content local_base.json -Raw -Encoding UTF8 | ConvertFrom-Json
$acts = @($r.events | Where-Object { $_.event -eq 'action' })
$i = 0
while ($i -lt $acts.Count -and $acts[$i].phase -ne 'vote') { $i++ }
if ($i -ge $acts.Count) { throw "No vote to fork" }
$t = @($acts[$i].choices | Where-Object { $_ -ne $acts[$i].result })[0]
if (!$t) { throw "No alternative legal target" }
& $py -m arena_lab fork --mode l4 --replay local_base.json --ordinal $i --target $t --report vote_fork.json
```

`ordinal` 是 action 事件的零基序号，不是事件总索引。复用原裁判，按种子校验身份、前缀逐事件相等、合法候选。在分叉之前固定已经提交但未公布的票，之后双方用新对手重新决策，不偷读原未来事件。原分支也必须重新运行；相同种子、模型、风格且原局为相同 TacticalBot 时可完整复现。若原局有真实 Agent/不同策略，分支后的基准也会变成动态 Bot，不能声称复现原真实策略。仅支持含合法完整私有通知的本地回放；真实平台公开回放不得用此方式伪造神职私人信息。当前仅在同一固定牌面开展成对分支，尚无多隐藏世界采样、语言反应模型或可靠终局价值 oracle。

## 6. 50 局实战语料导入及评估

```powershell
& $py -m arena_lab corpus --input "$env:USERPROFILE\Downloads\训练角色集.zip" --output-dir corpus_run_01
& $py -m arena_lab field-audit --input "$env:USERPROFILE\Downloads\训练角色集.zip" --mode l4-v31 --model corpus_run_01/field_model.json --report field_audit_01.json
```

如果 ZIP 实际位于桌面，改为其真实路径。语料输入支持 ZIP/JSON 目录。按房间号去重和排序，分为60%拟合、20%验证、20%留出；对未识别发言保留未知状态，只有真实发言机会进入对应统计。旧实战曾被用于历史诊断，因此不是全新盲测。公开前缀的固定他人实票反事实仅用于赛后诊断，不是重新运行真人或真实 LLM；不能估计完整真实胜率。未经授权不复制50局原文和个人信息到安装包。实战原 ZIP 由用户自行保留。

## 7. 文件及复验

- `arena/`、原V2.1测试、`README_ARENA.md`、`config/field_model.json`：逐字节保留。新增 `contextual_signals.py`、`contextual_good.py`、`tests/test_v311.py`，修订 `arena_lab/` 及 `tests/test_lab3.py` 的新模式测试入口。
- `TEST_REPORT.md`：范围、数据、独立种子、缺陷、验收结论。`evidence/`：实际报告、源清单、回放分支样例和复现脚本；仅供离线分析。
- `MANIFEST.json`：除自身之外的包内文件SHA256及大小；安装核验。`TRAINING_ROLLBACK.txt`：训练场精确撤回说明。
- 复验：`& $py -m unittest discover -s tests -v`；`& $py -m arena_lab smoke --mode l4`；`& $py -m arena_lab smoke --mode stress`；`& $py -m arena_lab smoke --mode l4-v31`；`& $py -m arena_lab smoke --mode stress-v31`。
- 旧 L1/L2/L3 兼容性复验需原 V2.1 解压目录；使用两次相同 Python 运行 evidence/legacy_replay.py（mode seed count report），从各自目录执行并将其目录置于 PYTHONPATH；比对报告完整 SHA 行。coverage_eval.py 参数为 mode seed count report，从新训练场目录运行，PYTHONPATH 为当前目录。工具不会自动执行/更改原正式 Agent。

## 8. 最终复验原件
`evidence/runs/`为本轮日志、退出码、原始结果；`release-summary.json`和`freeze.json`绑定证据/源码；`history_v31/`和`references/`仅为历史研究，不参与安装策略。研究harness保留本次实际Linux路径，复现时先从原ZIP重建对应目录、恢复快照/依赖并使用新输出目录；不直接覆盖已有实验JSON。旧V3.1仅作对照，不建议安装。详见 `evidence/REPRODUCE.md`。
