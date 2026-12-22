# Arena Lab V3.3 · 六人狼人杀多智能体训练场

本仓库是以**原始完整 V3.3 训练场**为基础整理的 GitHub **候选发布版**，保留原先完整的 `v32/` 工程和 `arena_strategy` 五大研究模块，并非此前21KB的精简裁判。

⚠️ **尚需公开授权审查。** 不建议不加检查地直接上传整个目录。真实票向衍生数据虽已去除姓名、房间编号、时间与发言，但仍需核对赛事平台的数据再发布权限；E11/S6C样例及其他第三方源码需完成许可核查。

## 最短启动方式

安装 Python 3.9+，在仓库根目录运行：

```bash
python -B VERIFY_PUBLIC.py
```

不需要 API Key，不请求真实模型，执行本机离线回归、生成冻结计划、审计现有模拟报告。

真正生成三局免费模拟比赛及回放：

```bash
python -B examples/run_local_game.py --games 3 --out output/demo_games.json
```

手工执行：

```bash
# Linux / macOS
PYTHONPATH=.:v32 PYTHONHASHSEED=0 python -B -m unittest discover -s tests_v33 -v
PYTHONPATH=.:v32 python -B -m arena_strategy plan --seed 20261222 --count 1 --out /tmp/v33-plan.json
```

Windows 运行推荐直接调用上述 `VERIFY_PUBLIC.py`，不必手动设置环境变量。

## 训练场的核心

- `arena_strategy/field.py`：从真实局面构造训练/回放观察（真实原始文本不公开）。
- `arena_strategy/bench.py`：固定种子、统一对手和新旧策略配对。
- `arena_strategy/replay.py`：同一合法信息前缀的离线回放评估。
- `arena_strategy/gate.py`：审核失败/成功和统计门控。
- `arena_strategy/__main__.py`：Field、Plan、Bench、Replay、Gate 统一 CLI。

## 数据交付

- `data/latest_anonymized/`：从最新归档筛出的594局狼人杀、全部5,169条投票事件（按游戏分组、匿名座位号）；所有玩家账号、发言原文和精确时间被删除。**这不是投票前信息快照，不能直接把终局结果喂给在线策略。**
- `data/historical/`：V3.3和M5研究阶段已完成的聚合统计，包括旧训练、验证、历史留出和学习机会审计。
- `evidence/v33/bench/` 等：V3.3模拟评测的完整原始裁判回执；`evidence/v33/field/` 为合成数据替代夹具，不能复算私人真实日志。

原始 V3.3 研究具有清晰可追溯的冻结快照和19项单测；其策略门控历史结果为 `NO_GO_OR_INSUFFICIENT`，不能把它称为上线收益已证明。

完整来源、运行限制及 GitHub 发布前注意事项见 `docs/`。

原始 V3.2 历史回执中的可识别房间编号和实际发言已从公开候选版中移除，仅保留本地生成的模拟比赛结果。原版指纹验证需使用你自己保存的未修改存档。
