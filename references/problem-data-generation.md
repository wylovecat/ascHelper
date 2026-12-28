# 功能 3 参考：用 DataMaker 生成有强度的题目测试数据

> 依据：2026-12 算法四批量重建试点（82 题中先完成 24 题）沉淀出的流程。
> 实际落地脚本：`scripts/gen_data.py`（单题入口）；本地 DataMakerHelper 仓库提供
> LLM、规划、生成/校验、对拍、杀伤率与质量门禁。

## 1. 目标与边界

- 输入：题面 `statement.md`、样例（`1.in/1.out` 目录或题面中的样例代码块）、
  时限；需要特判时加 `--special-judge`。
- 输出：只保留**可重建源码**：`gen.cpp`、`std.cpp`、`validator.cpp`（SPJ 时
  `checker.cc`）、`brute.cpp`、`plan.json`，以及验证摘要 `rebuild.json`。
- 不保存完整 `.in/.ans`：完整数据在验证阶段由本地 DataMaker 工作区临时生成，
  需要时按源码重放；不要把完整测试数据放进云同步盘。
- 外部权威真题（NOIP/CSP/NOI/IOI/USACO/GESP/蓝桥杯等）保留原始完整数据，
  不替换为样例；只对自建/课程题做样例化与重建。分类不确定时先标记待确认，
  在确认前不改站内数据。
- 本流程只有本地读写和 OJ/站点读操作；**不向 OJ 上传/替换数据**，除非用户明确要求
  并在完成还原验证之后。

## 2. 为什么不能只保留旧的 `gen.cpp` / `std.cpp`

旧生成器可能只覆盖了很弱的随机点，旧标程也可能有边界/溢出错误；重建时一律
从题面和样例重新生成：

1. **标程 `std.cpp`**：重新写 C++17 标程，跑全部样例自检；失败带诊断让 AI 修复，
   最多 3 轮。不沿用旧标程，但旧源`.cpp`归档（默认 `~/.config/asc-helper/problem-data-legacy/<题号>/`）。
2. **测试点规划**：AI 归纳数据范围约束、边界、题型特征、常见错解和测试点策略；
   有部分分时生成子任务。子任务序号必须 ≤ 测试点策略总数，越界则去掉 `subtasks`，
   防止分组校验误杀整批测试点。
3. **错解军火库**：按规划生成 3–5 个典型错解代码，用来度量数据强度（杀伤率）。
4. **生成器 / 校验器 / 对拍解**：生成 `gen.cpp`、`validator.cpp`、`brute.cpp`
   （SPJ 加 `checker.cpp`），编译失败自动带编译器诊断让 AI 修复；最多多轮。
5. **主流程 + 验证**：
   - 主流程逐点生成 → 校验器复核 → 标程在时限内产出答案；
   - 样例逐字节/逐行核对；
   - 暴力对拍（`brute`）：检查标程与暴力解答案是否一致；
   - 杀伤率（`kill`）：每个错解能否被某个测试点击败（目标 100%，未全杀记录待补强）；
   - 质量门禁（DataMaker `quality_gate`）：生成/校验/标程失败、有效测试点不足、
     对拍不一致、样例未过等都会阻断。
6. **结果落盘**：仅把生成器源码复制到 `<out>/generator/`，摘要写 `<out>/rebuild.json`；
   输出全部为本地文件。

## 3. 安装与依赖

- Python ≥ 3.10；本仓库 `scripts/gen_data.py` 只用标准库启动，实际流水线调用本地
  `DataMakerHelper`（`backend.core.llm / prompts / compiler / workspace`）。
- `DATAMAKER_HOME`：DataMakerHelper 仓库路径；未设置时默认找与 ascHelper 同级的
  `../DataMakerHelper`，也可用 `--dmh`。
- `MAGPIE_GATEWAY_KEY`（或 `DMAKER_LLM_API_KEY`）：兼容 OpenAI 的网关 key；
  也可放在 `~/.dsh/.env` 的 `MAGPIE_GATEWAY_KEY=...`。
- `DMAKER_LLM_BASE_URL`：默认 `http://127.0.0.1:3425/v1`。
- `DATAMAKER_PYTHON`：DataMakerHelper 虚拟环境 Python；未设置时优先用
  `<dmh>/.venv/bin/python` 或 Windows 的 `.venv/Scripts/python.exe`。

## 4. 模型选择与稳定性

- 主模型：`auto/deepseek-v4.1-flash`（Magpie 网关上名称为 DeepSeek V4.1 Flash OCG）。
- 失败备选：`neartoken/deepseek-flash`。
- 主模型失败后进入 180s 冷却，期间后续调用直接走备选；冷却结束恢复主模型。
  每次调用前后记录实际使用模型（日志 `（model）`）。
- DataMaker 的 `backend/core/llm.py` 统一带 `User-Agent: cli`，避免被上游按
  `Python-urllib` 默认 UA 拦截。

## 5. 两种执行模式与命令

### 5.1 当前会话 agent 驱动（对话中优先，使用当前会话模型）

由当前会话的 agent（当前所用模型）自己读题、写 `std.cpp / plan.json / gen.cpp /
validator.cpp / brute.cpp`；CLI 只做本地工作区准备、编译、主流程/对拍/杀伤率和质量门禁，
**不调用外部 LLM、不需要 `MAGPIE_GATEWAY_KEY`**。

```bash
cd /home/wyao/GitHub/ascHelper

# ① 准备：建工作区、导入题面与样例
python3 scripts/gen_data.py --phase prepare --code A0645 \
  --statement "/path/to/statement.md" --samples "/path/to/samples" \
  --out "/path/to/out/A0645" --time-limit 1000

# ② 当前会话模型写源码到：
#    <out>/agent/std.cpp、plan.json、gen.cpp、validator.cpp
#    （优先再写 brute.cpp；SPJ 题必须写 checker.cpp）
#    参考 DataMaker prompt：backend/core/prompts.py 与本文件第 8 节

# ③ 本地验证（不调用外部模型）
python3 scripts/gen_data.py --phase check --code A0645 --out "/path/to/out/A0645"
# 失败时看输出诊断，在会话内改 <out>/agent/ 源码后重复 ③
```

- `--phase prepare` 只写工作区/`agent_task.json`，不覆盖 `<out>/agent/` 中已有源码。
- `--phase check` 会把 `<out>/agent/` 源码同步到 DataMaker 工作区并运行验证；
  通过后写 `<out>/generator/` 与 `<out>/rebuild.json`。
- `--json`：最后输出结构化结果供 agent 解析；退出码 `0` 质量门禁通过，`1` 未通过。

### 5.2 headless 自动流水线（批量/无人值守，可用 CLI 调用网关模型）

```bash
python3 scripts/gen_data.py \
  --code A0645 --statement "/path/to/statement.md" --samples "/path/to/samples" \
  --out "/path/to/out/A0645" --time-limit 1000
```

- 自动模式会通过网关按顺序调用 `auto/deepseek-v4.1-flash` → `neartoken/deepseek-flash`
  （主模型失败冷却 180s），需要 `MAGPIE_GATEWAY_KEY` 与网关可达。
- 题面里已有「样例输入/输出」代码块时可省略 `--samples`，脚本自动解析。
- `--special-judge`：需要 checker 判分（答案不唯一）时使用。
- 返回码：`0` 质量门禁通过；`1` 返回了结果但质量门禁未通过。

批处理（如按讲次重建算法四题单）可在外层按题号循环调用本命令；`rebuild.json`
中 `quality_gate.ok=true` 的题可跳过，未通过的题记录诊断并在修好后重试。

## 6. 验收标准（强数据 checklist）

- [ ] 题面样例全部通过；
- [ ] 约束覆盖：最小值/最大值/边界、特殊结构、随机大点均有测试点；
- [ ] 校验器（validator）全部通过，生成器数据严格满足题面约束；
- [ ] 标程全部点在时限内，最大用时建议 ≤ 70% 时限；
- [ ] 对拍暴力解一致（暴力超时跳过不算不一致）；
- [ ] 杀伤率尽量 100%（常见错解被至少一个测试点击杀；存活错解记录到后续补强）；
- [ ] 质量门禁 `quality_gate.ok = true`，无生成失败/标程失败/样例失败/对拍不一致；
- [ ] 子任务分组正确（若保留 `subtasks`，点序号不越界且约束嵌套正确）。

## 7. 常见坑

- 只保留 `gen.cpp` 不够：产出 `.ans` 必须有 `std.cpp`；SPJ 还要 `checker.cc`，
  testlib 依赖由 DataMaker 打包/编译时提供。
- `gen.cpp` 要可复现：使用固定参数/种子；避免时间、随机设备等不可复现来源。
- 重建的数据不会与原 OJ 数据逐字节一致，目标是「可重建 + 强数据」；原数据清单
  （文件名/大小/时间）在备份元数据中留档，验证通过前不要删除旧数据。
- 杀伤率 80% 的题（如 `A0500`、`A0648`）质量门禁可以过，但属于待补强；可后续
  用 DataMaker 强化测试点后再跑 `kill`，不要当作 100% 强数据直接宣称。
- T 码（班测题）可能没有既有 DataMaker 工作区，流程会新建工作区，正常处理。
- 批量跑时若模型超时/限流：依赖冷却 + 备选模型，不要手工改旧源码为「已生成」。


## 8. 会话内 agent 驱动时的生成约定（摘要）

详细提示词以 DataMakerHelper 的 `backend/core/prompts.py` 为准；当前会话 agent 可按以下结构生成：

- `std.cpp`：C++17 完整程序，从 stdin 读、stdout 写，先用全部样例自检。
- `plan.json`：至少包含
  `{"constraints":[...],"analysis":"...","specialJudge":false,"timeLimitMs":1000,
    "wrongSolutions":[{"name":"短名","issue":"为什么错","approach":"实现要点"}],
    "subtasks":[{"name":"subtask1","score":30,"points":[1,2],"dependsOn":[]}],
    "testPoints":[{"name":"短名","purpose":"击破什么","targets":["错解名"],
      "strategy":"构造方法","genArgs":"--n=100 --mode=random","count":1}]}`；
  子任务 `points` 是 1-based 策略行号（不超过 `testPoints` 行数），没有部分分可省略 `subtasks`；
  错解可同时附 `"code":"```cpp..."`（或 `"code":"#include..."`）供杀伤率评测。
- `gen.cpp`：testlib 生成器，`registerGen(argc, argv, 1)`，解析 `opt<int>/opt<string>` 参数，
  覆盖规划中全部 `genArgs`；固定种子/参数可复现。
- `validator.cpp`：testlib 校验器，`registerValidation`，按题面约束与 `--group` 校验；
  不输出调试信息。
- `brute.cpp`：与 std 输出格式一致的正确但较慢解法（用于对拍）；确实写不出可写 `// NO_BRUTE`。
- `checker.cpp`：仅 SPJ 需要，testlib `registerTestlibCmd`，严格校验输出格式与最优性。
