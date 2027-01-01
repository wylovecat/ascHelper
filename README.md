# asc-teacher-helper（爱思创教师助手 skill）

辅助爱思创（[aisichuang.net](https://www.aisichuang.net)）教师完成教学工作的 Agent Skill。
接口全部来自已记录的接口文档（`references/endpoints.md`）与本次补充的静态逆向记录
（`references/class-test-work-write-api.md`）。

## 当前功能

| # | 功能 | 说明 |
|---|---|---|
| 0 | 登录 / 首次登录 | 打开本机浏览器登录页，教师手动输入手机号和密码；保存凭据并继续原任务 |
| 1 | 布置班级课堂练习（班测）/ 家庭作业 | 按老师描述的时间定位班级 → 校正实际课次 → 创建班测/作业 → 加题（指定题号/题名，或自动参考同课程同讲的题）；可继承历史命名风格、写前防同名重复；支持口语时间段/口语课次筛选、邻近日期候选提示、一次生成并写入「课堂练习+作业」（`--kind both`）和 `--summary` 精简输出 |
| 2 | 增加复习题单（长假 / 学期末） | `--kind review`：额外创建一份家庭作业形式的复习题单；同课程已有复习题单则直接复用题目，否则从本班历史班测/作业中按讲次每讲抽 1~2 题（默认 2，`--per-lesson` 可调），优先抽课堂练习中的模板题，并记录每讲抽题来源与不足提醒 |
| 3 | 生成有强度的题目测试数据 | `gen_data.py`：当前会话模型按题面与样例生成标程、测试点规划、错解、生成器/校验器/对拍解；CLI 只做本地 DataMaker 准备、编译、主流程、对拍、杀伤率、质量门禁（不调用外部 LLM）；通过后只保留生成器源码与 `rebuild.json`，不把完整 `.in/.ans` 写进同步盘；官方真题仅限 NOIP/CSP/NOI/IOI/USACO 保留原始完整数据；其他来源（含 GESP/蓝桥杯/海淀区等）按自制题样化 |
| 4 | GESP 真题解析全流程 | `gesp.py`：从官方站点下载真题 PDF → PaddleOCR-VL 逐页解析 → 规整 GESP 标准卷面 Markdown → 当前会话模型补解析并用 `analysis-check` 校验参考程序/样例 → DataMaker 制作编程题测试数据并打包成站点扁平 zip → 生成 `analysis.typ` 并导出 PDF → 检查/上传缺失编程题（题号由用户指定）→ 上传整套 GESP 试卷（只读 plan 确认后 apply）；详见 `references/gesp-analysis.md` |
| 5 | 题目数据强度审计 | `audit_strength.py`：用爱思创历史提交（AC/WA 代表代码）对照本地重建的新数据与可下载的原测试数据，执行 map/fetch/orig/eval/triage/report/orig-eval；分诊原数据偏弱、原数据异常与新数据偏弱，输出 `summary.tsv`、`triage.tsv`、`orig_eval_summary.json` 与增强清单；只读爱思创/OJ，不伪造测试点；详见 `references/problem-data-audit.md` |

后续功能按使用需要追加。

## 目录

```
SKILL.md                              # Skill 入口（Agent 读这个）
skill.json                            # 清单（版本 / 关键词 / 资源 / 变更）
references/
  endpoints.md                        # 接口文档快照（源自 teacherHelper/docs/endpoints.md，2026-12-25）
  class-test-work-write-api.md        # 班测/作业 写接口补充（静态逆向 + 只读复核）
scripts/
  asc_api.py                          # 接口客户端（标准库；本机浏览器登录页 / 节流 / 错误分类）
  schedule.py                         # 班级时间匹配 / 课次推算（纯函数）
  assign.py                           # 功能 1/2 CLI：find-class / plan / apply / add-questions / list（--kind review）
  gen_data.py                         # 功能 3 CLI：用 DataMaker 生成有强度的题目数据（只留生成器源码）
  gesp.py                             # 功能 4 CLI：GESP 真题下载/OCR/规整/解析门禁/数据/Typst/上传
  audit_strength.py                   # 功能 5 CLI：题目数据强度审计（map/fetch/orig/eval/triage/report/orig-eval）
tests/
  fake_asc.py                         # 本地假站点（离线回归，不触达真实站点）
  test_assign.py                      # 业务主流程回归
  test_login_ui.py                    # 本机浏览器登录页的回归
  test_gen_data.py                    # 功能 3 样例解析/CLI 离线回归
  test_gesp.py                        # 功能 4 离线回归（fake 站点 + 真实 typst 编译）
  test_audit_strength.py              # 功能 5 纯函数/CLI 离线回归（不触达真实站点）
references/
  problem-data-generation.md          # 功能 3 流程、强数据验收口径、当前会话驱动与坑
  gesp-analysis.md                    # 功能 4 接口/卷面标准/OCR/Typst/数据/上传口径
  problem-data-audit.md               # 功能 5 审计流程、分诊分类、人工复核规则与增强流程
```

## 快速开始

```bash
# 1) 登录：打开本机浏览器登录页，手动输入手机号 + 密码；保存到 ~/.config/asc-helper/auth.json
python scripts/asc_api.py login

# 2) 按时间找班（也支持 --time 上午/下午/晚上、--lesson 14）
python scripts/assign.py find-class --date 2026-12-27 --time 13:30

# 3) 出方案（只读，不发写请求）
python scripts/assign.py plan --kind test --class-id 12851 --date 2026-12-27
# 课堂练习 + 作业一次出方案（--summary 精简输出，不展开落库模板）
python scripts/assign.py plan --kind both --class-id 11749 --date 2027-01-02 --time 08:30-11:30 --follow-ref-style --summary
# 额外复习题单：同课程有参考则复用，否则本班历史每讲抽 1~2 题
python scripts/assign.py plan --kind review --class-id 11749 --date 2027-01-02 --per-lesson 2 --summary

# 4) 老师确认后落库
python scripts/assign.py apply --kind test --class-id 12851 --date 2026-12-27

# 5) 功能 3：生成一套有强度的题目数据（当前会话模型生成，CLI 只做本地准备/编译/验证）
python scripts/gen_data.py --phase prepare --code A0645 \
  --statement /path/to/statement.md --samples /path/to/samples \
  --out /path/to/out/A0645 --time-limit 1000
# 由当前会话模型写 out/A0645/agent/{std.cpp,plan.json,gen.cpp,validator.cpp,brute.cpp}
python scripts/gen_data.py --phase check --code A0645 --out /path/to/out/A0645
```

功能 3 依赖本地 DataMakerHelper（`DATAMAKER_HOME`，或同级 `../DataMakerHelper`，或用 `--dmh` 指定）。`--phase prepare/check` 只做本地准备、编译和验证，源码由当前会话模型生成，**不调用外部 LLM**。详细流程与验收口径见 `references/problem-data-generation.md`。

# 6) 功能 4：首次配置与自检（其他用户先做这步；完整流程见 references/gesp-analysis.md）
python scripts/gesp.py setup --ocr-key-file ~/.config/asc-helper/keys/PP飞桨.txt --dmh ../DataMakerHelper
python scripts/gesp.py doctor
# 7) 功能 4：GESP 真题解析
python scripts/gesp.py download --year 2026 --month 9 --level 8          # 只列官方 PDF
python scripts/gesp.py download --year 2026 --month 9 --level 8 --apply --out work/26.09/pdf
python scripts/gesp.py ocr --pdf work/26.09/pdf/xxx.pdf --out work/26.09/ocr
python scripts/gesp.py normalize --input work/26.09/ocr/raw.md --out work/26.09/paper.md
python scripts/gesp.py validate --paper work/26.09/paper.md --mode draft
# 当前会话模型按标准补齐题干/选项/答案/解析；随后：
python scripts/gesp.py analysis-check --paper work/26.09/paper.md --compile
python scripts/gesp.py typst --paper work/26.09/paper.md --out work/26.09/analysis.typ --title "C++ 八级 真题解析" --date "2026 年 9 月"
python scripts/gesp.py data-prepare --paper work/26.09/paper.md --problem 1 --code A9086 --out work/26.09/T1
# 当前会话模型写 work/26.09/T1/agent/{std.cpp,plan.json,gen.cpp,validator.cpp,brute.cpp}，再：
python scripts/gesp.py data-check --code A9086 --out work/26.09/T1 --package
python scripts/gesp.py site-check --paper work/26.09/paper.md
python scripts/gesp.py update-problem --qid A9086 --statement work/26.09/T1/statement.md          # 修正已发布题面（plan；确认后 --apply）
python scripts/gesp.py upload-problem --statement work/26.09/T1/statement.md --data-zip work/26.09/T1/A9086_data.zip --qid A9086 --title "生成树计数" --out work/26.09/T1   # plan
python scripts/gesp.py upload-paper --paper work/26.09/paper.md --level 8 --year 2026 --month 9 --ref "T1=A9086,T2=A9087" --out work/26.09   # plan；确认后加 --apply
```

功能 5：题目数据强度审计（详见 `references/problem-data-audit.md`）：

```bash
# 需要 OJ 备份课程目录（含 _清单.tsv 与 题目/<code>/）和 DataMakerHelper
python scripts/audit_strength.py all --course 算法八 --backup-root "/path/0x1800_OJ备份" --dmh ../DataMakerHelper
python scripts/audit_strength.py map   --course 算法八 --backup-root "/path/0x1800_OJ备份"
python scripts/audit_strength.py fetch --course 算法八 --backup-root "/path/0x1800_OJ备份" --candidates 8
python scripts/audit_strength.py orig  --course 算法八 --backup-root "/path/0x1800_OJ备份"
python scripts/audit_strength.py eval  --course 算法八 --backup-root "/path/0x1800_OJ备份" --dmh ../DataMakerHelper
python scripts/audit_strength.py report --course 算法八 --backup-root "/path/0x1800_OJ备份"
python scripts/audit_strength.py triage --course 算法八 --backup-root "/path/0x1800_OJ备份" --dmh ../DataMakerHelper
python scripts/audit_strength.py orig-eval --course 算法八 --backup-root "/path/0x1800_OJ备份" --dmh ../DataMakerHelper
```

审计只读爱思创（单会话/节流/缓存），不提交代码、不改题、不探测 OSS 桶；原测试数据仅从
`/api/getProblemOjDto` 返回的 `testCase` 直链下载；缓存默认放 `<dmh>/.work/asc-audit-<course>/`，不进同步盘。

功能 4 的 OCR 默认走官方 PaddleOCR-VL 异步 Job API（`https://paddleocr.aistudio-app.com/api/v2/ocr/jobs`，模型 `PaddleOCR-VL-1.8`）。其他用户需先准备：Python 3.9+、`typst`、`g++`、DataMakerHelper（编程题数据阶段）、爱思创登录凭据、自己的 PaddleOCR/飞桨令牌。把令牌文件路径与 DataMaker 路径写入个人配置（不会把令牌明文复制进配置）：

```bash
python scripts/gesp.py setup --ocr-key-file /path/to/PP飞桨.txt --dmh /path/to/DataMakerHelper
python scripts/gesp.py doctor   # 检查 python/登录/OCR/typst/g++/DataMaker/中文字体，缺项给 hint
```

也支持环境变量 `GESP_OCR_API_KEY` / `GESP_OCR_BASE_URL` / `GESP_OCR_MODEL`。个人配置在 `~/.config/asc-helper/gesp.json`（chmod 600）。`upload-problem` 使用 `/api/admin/*` 接口，普通教师角色可能无权限，plan 会给出角色警告；`upload-paper` 默认只读 `plan`，**用户明确确认后才加 `--apply`**。下载只允许 `gesp.ccf.org.cn`。

跨平台命令说明：Windows 本机若 `python3` 指向失效的 WindowsApps 别名，请改用 `python`；Linux/macOS 通常直接用 `python3`（没有 `python` 时把示例里的 `python` 换成 `python3`）。

`login` 不带 `--phone` 时会启动只监听 `127.0.0.1` 的临时登录页并自动打开浏览器，提交成功后命令返回 JSON。`--no-open` 只打印地址（仍等待提交），`--timeout 秒数` 修改等待上限（默认 300）。在交互式终端首次直接运行 `assign.py` 且没有凭据时，也会自动打开登录页，登录成功后继续原命令；Agent 看到 `AUTH_REQUIRED` 或登录提示时，会先启动登录页。

`find-class` 支持口语时间段（`上午/下午/晚上/午班/晚班`）与 `--lesson N` 筛选；没有命中时会返回 `completed`、`suggestions`（同一天不同时间段/邻近日期/相近课程，带 `suggestDate` 与 `reason`）和日期歧义提示，Agent 应把候选交给老师确认，不自动改日期或班级。

没有指定题目时，`plan` 会自动从「同课程、已上过同一课次」的班级里找对应的班测/作业作参考；多个候选时优先名称明确同讲、其次与目标班同一时间段、再按日期最近，并在 `reference.sameTimeSlot` / `candidatesConsidered` 记录比较理由。
也可以 `--questions "A0647,A0655"` 指定题目，或 `--ref-class-id/--ref-test-id` 指定参考。
`plan`/`apply` 传 `--lesson N` 可校验老师口述课次，与推算不一致时在 `warnings` 和结构化 `ambiguity` 中提示；`--kind both` 一次生成/写入课堂练习和作业，单边失败时返回 `partial`、`results`、`failedKind`、`createdId` 供只续跑失败项。

增加复习题单用 `--kind review --class-id <ID> --date <日期>`：先在其他同课程班级的作业/班测中找名称含「题单/总复习/国庆复习/期末复习」或“复习且无讲次编号”的复习题单并复用题目（自动排除普通 `14_复习`，需要时用 `--ref-work-id` 显式指定）；没有参考时从本班此前创建的班测/作业按名称里的讲次分组，每讲按 `--per-lesson 1|2`（默认 2）抽题：先优先挑课堂练习（班测）里标题含“模板/模版”的模板题，不足名额再用最近作业优先、班测补的兜底顺序，全局去重。`reviewSelection.templateFirst=true`，`reviewSelection.lessons` 列出每讲抽到的题与来源，题目元数据含 `lessonNo/sourceKind/sourceId/sourceName/templateQuestion`。默认名称 `复习题单MMDD`，名称/描述、时间窗规则与家庭作业一致，可用 `--follow-ref-style` 继承参考名称/描述（显式参数优先）。复习题单允许在学期最后一讲或结束后创建。

课次先尝试用本班已有班测/作业名称里的讲次编号校正，自然周 `startTime + weeks` 只是名义值（节假日停课会让它偏大）；
结果看 `plan["progress"]` 与 `warnings`。证据不足会标 `needsReview`，不会猜课次或盲目写入。
老师要求沿用旧命名时，在 `plan/apply` 加 `--follow-ref-style`：仅继承选中参考项的名称、描述（班测还含 `testType`），
不继承时间窗；显式 `--name/--describe/--test-type` 优先。同班同类型已有同名时，`apply` 会在写入前停止；
确实要同名新建才加 `--allow-duplicate`。

默认可见期：班测和作业的 **主可见时间、答案可见时间各 2 年**。班测主可见从上课开始、答案从下课起算；
作业主可见从下课起算、答案从主可见结束起算。按自然年顺延并保留时分秒（2 月 29 日遇平年落到 2 月 28 日）；
需要单独调整时用 `--visible-start/--visible-end/--answer-start/--answer-end` 覆盖。

也可以不在终端登录，直接用环境变量：`ASC_AUTH_JSON` = 四个鉴权头的 JSON 字符串（或文件路径）；
`auth.json` 的格式与 `~/.probe/asc_auth.json` 一类短名格式都兼容（token/sid/csrf/role/id）。

## 回归

Windows 下用 UTF-8 模式运行（否则子进程可能按 GBK 解码 UTF-8 输出）：

```bash
PYTHONUTF8=1 python -m unittest discover -s tests -v
```

全部走本地 fake 站点（`tests/fake_asc.py`），不触达真实爱思创站点、不调用 DataMaker/AI。共 66 项（含 5 项登录页回归 + 4 项功能 3 离线回归），覆盖口语时间段/相对日期、邻近日期候选、课堂练习+作业 both、summary 精简输出、冲突引导、同时间段优先参考、复习题单的同课程复用/本班按讲抽题与写入，以及功能 3 的题面样例解析、样例目录读取与 CLI 帮助；
Windows 上已跳过 POSIX `0600` 权限位断言。

## 已知边界

- **写接口未真机实测**：`/teacher/addTest`、`/teacher/addClassTestList`、`/workTeacher/updateWork`、
  `/workTeacher/addTWorkTopic` 来自 2026-12-25 站点前端 bundle（`app.660efb50.js`）静态逆向；
  读接口与题型、`getClassTestList?testId=` / `workAllTopic` 等已只读复核。第一次使用请先拿一个班试。
- 课次是**记录校正式的估算**，不是站点权威课表：`schedule.estimate_progress` 从本班已有班测/作业名识别讲次编号
  （`schedule.lesson_no_from_name`，如 `13_树形DP2`），把最近记录日期（±7 天内）吸附到上课日，再顺推到目标日；
  没有记录时退回自然周，若同时超过 `classroomNum` 上限则标 `needsReview`，不判已结课也不猜最后一讲。
  依赖教师按既有习惯命名；证据不足时需显式核对并用 `--name`、`--questions/--ref-*` 出方案。
- 自动参考优先选同课程班“名称编号等于目标讲次且创建早于目标日”的记录；多个候选时按「同时间段优先 → 日期最近」排序，只有名称无法提供编号证据时才回退旧日期法。
- `find-class` 的 `suggestions` 只是提示，不会自动改日期/班级；日期口语词（本周六/下周六/裸周六）会给出歧义/跨年提示，仍需老师确认。
- 复习题单自动参考不会把普通第 N 讲作业（`14_复习`）当通用复习题单；需要时显式 `--ref-work-id/--ref-test-id`；`--kind review` 仅用于额外复习题单，允许 completed 班级创建是特性。
- `--follow-ref-style` 继承命名风格的参考项必须可读；`--allow-duplicate` 只应作为老师明确要求同名时的逃生口。
- 登录页只监听 `127.0.0.1`，并带有一次性路径 token；请勿转发地址。登录成功或超时后登录页进程会关闭。

## 注册到 DSH（可选）

把仓库目录放到（或链接到）DSH 的用户 skill 目录；等价于 `~/.dsh/skills/asc-teacher-helper`。
也可以在项目的 `.dsh/skills/asc-teacher-helper/` 放一份。

```bash
ln -s /path/to/ascHelper ~/.dsh/skills/asc-teacher-helper
```
