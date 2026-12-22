# 六人狼人杀本地训练场

把 ZIP 解压到一个新文件夹，在 Windows 文件资源管理器的地址栏输入 `powershell` 并回车。运行需要 Python 3.9 或更新版本。离线模式只用标准库。

## 跑一局并生成回放

```powershell
py -m arena play --seed REDACTED_ID --replay replay.json
```

`seed` 控制发牌、夜间商讨发起人和机器人随机选择。同一种子与规则策略可以重放同一局。结束后，`replay.json` 可用记事本打开。回放包含裁判全局底牌、事件接收者和每次动作提交值，仅用于本地复盘。Agent 决策只收到自己的角色、合法动作和按座位投递的事件。

## 训练和比较

```powershell
py -m arena train --output arena_training.json
py -m arena compare --candidate arena_training.json --seeds 24 --report comparison.json
```

训练从规则策略的参数网格中选候选，包括公开归票权重、报验权重、发言承诺权重和狼队是否悍跳。每个候选轮换六个座位，对阵多种规则配置，上一代的最佳配置会加入下一代对手池。独立的留出种子和至少一种训练未见过的对手配置用于最终评测。报告分别给出各角色胜率、非法动作数、四角色等权胜率及按种子成组重采样的区间。

`candidate_profile` 是训练找到的方案。只有留出集提升区间下界高于零、且候选没有非法动作时，`profile` 才更新为候选。否则 `profile` 继续指向基线。若要手工试验未通过筛选的候选，可以复制它的键值到单独的 JSON 文件，再用 `compare --candidate` 指定该文件。示例结果见 `demo_training.json`。

## 接入你现有的 Agent

在 `David_Mattiness` 项目根目录启动一份**专门用于训练**的本地服务。它沿用你已有的依赖与模型环境变量。

```powershell
py werewolf/app.py
```

在训练场目录的另一个 PowerShell 窗口执行：

```powershell
py -m arena play --agent 2=http://127.0.0.1:7860 --replay agent_replay.json
```

这里让本地 Agent 坐 2 号，其余五席由规则 Agent 补齐。也可以用同一副牌轮换六个座位，比较实际 Agent 和规则基线：

```powershell
py -m arena compare --candidate-agent http://127.0.0.1:7860 --seeds 1 --report agent_compare.json
```

如果你分别启动了旧版与新版，可以额外指定 `--baseline-agent http://127.0.0.1:7861`。同一局中每个模型席需要独立服务，可重复传 `--agent` 为不同座位指定不同端口。训练场每局首次调用 `/agent/init` 重置席位服务，经 `/agent/perceive` 投递该席可见消息，再通过 `/agent/interact` 读取 `result`。接入启用了远端模型的服务会按配置调用模型和消耗额度。

## 口径

裁判按日志使用 2 狼、2 民、1 预、1 巫，最高票并列无人出局，人数追平或四昼夜到期判狼胜。女巫每夜最多一种药。公开投票采用全部收齐后公布的口径。六人规则用了两个本地约定：狼队发起方提交无效目标时按空刀处理，夜间结算已触发终局时直接公布结果。身份牌附加分、匹配排名和线上重试调度位于当前训练范围之外。自动训练只搜索本地规则策略参数，接入的模型服务仍用它自己的参数。

用 `py -m unittest discover -s tests -v` 可以跑裁判、交叉评测和 HTTP 接口测试。

## 参考方向

- [Google Werewolf Arena](https://github.com/google/werewolf_arena) 提供组合对战和回放的参考。
- [AvalonBench / Strategist](https://github.com/jonathanmli/Avalon-LLM) 提供规则对手、自博弈和策略搜索的参考。
- [OpenSpiel](https://github.com/google-deepmind/open_spiel/blob/master/docs/intro.md) 的信息状态与玩家观察分离，适合做隐藏身份的模拟边界。
- [MaKTO 论文](https://papers.nips.cc/paper_files/paper/2025/hash/9d276b0a087efdd2404f3295b26c24c1-Abstract-Conference.html) 提供从多种对手的对局轨迹筛偏好样本的后续训练思路。

## V2.1 新模式（实验候选）
原 `play` 和 `compare` 默认 L1，不改变原裁判规则与 RuleBot 决策。终局消息补投及不确定回执失效处理适用于全部模式。
- `--mode l1`：旧基准，支持原 `--profile`。
- `--mode l2`：固定种子生成异质对手，含 reasoner、auditor、deceiver、tactician、baseline。
- `--mode l3`：泛化评测原型，包含 skeptic 和不同组合，不是真正独立留出对手；暂不作为发布依据。
- `play --mode l2 --style auditor`：同类型对手专项；其他可选 reasoner/deceiver/tactician/skeptic。默认 mixed。
- `--agent-tag`、`--model-tag` 只记录负责人提供的非敏感版本标签，不独立验证服务端实际版本；实际运行配置仍需日志。
- `compare --mode l2 --candidate-agent ... --baseline-agent ...`：相同种子轮换六席、固定对手组合，每个种子两版本合计12局真实模型调用；低资源时不要不经授权直接运行。
- `--replay` 输出增加 arena 源码指纹/模式/对手及 decision_metrics；原裁判 JSON 核心字段保留。指标为公开语义解析代理，不等同实际隐藏信息泄漏或真实模型超时次数。
- 纯机器人 `train` 仍然只搜索旧 Profile 权重，不自动训练真实 LLM，也不自动提升 L2。L2 是压力测试候选，尚未证明整体实力提升。
