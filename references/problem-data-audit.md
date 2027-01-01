# 功能 5 参考：题目数据强度审计（原数据 / 新数据）

> 依据 2026-12 至 2027-01 六门课程 + 两份 27 寒题单（算法四/六/七/八、
> S 组集训队一期/二期、27 寒 C++ 综合实战、27 寒算法三专题）批量审计沉淀。
> 入口脚本：`scripts/audit_strength.py`（本地评测复用 DataMakerHelper 的
> compiler/runner/compare_outputs）；本流程只读爱思创与 OJ，不写站点数据。

## 1. 目标与边界

**回答的问题**：

1. 爱思创原测试数据是否偏弱：是否放过了错误 AC、或 AC 在合法新数据上超时/RE；
2. 本地新造数据是否偏弱：历史错误代码能否通过新数据；
3. 爱思创原数据是否与题面/validator 冲突、含非法输入（如重边、编号重复、
   `k>n`、格式不符）或原判记录与数据不一致；
4. 哪些题需要人工复核、哪些题应补强测试点、哪些题属于“历史 WA 代码实际正确”。

**只读/礼貌约束**：

- 爱思创请求必须走 `scripts/asc_api.py` 的 `AscClient`（单会话、统一节流 0.18s、
  出错退避）；**不要自己另写 requests/curl 连点**，不要提交代码/改题/探测 OSS 桶；
- 凭据只用本地 `~/.config/asc-helper/auth.json` / `ASC_AUTH_JSON`，
  不写入报告、缓存或同步盘；
- 原测试数据只有 `/api/getProblemOjDto` 返回的 `testCase` 直链可直接下载；
  **可下载率通常只有 20%~50%**，拿不到就记录 `not exposed by public API`，
  不做绕过；
- 审计缓存（提交代码、原数据 zip、编译产物）放本地 DataMakerHelper `.work/` 或
  `~/.config/asc-helper/audit/`，**不要放进云同步盘**；
- 旧数据仅作旁证：即使下载到原 zip，也可能与当前题面不符（实测见过原 zip
  是别的题数据、缺首行 `n`、编号重复、`s==t`、`k>n` 等）。

**官方真题口径**：官方真题仅限 NOIP/CSP/NOI/IOI/USACO，跳过审计；其余来源
（GESP、蓝桥杯、海淀区、爱思创、其他/未知）均为自制题，纳入审计。

## 2. 前置条件与目录

1. 本地有 OJ 备份目录（如 `0x1800_OJ备份`），包含：
   - `<课程>/_清单.tsv`（列至少 `code,title,category,status`）；
   - `<课程>/题目/<code>/meta.json`、`statement.md`、`samples/`。
2. 本地有 DataMakerHelper：
   - `data/problems/<code>/` 有重建后的 `tests/` 或 `tests-archive/`、
     `std.cpp`、`validator.cpp`、`brute.cpp`、`plan.json`；
   - compiler/runner 在 `backend/core/` 中可用。
3. 已登录爱思创：`python scripts/asc_api.py login`（或配置 `ASC_AUTH_JSON`）。
4. 先确认 `asc_api.py whoami` 有教师身份；缺凭据时脚本直接提示登录，不要猜密码。

审计工作目录与报告目录：

- 缓存/运行目录：`<dmh>/.work/asc-audit-<course>/`（默认；可 `--work-dir` 指定），
  包含 `cache/map.json`、`cache/submissions/<code>.json`、`cache/dto.json`、
  `asc_original/<code>/`、`eval/<code>.json`、`run/<code>/<ac|wrong>N/` 等；
- 报告目录：`<backup-root>/_审计/<course>/`（默认；可 `--report-dir` 指定），
  输出 `summary.tsv`、`findings.md`、`findings_detail.tsv`、`triage.tsv`、
  `orig_eval_summary.json` 以及最终 `_审计报告.md`、`_原数据偏弱增强清单.md`、
  `_增强记录.md`。

## 3. 脚本阶段（`scripts/audit_strength.py`）

```bash
cd ascHelper
python scripts/audit_strength.py map   --course 算法八 --backup-root /path/0x1800_OJ备份 --dmh ../DataMakerHelper
python scripts/audit_strength.py fetch --course 算法八 --backup-root ... --candidates 8
python scripts/audit_strength.py orig  --course 算法八 --backup-root ...
python scripts/audit_strength.py eval  --course 算法八 --backup-root ... --dmh ../DataMakerHelper
python scripts/audit_strength.py report --course 算法八 --backup-root ...
python scripts/audit_strength.py triage --course 算法八 --backup-root ... --dmh ../DataMakerHelper
python scripts/audit_strength.py orig-eval --course 算法八 --backup-root ... --dmh ../DataMakerHelper
# 或者：python scripts/audit_strength.py all --course 算法八 --backup-root ...
```

阶段说明：

| 阶段 | 做什么 | 产物（在审计工作目录，除 report 在报告目录） |
|---|---|---|
| `map` | 题号找爱思创题目：`/questionTk/getPage` 按题号/题名搜，`displayId` 精确匹配；记录 `not_found` | `cache/map.json` |
| `fetch` | `/studentsSubmitTk/getPageByTkIdT` 抓提交（最多 100/页，翻前几页/中间页/末页）；每用户最多取 2 条、均匀抽样；`cluster_pick` 按代码相似度聚类取 AC/WA 代表；`/studentsSubmitTk/getOneBySubId` 取源码；`/api/getProblemOjDto` 取 `testCase` | `cache/submissions/<code>.json`、`cache/dto.json` |
| `orig` | 仅当 DTO 给出 `testCase` 时下载 zip，安全解压到 `asc_original/<code>/`，记录 `orig_meta.json` | `asc_original/<code>/` |
| `eval` | 用 DataMaker `compiler/runner/compare_outputs` 把 AC/WA 代表代码在本地新数据与（若有）原数据上逐测试点评测 | `eval/<code>.json` |
| `report` | 汇总 `summary.tsv`（每行一道题、flags、统计）与 `findings.md` / `findings_detail.tsv` | 报告目录 |
| `triage` | 对 `AC_FAILS_NEW`/`WRONG_PASSES_NEW` 的失败点跑 validator/std/brute、统计历史 AC 代码投票，分类 `triage.tsv` | 报告目录 `triage.tsv` |
| `orig-eval` | 用本地 validator/std 复核下载到的原测试数据（validator 通过率、std 答案匹配率、首个失败原因） | 工作目录 `orig_eval_summary.json` |

注意：

- `fetch` 候选数默认 `--candidates 8`（也可 `AUDIT_CANDIDATES`）；之前一次拉 16 条
  在课程题量大时会超时，8 条足够做代表样本；中途超时可重跑，`cache/` 已按题保存；
- 已被审计过/跨课程重叠的题目，可把旧工作目录的
  `cache/submissions/<code>.json`、`asc_original/<code>`、`map.json` 片段复制过来复用；
- `eval` 评测原数据只在 `orig` 已下载时才会进行；无原数据问题时 `orig_tests=0`。

## 4. `report` 的 flags 与 `triage` 的分类

`summary.tsv` 关键 flags：

- `AC_FAILS_NEW`：历史判 AC 的代表代码在本地新数据失败（WA/TLE/RE）；
- `WRONG_ALL_KILLED`：抽到的历史 WA 代表全部被新数据击杀（理想）；
- `WRONG_PASSES_NEW`：部分历史 WA 代码能通过新数据（新数据偏弱候选）；
- `AC_FAILS_ORIG`：历史 AC 代码在下载到的原测试数据上也失败；
- `WRONG_PASSES_ORIG`：历史 WA 代码能通过原测试数据（原数据偏弱证据）；
- `NO_SAMPLE`：无历史 AC/WA 样本（如新题/隐藏题/映射失败）。

`triage.tsv` 分类（自动，需结合人工判断）：

| classification | 含义 | 后续动作 |
|---|---|---|
| `原数据偏弱_错误AC实现被原数据放过` | 失败输入合法、std/brute 正常，且其他历史 AC 支持新答案；历史 AC 代码确有漏洞 | 计入原数据偏弱清单 |
| `原数据偏弱_AC在新数据超时` | 新数据合法、std 正常、历史 AC 在新数据 TLE（原数据规模/深度不足） | 计入原数据偏弱（性能/深度不足） |
| `原数据偏弱_AC在新数据TLE/RE` | 同上，RE 或超时 | 计入原数据偏弱（注意排除内存限制差异） |
| `新数据偏弱_原判错误代码通过新数据` | 原判 WA/RE 的历史代码在新数据上 AC | 进入增强流程或人工复核 |
| `历史AC全部不支持新答案_需人工核对新数据或题面边界` | 失败点的所有历史 AC 代码都不支持本地答案 | 优先人工核对（可能是格式差异/new bug/题面边界），不要直接判定 |
| `新数据输入非法/校验器边界不清` | 新数据被本地 validator 拒绝 | 修新数据/validator |
| `新数据标程异常_需核对` / `新数据暴力异常_需核对` | std/brute 在该点不一致或出错 | 修 std/brute/数据 |
| `样本不足_需人工核对` | AC 样本太少/无匹配 | 人工核对 |

## 5. 人工核对规则（关键，别机械照搬分类）

对每个 `历史AC全部不支持新答案`、`WRONG_PASSES_NEW`、原数据异常，先读：

1. 失败点的 `local_ans`、生成器/validator/std/brute 源码；
2. `cache/submissions/<code>.json` 中该 `subId` 的完整源码；
3. 题面 `statement.md` 约束（范围、输入格式、输出格式、多解/浮点/前导零等）。

**常见“非新数据偏弱”情形（不要伪造测试点）**：

- 仅行尾空格、CRLF、前导空格、全角空格、末尾换行差异（按判题口径/token 比较实际一致）；
- 历史代码逻辑实际正确（多解输出、并列排名、整数表达式等价等），穷举/随机/最大合法
  数据均与 std/brute 一致；
- 历史代码复杂度在合法上界内不超时（如 `O(N^2)` 但 N≤10000，实测 <1s）；
- 平台判 WA 但按当前题面代码实际正确（可能是旧题面/格式口径变化）。

**常见“新数据本身有 bug”情形（要修生成器/数据）**：

- 题面是单组数据，但生成器把多个样例/多组数据拼进了一个测试文件
  （实测 `A0991`：历史 AC 全部只读一组而失败；修正为单组后重新 `relearn`）；
- validator 拒绝但 generator 仍产出违规值（如 `n=0`、`m>上界`、长度/坐标越界）；
- generator 与 validator 对“合法数据范围/是否允许重复/是否允许重边”口径不一致；
- 新数据含多解题/输出格式特例（如前导零、小数位保留）而 std/brute 实现错。

**常见“原数据偏弱/异常”判断**：

- 原数据 validator 全部/部分拒绝，但 std 与答案完全一致：可能是尾随空格/CRLF/缺末行
  换行（记录为格式/尾随空白差异），也可能是真违规（重边、编号重复、`s==t`、`k>n`、
  `a_i` 越界、缺少首行 `n`、原 zip 是别的题数据）——需看原始输入样本与题面；
- 历史 AC 代码在合法新数据上 WA/TLE/RE，而其他 AC 通过：通常说明原数据放过了
  该错误实现；将代码与失败 case 写入 `_原数据偏弱增强清单`；
- 原判 WA 代码通过原数据：也是原数据偏弱证据（记录 `WRONG_PASSES_ORIG`）；
- 个别 AC 代码在本地因内存上限 RE，而原数据也 RE：记录为“内存限制口径/边界需核”，
  不要一股脑归入原数据偏弱。

## 6. 新数据偏弱增强流程

对 `WRONG_PASSES_NEW` 的每道题：

1. **定位代码**：从 `triage.tsv` 取 `subId`，在
   `<audit>/cache/submissions/<code>.json` 的 `wrong_reps` 找完整源码；
2. **验证是否真有漏洞**：写小输入或跑 brute/std 对比；不能只看“原判 WA”；
3. **合法击杀**：
   - 修改该题 `agent/`（或课程备份 `题目/<code>/agent/`）里的 `gen.cpp` / `plan.json`
     （必要时更新 `std.cpp`/`brute.cpp`/`validator.cpp`）；
   - 新增的测试点必须严格满足题面约束；
   - 把历史错误代码加入 `plan.json` 的 `wrongSolutions`（若原来已有则保留）；
   - 运行 `python scripts/gen_data.py --phase check --code <code> --out <题目目录>`
     （或备份工具里的 `rebuild_problem.py --course <课程> --phase check <code> --force`）
     直到 `quality_gate.ok=true`、crosscheck 一致、kill 100%；
4. **重跑审计**：对改动题执行
   `audit_strength.py eval --codes <code> --force` → `report` → `triage`；
   确认 `WRONG_PASSES_NEW` 消失，并在 `_增强记录.md` 写明：
   题号、历史 subId、漏洞原因、新增测试点、tests/kill/gate 结果；
5. **复核为非新数据偏弱**：在 `summary_final.tsv` 标注
   `非新数据偏弱_历史WA代码实际正确/格式差异`，并写明验证方式（穷举/最大数据/格式归一化），
   不改数据、不伪造测试点。

## 7. 原数据问题整理与交付物

每个课程目录建议产出：

- `summary.tsv` / `summary_final.tsv`（最终分级：通过 / 原数据偏弱-放过错误AC /
  原数据偏弱-AC性能/深度不足 / 原数据偏弱-原判WA代码通过原数据 / 新数据偏弱 /
  已增强_新数据偏弱已击杀 / 非新数据偏弱 / 原数据异常/边界需核）；
- `triage.tsv`、`orig_eval_summary.json`、`findings_detail.tsv`；
- `_原数据偏弱增强清单.md` / `.tsv`：逐题、逐 subId、失败 case、validator/std/brute/AC 投票；
- `_增强记录.md`：新数据偏弱的增强/复核记录；
- `_审计报告.md`：范围、可下载数、分类统计、原数据异常、题单解析说明。

跨课程全局汇总（如 `_审计/_原数据问题题目总览.tsv`）：

- 按题号去重，合并所属课程与讲次；
- 问题类型建议：`放过错误AC`、`AC性能/深度不足`、`原判WA代码通过原数据`、
  `原数据异常/边界需核`、`原数据与题面不符`、`原数据输入违规`；
- 备注保留：原数据 zip 异常、validator 与题面口径、记忆口径差异、人工核对结论。

## 8. 常见坑与性能

- 题单题号解析：
  - 中文题单常有 `1968` 这类缺 `A` 前缀的题号；按实际题号补全；
  - 常见错字/未标编号题：核对题名与 OJ/爱思创，不要直接把错号算进清单
    （实测 `A1345 连续偶数` 实际为 `A1346`；无编号“号码锁”无法建目录，需在报告说明）；
  - 题单重复题号去重（如 `A1121` 重复出现）；
  - 有些题不在 OJ 公开列表但可直连访问，有些只在爱思创有；两者都可通过
    `questionTk/getPage` + `questionTk/getDetailById` 取题面。
- `fetch` 前先跑 `map` 并确认 `not_found`；找不到的题不要硬猜 questionId；
- `fetch` 超时按题缓存续跑，别一次性 `--candidates 16`；
- `triage` 依赖 `eval/<code>.json` 中的 `run/<code>/acN/a.out`，不要手动删运行目录；
- 原数据 validator 的 EOLN 失败有时只是尾随空格/CRLF/无末尾换行；做一份
  “CRLF→LF、行尾空白清理”的归一化复核再判断是否真违规；
- 比较输出用 DataMaker `compare_outputs`，不要自己写 `==`（要兼容行尾空白/浮点等）；
- 修复数据后一定要重跑 `eval` 对应 code，别沿用旧 triage/summary；
- 不把完整 `.in/.ans`、提交源码拉进同步盘；缓存目录写进 `.gitignore` 或放工作区外。
