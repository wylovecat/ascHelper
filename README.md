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
| 3 | 生成有强度的题目测试数据 | `gen_data.py`：给定题面与样例，用本地 DataMaker 重新生成标程、测试点规划、错解、生成器/校验器/对拍解；跑主流程、对拍、杀伤率、质量门禁，通过后只保留生成器源码与 `rebuild.json`，不把完整 `.in/.ans` 写进同步盘；外部真题保留原始完整数据 |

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
tests/
  fake_asc.py                         # 本地假站点（离线回归，不触达真实站点）
  test_assign.py                      # 业务主流程回归
  test_login_ui.py                    # 本机浏览器登录页的回归
  test_gen_data.py                    # 功能 3 样例解析/CLI 离线回归
references/
  problem-data-generation.md          # 功能 3 流程、强数据验收口径、模型与坑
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

# 5) 功能 3：生成一套有强度的题目数据（会话内 agent 驱动，使用当前会话模型）
python scripts/gen_data.py --phase prepare --code A0645 \
  --statement /path/to/statement.md --samples /path/to/samples \
  --out /path/to/out/A0645 --time-limit 1000
# 由当前会话模型写 out/A0645/agent/{std.cpp,plan.json,gen.cpp,validator.cpp,brute.cpp}
python scripts/gen_data.py --phase check --code A0645 --out /path/to/out/A0645
# 也可用 headless 自动流水线（CLI 调网关模型）：
# python scripts/gen_data.py --code A0645 --statement ... --samples ... --out ... --time-limit 1000
```

功能 3 依赖本地 DataMakerHelper（`DATAMAKER_HOME`，或同级 `../DataMakerHelper`，或用 `--dmh` 指定）。会话内 `--phase prepare/check` 由当前会话模型生成源码，不调用外部 LLM；headless 模式才走 `MAGPIE_GATEWAY_KEY`（或 `~/.dsh/.env`）与网关 `DMAKER_LLM_BASE_URL`，主模型 `auto/deepseek-v4.1-flash`、失败备选 `neartoken/deepseek-flash`。详细流程与验收口径见 `references/problem-data-generation.md`。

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

把仓库目录放到（或链接到）DSH 的用户 skill 目录；本机是
`C:\Users\24386\.dsh\skills\asc-teacher-helper`，等价于 `~/.dsh/skills/asc-teacher-helper`。
也可以在项目的 `.dsh/skills/asc-teacher-helper/` 放一份。

```bash
ln -s /home/wyao/GitHub/ascHelper ~/.dsh/skills/asc-teacher-helper
```
