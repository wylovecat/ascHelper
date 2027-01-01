---
name: asc-teacher-helper
description: 爱思创（www.aisichuang.net/tiku）教师教学工作助手。利用已记录的接口文档，帮教师直接完成班级教学事务。当前已实现功能 1：布置班级课堂练习（班测）/ 家庭作业——按老师描述的时间定位班级、创建对应的班测或作业；指定了题目就按题号/题名加题，没指定就从「已上过同一课次的同课程班级」参考取题。功能 2：增加复习题单（节假日/学期末额外复习题单）——同课程有复习题单则复用，否则从本班历史班测/作业每讲抽 1~2 题。功能 3：生成有强度的题目测试数据——基于题面与样例用 DataMaker 重新生成标程、规划、错解、生成器/校验器并做对拍、杀伤率与质量门禁验证；只保留生成器源码，不把完整测试数据放进同步盘。功能 4：GESP 真题解析全流程——从官方站点下载真题 PDF、PaddleOCR-VL 解析、整理 GESP 标准卷面 Markdown、生成解析与参考程序验证、DataMaker 制作编程题数据并打包、生成 Typst 解析文档导出 PDF、检查/上传缺失编程题（题号由用户指定）、上传整套试卷。功能 5：题目数据强度审计——用爱思创历史提交（AC/WA 代表代码）对照本地新数据与原测试数据，分诊原数据偏弱（放过错误 AC/超时/非法输入）与新数据偏弱（错误代码通过新数据），并给出复核、增强和原数据问题清单。触发：布置班测/课堂练习/测试/作业、加复习题单/总复习/假期复习/期末复习题单、给某个时间的班出题、把这个题加到班测、参考上次同课程班的题、GESP真题/真题解析/下载真题/OCR解析/生成解析PDF/上传GESP试卷、登录爱思创教师账号或首次使用缺少凭据等。
keywords:
  [
    爱思创,
    aisichuang,
    教师助手,
    班测,
    课堂练习,
    测试,
    家庭作业,
    布置作业,
    加题,
    同课程,
    复习题单,
    总复习,
    假期复习,
    期末复习,
    班级,
    登录,
    登录爱思创,
    首次登录,
    教学工作,
    生成题目数据,
    测试数据,
    GESP,
    真题解析,
    真题下载,
    PaddleOCR,
    OCR,
    Typst,
    PDF解析,
    GESP试卷,
    编程题上传,
    试卷上传,
    造数据,
    加强数据,
    数据强度,
    生成器,
    gen.cpp,
    标程,
    校验器,
    DataMaker,
    数据审计,
    审计题目,
    原数据偏弱,
    新数据偏弱,
    历史提交,
    原数据异常
  ]
metadata:
  user_visible: true
---

# 爱思创教师助手 · asc-teacher-helper

> 适用：爱思创（aisichuang.net）平台上的教师日常教学工作。
> 接口依据：`references/endpoints.md`（teacherHelper 接口文档快照，2026-12-25）
> + `references/class-test-work-write-api.md`（**班测 / 作业 写接口**补充，2026-12-25 静态逆向）
> + `references/problem-data-generation.md`（**强测试数据生成流程/质量门禁**，2026-12-28）
> + `references/gesp-analysis.md`（**GESP 真题解析全流程**，2026-12-29）
> + `references/problem-data-audit.md`（**题目数据强度审计流程**，2027-01-02）。

## 功能清单

| # | 功能 | 状态 | 入口 |
|---|---|---|---|
| 0 | 登录 / 首次登录（本机浏览器登录页） | ✅ 已实现 | `scripts/asc_api.py login` |
| 1 | 布置班级课堂练习（班测）/ 家庭作业 | ✅ 已实现 | `scripts/assign.py` |
| 2 | 增加复习题单（长假 / 学期末额外复习题单） | ✅ 已实现 | `scripts/assign.py --kind review` |
| 3 | 生成有强度的题目测试数据（DataMaker 重建） | ✅ 已实现 | `scripts/gen_data.py` |
| 4 | GESP 真题解析全流程（下载 / OCR / 规整 / 解析 / 数据 / Typst / 上传） | ✅ 已实现 | `scripts/gesp.py` |
| 5 | 题目数据强度审计（历史提交对照 / 原数据与新数据分诊 / 增强清单） | ✅ 已实现 | `scripts/audit_strength.py` |
| 6+ | （随使用后续添加） | — | 见文末「扩展约定」 |

---

## 0. 登录与鉴权（先看）

所有请求都走 `scripts/asc_api.py`（已统一节流 0.15s、错误分类），**不要自己另写 curl**。

> 跨平台命令说明：Windows 本机用可执行 Python 3 的 `python`（`python3` 的 WindowsApps 别名可能失效）；Linux/macOS 通常用 `python3`（没有 `python` 时把示例里的 `python` 换成 `python3` 即可）。

### 0.1 用户说“登录” / 首次使用：直接打开登录页

用户说“登录”“登录爱思创”“换账号”，或第一次使用且还没有凭据时，**直接运行**：

```bash
python scripts/asc_api.py login
```

它会启动只监听 `127.0.0.1` 的本机登录页并自动打开浏览器。页面中有“手机号”和“密码”输入框，请老师在页面里手动填写。命令会在提交成功后返回。

- 运行前先告诉老师：“正在打开爱思创登录页，请在页面中输入账号和密码”。
- 成功后运行 `python scripts/asc_api.py whoami` 核对 `role / id`，再继续原任务。
- **绝不要在对话里索要或回显密码**，不要让老师把密码粘贴到聊天框。
- 不想自动开浏览器：加 `--no-open`（只打印地址，仍等待提交）。`--timeout 秒数` 改等待上限（默认 300）。
- 纯终端也可以用旧方式：`python scripts/asc_api.py login --phone <手机号>`（密码隐藏输入）。

### 0.2 自动检测：未登录 / 登录失效

- 第一次处理教学事务时，先运行 `python scripts/asc_api.py whoami`。若输出 `"code": "AUTH_REQUIRED"`（或 `"ok": false`），立即按 0.1 打开登录页，**不要只把登录命令告诉老师**。
- 任一 `assign.py` 命令输出 `[AUTH_REQUIRED]`，或“没有找到爱思创登录凭据”“登录失效”时，同样直接启动登录页。
- 登录成功后，重跑刚才失败的只读步骤（`find-class` / `plan` / `list` / 未带 `--apply` 的 `add-questions`）。如果失败的是写操作，先重新只读核对，再让老师确认；**不要盲目重放写请求**。
- 老师取消或登录超时：停止并说明，不要连续重复弹登录页。
- 在交互式终端直接运行 `python scripts/assign.py …` 且完全没有任何凭据时，也会自动打开同一个登录页，成功后继续原命令。

### 0.3 凭据来源（优先级从高到低）

1. 环境变量 `ASC_AUTH_JSON`：四个鉴权头的 JSON 字符串，或指向 JSON 文件的路径
   （`satoken / X-CSRFToken / csrftoken / sessionid`，也认短名 `token / csrf / sid`，可带 `role / id`）。
2. 默认凭据文件 `~/.config/asc-helper/auth.json`，由登录页 / `login` 命令写入（chmod 600）。
3. 都没有 → 按 0.1 打开登录页。

- 报错 `未能读取到有效Token` / `Token无效` → 登录失效：重新走登录页，不要说成“题目不存在/参数错”。
- 站点业务失败是 `code != 200`（`scripts/asc_api.py` 会抛 `AscError` 并带上 msg）；`code=500 网络出现错误…` 多半是参数/坏记录，**重试写操作前先看方案是否对**。

---

## 1. 功能 1：布置班级课堂练习 / 作业

### 1.1 先做需求解析（对话里完成，不动站点）

从老师的话里提出四项，缺的用默认（见 1.4）：

| 项 | 怎么定 |
|---|---|
| 类型 `kind` | 「课堂练习 / 班测 / 测试」→ `test`；「作业 / 家庭作业」→ `work` |
| 类型 | 同时要「课堂练习/班测」和「作业/家庭作业」时用 `--kind both`，共享班级、日期、时间段和课次进度一次出两份方案/写入 |
| 时间 | 先把「今天/明天/周六/下周三/12月27日」换成绝对日期 `YYYY-MM-DD`（以会话当前日期为准）；CLI 也支持 `本周六/下周六/周六` 并会在 `dateNotes`/`ambiguity` 提示歧义与跨年。有时间段带上 `--time 13:30`、`13:30-16:30` 或口语 `上午/下午/晚上/午班/晚班`。**跨年、指代不明 → 先问用户确认**。 |
| 班级 | 用日期 + 时间段匹配（`find-class`）；老师说了班名/班号就加 `--keyword` 或直接 `--class-id`；老师口述了第 N 讲时加 `--lesson N`，`plan` 也用它做冲突提示 |
| 题目 | 老师给了题号/题名 → `--questions "A0647,A0655"`；**没给 → 不加 `--questions`，自动从同课程已上过的班参考**（`--auto-ref` 是默认行为） |

### 1.2 找班（只读）

```bash
python scripts/assign.py find-class --date 2027-01-02 --time 上午 --lesson 14 --keyword 算法 --json
```

- `--time` 支持精确时间/区间/多段，也支持口语 `上午/下午/晚上/午班/晚班`（按班级开始时间落在哪个窗口匹配；精确区间优先）。
- `--lesson N` 只保留校正后目标日上第 N 讲的班级。
- 输出新增：`completed`（已结课/已完成班级）、`suggestions`（同一天不同时间段、邻近日期或相近课程，带 `suggestDate` 与 `reason`）、`dateNotes` 和结构化 `ambiguity`。
- **0 个命中** → 先看 `suggestions`、`other_same_day`、`completed` 与 `needs_review`。例如“下周六上午算法六第14讲”实际可能是前一个周六上午的算法七期第14讲，`suggestions` 会给出候选；**只提示，不要自动改日期或班级**，请老师确认后再用 `--class-id` 继续。若 `needs_review` 非空，说明缺少足够记录无法确认是否开课，别直接当已结课也别猜课次。
- **多个命中** → 把候选（id、班名、周几、时间段、第几次课）列给老师选，然后用 `--class-id <ID>` 继续。**不要猜。**
- **1 个命中** → 直接继续。

### 1.3 出方案（只读，必须给用户看）

```bash
python scripts/assign.py plan --kind test --class-id <ID> --date 2026-12-27 \
  [--questions "A0647,A0655"] [--time 13:30-16:30] [--name "..."] [--json]
# 同时布置课堂练习和复习作业：共享班级/日期/时间段/课次，一次出两份方案
python scripts/assign.py plan --kind both --class-id <ID> --date 2027-01-02 \
  --time 08:30-11:30 --follow-ref-style --summary --json
```

`plan` 只读、不写站点。`--kind both` 返回 `plans`（test + work 两份），共享同一份班级、进度和历史上下文；单类型仍返回单个方案结构。
`--summary` 输出精简 JSON/文本：不含 `create.payload`、`add.payloadTemplate` 等落库模板，完整结构用不带 `--summary` 的 `--json` 获取。
把下面几项摘要给老师确认（**不要贴整段 JSON**，用条列）：

- 班级（id + 班名）与第几次课
- 班测/作业名称（`--kind both` 时分别列出两份）
- 可见时间、答案可见时间
- 题目清单（题号 + 题名，共几道）
- 参考来源（自动参考时：哪个班、哪次班测/作业、为什么是它；`styleHint` 给出参考项与本班最近的命名）
- `progress` / `warnings` / `ambiguity`（尤其“按自然周顺推第 17 次、按记录校正为第 14 次”之类的校正、同名提醒，以及 `--lesson` 与推算课次冲突、`--keyword` 与 `--class-id` 班名不符、相对日期歧义/跨年提醒）

老师确认无误（或改参数重新 `plan`）后，再走下一步。

### 1.4 落库（写站点 —— 必须用户明确确认后执行）

同参数把 `plan` 换成 `apply`：

```bash
python scripts/assign.py apply --kind test --class-id <ID> --date 2026-12-27 \
  [--questions "..."] [--json]
python scripts/assign.py apply --kind both --class-id <ID> --date 2027-01-02 \
  --time 08:30-11:30 --follow-ref-style --json
```

`apply` 会：同名预检 → 建班测/作业 → 挂题 → 回读核验，并输出：

- 新 `id`、名称、挂题数量
- `readback`：回读到的题目数是否与预期一致、缺哪些
- 同班同类型**已有同名**时，在创建请求之前停止并返回 `stage=duplicate_check` 与已有 id；只有老师确认确实要同名新建，显式加 `--allow-duplicate` 才放行。
- `progress.needsReview=true` 时默认不写；请先核对课次，并在 apply 同一条命令显式给 `--name` 以及 `--questions` 或 `--ref-test-id/--ref-work-id`。源为 `completed`（已超过总课次）时拒绝写入。
- `--kind both` 顺序写入两份结果（返回 `results`）；如果一项成功一项失败，返回 `partial=true`、`failedKind`、`stage`、`createdId` 等信息，**不要重跑整个 both**，只按回执用 `add-questions` 续跑失败项。
- 若「已创建成功但挂题失败」：**不要重复创建**；按回执提示用
  `add-questions --kind test --id <新ID> --questions "..." --apply` 续跑。

执行完向老师汇报：**类型、id、名称、题目数、可见时间、答案可见时间**，以及任何 `warnings`。

### 1.5 给已有的班测/作业补题

```bash
python scripts/assign.py add-questions --kind test --id 29114 --questions "A0647"        # 预览
python scripts/assign.py add-questions --kind test --id 29114 --questions "A0647" --apply # 执行
```

- 已在该班测/作业里的题会自动跳过（不重复挂）。
- 也支持 `--kind work --id <workId>`。

### 1.6 看某班已有的班测 / 作业

```bash
python scripts/assign.py list --kind test --class-id <ID> --json
```

（用于核对是否已布置过、拿参考来源。）

### 1.7 默认值（都可在命令行覆盖，`plan` 里会显示）

| 项 | 默认 |
|---|---|
| 名称 | 兜底为 `第N次课 课堂练习` / `第N次课 作业`（N = `progress.lessonNo`，优先按已有教学记录校正；算不出 → `课堂练习MMDD` / `作业MMDD`）。老师要求沿用旧命名时用 `--follow-ref-style` |
| 描述 | 默认同名称（站点要求非空） |
| 班测可见时间 | 上课开始 → 按自然年顺延 2 年（保留时分秒） |
| 班测答案可见 | 下课 → 按自然年顺延 2 年（保留时分秒） |
| 作业可见时间 | 下课 → 按自然年顺延 2 年（保留时分秒） |
| 作业答案可见 | 作业可见结束 → 再按自然年顺延 2 年（保留时分秒） |
| 题分 | 每题 100 |
| 班测类型 | 兜底 `OI`（可选 OI/ACM/IOI，`--test-type`）；`--follow-ref-style` 时继承参考项类型 |
| 题型 | 编程题 `5`（`--ques-type` 可改 1/2/6/7） |

可见期默认口径：主可见时间与答案可见时间**各 2 年**。只覆盖起点时，未覆盖的默认终点从该起点顺延；
作业答案起点默认取主可见结束，可用 `--answer-start` 单独覆盖。2 月 29 日遇平年落到 2 月 28 日。

可选覆盖：`--name`、`--describe`、`--score`、`--visible-start/--visible-end`、`--answer-start/--answer-end`
（时间格式 `YYYY-MM-DD HH:MM[:SS]`）、`--ref-class-id`、`--ref-test-id / --ref-work-id`、`--test-type`、`--ques-type`。

命名/风格选项：

- `--follow-ref-style`：从本次自动或显式选中的同类型参考项继承 `name`、`describe`，班测还继承 `testType`。只用于命名相关字段，**不继承时间窗、班级、id、创建信息**；显式 `--name/--describe/--test-type` 始终优先；没有参考项会报错。默认关闭，旧默认名称不变。
- `--allow-duplicate`：允许同班同类型使用完全相同的名称新建；默认由 `apply` 在写入前阻止。`plan` 的 `existingSameName` 会提前列出。

本课程“课堂练习/作业”标题常带主题或“复习”：例如同课程午班第14讲使用 `14_期末`、`14_复习`，描述 `1`、班测 `IOI`。这类命名不能靠通用默认猜；先让 `plan` 自动选到同一讲参考，再加 `--follow-ref-style` 出方案给老师确认。

### 1.8 「没指定题目时」怎么参考（核心口径）

`--questions` 没给时会自动找参考（`scripts/assign.py::find_reference_questions`）：

1. **同课程班级**：`className/classroomName` 相同的其它班；比较时会把末尾的「周X班 / N班」排班后缀去掉再比。
   排除当前班；可用 `--ref-class-id` 指定。
2. **先定真实课次**：优先读本班已有班测/作业名里的课次编号（如 `13_树形DP2`），取已见最大编号并吸附其记录日期到最近上课日，再按上课星期顺推到目标日；自然周历 `startTime + weeks` 只作名义值。若名义值超过 `classroomNum` 上限且没有足够记录核实，返回 `progress.needsReview`，不要自动选参考或写入。
3. **对应的题目**：优先从同课程班已有**班测**（或作业）里挑名称编号等于目标课次、且 `createTime` 早于目标日的那一份，取日期最近的；找不到编号证据时才回退旧的周历/日期法（且课次不得超过候选班总课次）。用 `GET /teacher/getClassTestList?testId=`（作业用 `/workTeacher/workAllTopic`）读题目。
4. 参考的班级 / 班测名 / 为什么选它 会写进 `plan["reference"]`，要给老师看一眼确认。多个同课程候选时排序优先：名称明确同讲 > 与目标班同一时间段 > 距离目标日更近；`reference.sameTimeSlot` 与 `reference.candidatesConsidered` 记录候选比较理由。
5. **找不到可信参考** → 明确报错，让老师用 `--questions` 或 `--ref-class-id/--ref-test-id` 指定，
   **不要**随手拿一个不相干的班凑数。

### 1.9 课次可信度与输出字段

- `progress`：`lessonNo` 是最终采用值；`source=records` 表示按班测/作业记录校正，`calendar` 表示无记录时沿用周历且未超上限，`unresolved` 表示证据不足（`needsReview=true`、`lessonNo=null`），`completed` 表示按记录推算已超过总课次。另含 `nominalLessonNo`、`declaredTotal`、`observedMaxLessonNo`、`evidenceDate`、`anchorDate`。
- 相对日期（`本周六` / `下周六` / 裸 `周六`）按周一为一周起点解析；`dateNotes` / `ambiguity` 会提示跨年或"下周六 vs 最近周六"的歧义，Agent 仍应先向老师确认。
- 老师口述课次与推算不一致（`--lesson`）、或 `--keyword` 与 `--class-id` 班名不符时，`plan` 在 `warnings` 与结构化 `ambiguity`（`lesson_mismatch` / `class_name_mismatch`）中提示，不静默改课次。
- 真实案例（2026-12-26）：26秋算法六期 9月5日开班、每周六，`classroomNum=[1..14]`；因节假日空档，自然周顺推是第17次，但晚班布置前已有记录到第13讲，下一周六实为第14讲。旧脚本因 17>14 把班级误判“已结束”；现在 `find-class` 输出 `lessonNo=14, source=records, nominalLessonNo=17` 并给校正 `warnings`，自动参考同课程午班同讲记录。
- 记录驱动是启发式而非站点权威课程表：依赖教师历史命名可识别、`createTime` 离上课日不远（±7天）。证据不足时不猜，交老师核对。

### 1.10 题目解析规则

- `--questions` 逗号/空格/顿号分隔，逐项走 `POST /questionTk/getPage {title: ...}` 模糊查：
  先精确匹配 `displayId`（如 `A0647`），再精确题名，再「唯一结果」；**命中多条或 0 条都直接报错并列候选**，不猜。
- 也可以直接写 `id:<题库内部id>` 跳过搜索。
- 写进载荷的 `questionId` 是**题库内部 id**（`questionTk/getPage` 记录的 `id`，也是 `getTestList` 的 `tkId`），
  不是题号 `A0647`。

---

## 2. 功能 2：增加复习题单（长假 / 学期末）

适用：节假日放长假或学期结束时，除了正常作业以外额外增加一份复习题单。
站点对象是 **家庭作业（work）**，所以落库接口为 `/workTeacher/updateWork` + `/workTeacher/addTWorkTopic`。

### 2.1 命令

```bash
python scripts/assign.py plan --kind review --class-id <ID> --date 2027-01-02 \
  [--time 08:30-11:30] [--per-lesson 2] [--follow-ref-style] [--from-history] [--summary] --json
python scripts/assign.py apply --kind review --class-id <ID> --date 2027-01-02 \
  [--per-lesson 2] [--follow-ref-style] --json
```

- `--kind review`（别名 复习/复习题单/题单）：创建额外复习题单。
- `plan` 只读；必须先把方案给老师确认，再同参数改 `apply`。
- `--per-lesson 1|2`：无同课程参考时每讲抽取 1~2 题（默认 2，其他值报错）。
- `--from-history`：跳过同课程参考，直接从本班历史班测/作业按讲抽题。
- `--ref-work-id` / `--ref-test-id` / `--ref-class-id`：显式指定参考；`--questions` 仍可全量手动指定。
- `--summary`：省略落库 payload 和逐题完整结构，保留 `reviewSelection`。

### 2.2 题目来源（自动两步）

1. **同课程参考复用**：在其他同课程班级（排除本班，可用 `--ref-class-id` 指定）的已有作业/班测中找复习题单。
   - 认这类名称：含「题单 / 总复习 / 期末复习 / 期中复习 / 国庆复习 / 寒假复习 / 暑假复习 / 假期复习 / 长假复习 / 阶段复习 / 巩固复习」，或含「复习」且 **不含可解析的讲次编号**。普通第 N 讲作业如 `14_复习` **不算通用复习题单**；确实要复用它请显式 `--ref-work-id`。
   - 只参考目标日（含当天）之前创建的题单；多个候选优先：强/题单标记 → 与目标班同一时间段 → 创建日期更近 → 作业优先于班测。
   - 命中后直接复用其题目（`reference.kind` 为 work/test，`reviewSelection.mode=reference`）；`candidatesConsidered` 记录候选理由。要沿用它名称/描述时加 `--follow-ref-style`（显式 `--name/--describe` 优先）。
2. **本班历史按讲抽题**：没有同课程参考（或传了 `--from-history`）时，从本班此前已有的班测/作业（创建日期 ≤ 目标日、名称可解析讲次编号，如 `03_循环` / `14_复习`）按讲次汇总。
   - 每讲最多抽 `--per-lesson` 题（默认 2）。**优先挑课堂练习（班测）里的模板题**（标题含“模板/模版”，按最近课堂练习倒序、题目原序扫）；模板题不足名额时，再按原兜底顺序补（同一讲优先最近的家庭作业，题不够再用最近课堂练习补）。全局按 `questionId` 去重，重复题跳到下一题。
   - 每题记录 `lessonNo / sourceKind / sourceId / sourceName / templateQuestion`；`reviewSelection.templateFirst=true`，`reviewSelection.lessons` 给出每讲抽到的题和来源；某讲可用题不足目标数会在 `warnings` 提醒。
   - 若本班历史里没有任何可解析讲次的题目，会明确报错；可用 `--questions` 或 `--ref-work-id/--ref-test-id` 指定。

### 2.3 命名 / 时间窗 / 写入

- 默认名称 `复习题单MMDD`（按 work 名称规则 1~20 字），默认描述同名称；可用 `--name/--describe`。若同课程参考命中且需要沿用其名称，加 `--follow-ref-style`。
- 时间窗沿用 work 默认值：主可见从当日下课开始顺延 2 年，答案可见从主可见结束再顺延 2 年；可用 `--visible-start/--visible-end/--answer-start/--answer-end` 覆盖。
- `apply` 仍做同班 work 同名预检、挂题和回读核验；同班已有同名复习题单时需老师确认后加 `--allow-duplicate`。
- 复习题单本来就是“额外”布置，允许在最后一讲/学期结束后（`progress.source=completed`）创建；普通作业的 completed/needsReview 写入保护不阻断 review，但仍必须先出 `plan` 给老师确认日期与时间。

---

## 3. 功能 3：生成有强度的题目测试数据

适用：为一道题生成/重建一套**有强度、可验证、可复现**的测试数据，或补强已有题目的数据。
典型说法：“给 A0645 造一套有强度的数据”“重新生成这道题的数据和生成器”“旧 gen/std 太弱，重做一套”。

### 3.1 执行模式：当前会话模型生成 + CLI 本地验证

本功能**不调用外部 LLM**：在对话中说“给某题造数据/重建数据”时，由当前会话的 agent
（当前所用模型）亲自完成 std/规划/错解/gen/validator/brute 的生成，CLI 只在本地做
准备、编译、验证和落盘。

```bash
# ① 准备：建 DataMaker 工作区、导入题面样例（不调用外部模型）
python scripts/gen_data.py --phase prepare --code A0645 \
  --statement "/path/to/statement.md" --samples "/path/to/samples" \
  --out "/path/to/out/A0645" --time-limit 1000

# ② 当前会话 agent 用当前模型读取题面/样例/参考，写这些文件到 <out>/agent/：
#    std.cpp、plan.json、gen.cpp、validator.cpp（SPJ 加 checker.cpp；建议再写 brute.cpp）
#    参考：references/problem-data-generation.md 与 DataMaker prompts

# ③ 本地验证：编译 + 主流程 + 对拍 + 杀伤率 + 质量门禁（不调用外部模型）
python scripts/gen_data.py --phase check --code A0645 --out "/path/to/out/A0645"
# 若返回失败，看输出/rebuild.json 诊断，在当前会话继续修复源码后重跑 ③
```

- 不需要 `MAGPIE_GATEWAY_KEY` / 外部网关；模型 = 当前会话模型；CLI 只负责工作区、
  编译、评测和落盘。
- 依赖本地 `DataMakerHelper`：默认找环境变量 `DATAMAKER_HOME`，或与 ascHelper 同级的
  `../DataMakerHelper`，也可 `--dmh` 指定。实际编译/验证使用它的虚拟环境 Python（`DATAMAKER_PYTHON` 可覆盖）。
- `check` 成功后只把源码写入 `<out>/generator/`，并生成 `<out>/rebuild.json`；
  完整 `.in/.ans` 留在本地 DataMaker 工作区，不进同步盘。
- 若当前会话 agent 希望验证标程/生成器试跑，可反复执行 `check`；`check` 只读 `<out>/agent/`
  源码，不会修改 `generator/` 里已有的通过版本，除非本次验证通过后覆盖。
- 不向爱思创/OJ 站点发写请求；只改本地 DataMaker 工作区和 `--out` 目录。

### 3.2 流程（按顺序）

1. **读取题面与样例**：提取全部样例（`--samples` 目录优先，否则解析题面代码块）。
2. **重新生成标程 `std.cpp`**：不沿用旧标程；用样例自检，输出不一致/编译失败/超时则带诊断修复（最多 3 轮）。
3. **重新生成测试点规划**：归纳数据范围、边界、题型特征、常见错解与部分分子任务（子任务点序号越界时去掉分组）。
4. **生成错解军火库**：按规划生成 3–5 个典型错解，用于后续杀伤率评测。
5. **生成生成器/校验器/对拍解**：`gen.cpp`、`validator.cpp`、`brute.cpp`（SPJ 加 `checker.cpp`），编译失败按诊断修复或重生成。
6. **运行验证**：DataMaker 主流程（生成→校验→标程）→ 暴力对拍 → 杀伤率评测 → 质量门禁；
   若因分组约束导致非法，自动去分组按全局约束重跑一次。
7. **保存可重建源码**：只写 `<out>/generator/{gen.cpp,std.cpp,validator.cpp,checker.cc,brute.cpp,plan.json}`
   和 `<out>/rebuild.json`；**完整 `.in/.ans` 不写入同步盘**，需要时按源码再生成。

第 2–5 步由当前会话 agent 用当前模型完成，第 6–7 步由 `--phase check` 本地完成。

### 3.3 验收口径（硬性）

- 样例全部通过；校验器不判非法；标程全部点在时限内（建议 ≤ 70% 时限）。
- 对拍一致（跳过暴力超时不算不一致）；质量门禁 `quality_gate.ok=true`。
- 杀伤率目标 100%；未全杀（例如 80%）属于待补强，记录后不要宣称强数据。
- 旧 `gen.cpp`/`std.cpp` 自动归档（默认 `~/.config/asc-helper/problem-data-legacy/<题号>/`），
  不覆盖前先保留；官方真题仅限 NOIP/CSP/NOI/IOI/USACO，保留原始完整数据、不做样例化替换；
  GESP、蓝桥杯、海淀区以及其他来源均视为自制题，同样重新生成数据并按样例化保存（OJ 只留样例）。确认前不动 OJ/站点数据。

---

## 4. 功能 4：GESP 真题解析全流程

适用：老师给一套 GESP 真题（或让从官网下载某年某月某级），要完整解析 Markdown、解析
PDF、编程题数据与上传、整套试卷上传。入口 `scripts/gesp.py`，详细契约/接口见
`references/gesp-analysis.md`，卷面标准 v1.2 见 Knowledge 库
`03Resource/template/GESP真题解析markdown格式标准.md`。

### 4.0 其他用户首次配置与自检

其他用户首次使用先准备并按顺序检查：Python 3.9+、`typst`、支持 C++17 的 `g++`、
DataMakerHelper（克隆到任意目录；仅编程题数据阶段需要）、爱思创教师账号、
自己的 PaddleOCR / 飞桨令牌文件。个人配置放 `~/.config/asc-helper/gesp.json`（chmod 600）：

```bash
python scripts/gesp.py setup --ocr-key-file ~/.config/asc-helper/keys/PP飞桨.txt --dmh ../DataMakerHelper
python scripts/gesp.py doctor
```

- `setup` 只保存令牌**文件路径**与 DataMaker 路径，不把令牌明文复制进配置；也支持环境变量
  `GESP_OCR_API_KEY` / `GESP_OCR_BASE_URL` / `GESP_OCR_MODEL` 与 `DATAMAKER_HOME`。
- `doctor` 只读检查 python/配置/登录/OCR/typst/g++/DataMaker/中文字体，以及可选增强依赖
  `markdown-it-py` / `latex2mathml`（缺失时 `site_html.py` 走内置 fallback，仍可正确发布）；返回
  JSON，关键项失败按 `hint` 修复后重跑。不要在其他用户的机器上硬编码任何人的个人路径。
- 普通教师账号调用 `/api/admin/test_case`、`/api/admin/problem` 可能无权限；`upload-problem`
  的 plan 会提示角色风险，apply 失败会指出权限/切换账号方法。`upload-paper` 使用教师侧组卷接口。

### 4.1 官方下载

```bash
python scripts/gesp.py download --year 2026 --month 9 --level 8           # 只列 PDF，不下
python scripts/gesp.py download --year 2026 --month 9 --level 8 --apply --out work/26.09/pdf
```

- 只允许官方 `gesp.ccf.org.cn` 域名；索引页 `/101/1010/index.html` → 文章页 `/101/1010/<id>.html`
  → `/101/attach/*.pdf`。筛选 `--year/--month/--level/--language`（默认 C++），也可直接传已有 PDF。

### 4.2 PaddleOCR-VL 解析

```bash
python scripts/gesp.py ocr --pdf work/26.09/pdf/xxx.pdf --out work/26.09/ocr
```

- 默认走官方异步 Job API：提交 `POST https://paddleocr.aistudio-app.com/api/v2/ocr/jobs`
  （multipart PDF + `model=PaddleOCR-VL-1.8` + `optionalPayload`），轮询
  `GET .../jobs/<jobId>` 直到 done，再下载 `resultUrl.jsonUrl`（jsonl）里的
  `layoutParsingResults`，落 `pages/page-XX.md`、`raw.md` 与图片。
- 密钥读取顺序：`GESP_OCR_API_KEY` / `~/.config/asc-helper/gesp.json` 的
  `ocr_key_file` 或 `ocr_api_key` / `--ocr-key-file` / 配置的 `api_key_dir` 或
  `ASC_APIKEY_DIR`（默认 `~/.config/asc-helper/keys`）。官方 Job API 优先读 `PP*.txt`。
  **绝不自造 key、不回显、不写入日志/仓库**。
- `job.json` 保留 jobId，可用 `--resume-job` 续跑；完成结果缓存，`--force` 才重新提交。
- `--ocr-backend auto|paddleocr|openai` 默认 auto 走官方 Job API；旧 OpenAI 兼容通道
  （SiliconFlow）作为备用通道保留。`--pages N` 可只保留前 N 页；`--doc-orientation` /
  `--doc-unwarping` / `--chart-recognition` 对应 optionalPayload 三个开关。

### 4.3 规整为卷面 Markdown 并补解析

```bash
python scripts/gesp.py normalize --input work/26.09/ocr/raw.md --out work/26.09/paper.md --mode draft
python scripts/gesp.py validate --paper work/26.09/paper.md --mode draft
# 当前会话模型读取 raw.md 与标准 v1.2，把 paper.md 逐题整理为完整卷面：15 单选/10 判断/2 编程，
# 每题 callout 答案+解析+结论；编程题五层标题、四项元数据、样例 text 围栏、参考程序 cpp 围栏。
python scripts/gesp.py validate --paper work/26.09/paper.md --mode submit
python scripts/gesp.py analysis-check --paper work/26.09/paper.md --compile --out work/26.09/analysis_check.json
```

- `normalize` 是确定性版式归一（删 H1/frontmatter/页码、三大题节标题、选项、围栏语言）；
  OCR 噪声大时由**当前会话模型**按标准逐题整理（不调用外部 LLM 服务），再跑门禁。
- 解析规则：单选/判断逐题独立推导并核对官方答案；计数/复杂度/组合给可复算过程；
  判断题结论写「正确/错误」；编程题解析写题意/思路/复杂度/实现要点，变量名与参考程序一致；
  参考程序必须 `g++ -std=c++17 -O2` 编译过且全部样例输出一致（`analysis-check --compile`）。
- 官方真题有自身矛盾时**不改写官方内容**（照原样保留并记入说明/日志），OCR 看不清写
  `[待核对]` 交老师确认，不编造数字/公式/答案。
- 编程题元数据「爱思创OJ题号」先用 `site-check` 查站点：卷面未写级别/年月时加
  `--level --year --month`（用 ASCII 前缀 `[GESP-级.年月.Tn]` 搜索，并对题名做 NFKC 归一化，
  站点题名可能含 `线⽹建设` 这类兼容部首字符）；已有则填真实 `A####`；未命中时写
  「待确认」，**题号必须由用户指定**后才能上传。

### 4.4 编程题 DataMaker 数据与站内上传 zip

```bash
python scripts/gesp.py data-prepare --paper work/26.09/paper.md --problem 1 --code A9086 --out work/26.09/T1
# 当前会话模型写 work/26.09/T1/agent/{std.cpp,plan.json,gen.cpp,validator.cpp,brute.cpp}（SPJ 加 checker.cpp）
python scripts/gesp.py data-check --code A9086 --out work/26.09/T1 --package
# 或对已有 DataMaker 工作区/目录/zip 单独打包：
python scripts/gesp.py data-package --src <工作区> --out work/26.09/T1/A9086_data.zip --statement work/26.09/T1/statement.md
```

- 复用功能 3 的 `gen_data.py` 当前会话模型流程：DataMaker 准备、编译、主流程、对拍、杀伤率、
  质量门禁；质量门禁未过不能声称强数据，继续修源码重跑。
- `data-package` 只保留根级扁平 `N.in/N.out`（DEFLATE、≤200 点、≤50MB），同时写
  `statement.md` 与 `meta.json`；`tests/` 为空时读 `tests-archive/*.in.gz|*.ans.gz`，
  **绝不把 samples/ 当测试点**；完整 `.in/.ans` 仍留在本地 DataMaker 工作区，不进同步盘。
- 官方 OCR 的 `□ A.`、HTML 答案表和 `$ x $` 空格已由 `normalize` 归一；OCR 代码行的行号与
  围栏仍需当前会话模型整理；解析正文不要用 ✓/✕（全文禁词，改用“一致/已核对”）。

### 4.5 Typst 解析文档导出 PDF

```bash
python scripts/gesp.py typst --paper work/26.09/paper.md --out work/26.09/analysis.typ   --pdf work/26.09/analysis.pdf --title "C++ 八级 真题解析" --date "2026 年 9 月"
```

- 版式参考 `26.12/analysis.typ`：答案速查表、单选/判断逐题解析、编程题题意与思路、参考程序
  行号代码块；自动转 LaTeX→Typst 数学并调用本机 `typst compile`；失败回传 stderr，不交付半成品。

### 4.6 上传编程题与整套试卷（必须 plan → 用户确认 → apply）

```bash
python scripts/gesp.py site-check --paper work/26.09/paper.md --level 8 --year 2026 --month 9
python scripts/gesp.py update-problem --qid A9086 --statement work/26.09/T1/statement.md --out work/26.09/T1   # 修正已发布题面（只读 plan）
python scripts/gesp.py update-problem --qid A9086 --statement work/26.09/T1/statement.md --out work/26.09/T1 --apply
python scripts/gesp.py upload-problem --statement work/26.09/T1/statement.md   --data-zip work/26.09/T1/A9086_data.zip --qid A9086 --title "生成树计数" --out work/26.09/T1   # 只读 plan
python scripts/gesp.py upload-problem ... --apply                                            # 用户确认后
python scripts/gesp.py upload-paper --paper work/26.09/paper.md --level 8 --year 2026 --month 9   --ref "T1=A9086,T2=A9087" --out work/26.09                                                # 只读 plan
python scripts/gesp.py upload-paper ... --apply                                             # 用户确认后
```

- 编程题题面入库前确认：description 不带 `# 题名/## 题目描述`；输入输出分字段；**数据范围必须抽出到
  `titlePrompt`**；行内公式规范为 `\leq/\geq/\ldots`。`upload-problem` / `update-problem` 的 plan
  会先跑题面自检（标题重复/数据范围缺失/旧公式写法）。修改已发布题用：
  ```bash
  python scripts/gesp.py update-problem --qid A3061 --statement fixed.md          # 只读 plan
  python scripts/gesp.py update-problem --qid A3061 --statement fixed.md --apply  # 回读核对
  ```
  底层是 `/api/admin/problem/update` 的 create 形状 + id 载荷，保留 test_case_id 等属性。
- `site-check` 按题号/题名精确查题库；缺失的编程题：**先让用户指定题号 `--qid`** 再
  `upload-problem`（自动从题面抽样例，样例缺失当场拦下，不造假样例；默认建题状态隐藏）。
- GESP 单选/判断题的 `questionName / optionValue / questionAnswer` 必须发站点富文本 HTML
  （公式 katex-mathml、代码 `<pre class="code-block"><code class="hljs language-cpp">`），
  `scripts/site_html.py` 已按 teacherHelper `mdhtml.py` 口径生成；直接发 Markdown 会显示裸 `$...$`
  和未着色代码。发布后若发现格式不对，重新拼 payload 调 `exam_ques_add` 整体替换并回读。
- `upload-paper` 先干跑查齐两道编程题（查不到不建考试，零残留）、同名预检；创建考试时
  标签 id 从 `/gesp/student/getListLabelCode` 实时查（不硬编码）；提交单选/判断、挂编程题
  后必须读回 `examInfo.questionList` 数量、`listExamProgramItem` 的 displayId 与总分核对。
- 任一步失败保留 `receipt.json`（`test_case_id` / `exam_id` / stage），按回执续跑，**不要
  重复创建**；不自动删除站点考试或题目。鉴权失效走 `scripts/asc_api.py login`。
- 站点写入不可逆，**绝不能跳过 plan 和用户确认直接 `--apply`**；同名重复必须老师确认后
  才用 `--allow-duplicate`。

---

## 5. 功能 5：题目数据强度审计

适用：用户要求“审计某题单/课程题目原来的数据质量”“找出原数据偏弱/新数据偏弱题目”
“整理原数据存在问题的题目”“对新数据偏弱题目补强”。入口：`scripts/audit_strength.py`，
详细流程/分诊口径/踩坑见 `references/problem-data-audit.md`。

### 5.1 两种审计对象

- **原数据偏弱**：爱思创原测试数据放过了错误 AC、AC 跑新数据超时/RE、原判 WA 代码能通过原数据；
- **新数据偏弱**：原判 WA/错误代码能通过本地重建的新数据；
- **原数据异常/边界**：原数据 validator 拒绝（违规输入/格式/重尾空白）、原判与数据不一致等。

**只读边界**：只读爱思创（`AscClient` 统一节流 0.18s、不提交代码/不改题/不探测 OSS 桶）；
原测试数据只有 `/api/getProblemOjDto` 的 `testCase` 直链可下载，拿不到就记录；
完整 `.in/.ans`、提交源码、缓存目录放本地 `.work/`，不放进同步盘；不伪造测试点。

### 5.2 命令（在 ascHelper 目录）

```bash
# 前置：登录 + whoami；准备 OJ 备份课程目录（含 _清单.tsv 与 题目/<code>/）与 DataMakerHelper
python scripts/asc_api.py login
python scripts/asc_api.py whoami

# 逐阶段（推荐先 split 跑 map/fetch 便于中断续跑）
python scripts/audit_strength.py map       --course 算法八 --backup-root /path/0x1800_OJ备份
python scripts/audit_strength.py fetch     --course 算法八 --backup-root /path/0x1800_OJ备份 --candidates 8
python scripts/audit_strength.py orig      --course 算法八 --backup-root /path/0x1800_OJ备份
python scripts/audit_strength.py eval      --course 算法八 --backup-root /path/0x1800_OJ备份 --dmh ../DataMakerHelper
python scripts/audit_strength.py report    --course 算法八 --backup-root /path/0x1800_OJ备份
python scripts/audit_strength.py triage    --course 算法八 --backup-root /path/0x1800_OJ备份 --dmh ../DataMakerHelper
python scripts/audit_strength.py orig-eval --course 算法八 --backup-root /path/0x1800_OJ备份 --dmh ../DataMakerHelper
# 或一次跑完：python scripts/audit_strength.py all --course 算法八 --backup-root /path/0x1800_OJ备份 --dmh ../DataMakerHelper
```

- 缓存默认 `<dmh>/.work/asc-audit-<course>/`（`--work-dir` 可改）；报告默认
  `<backup-root>/_审计/<course>/`（`--report-dir` 可改）；
- `--codes A0001 A0002` 可只审指定题；跨课程重叠题可复制旧缓存；
- `fetch` 默认 `--candidates 8`（`AUDIT_CANDIDATES` 可调），题量大时分批/断点续跑；
- 审计结果主要看 `summary.tsv` / `findings.md` / `triage.tsv` /
  `orig_eval_summary.json`，最终人工判定与增强记录由当前会话模型完成。

### 5.3 当前会话模型必须做的复核与增强

1. 读 `triage.tsv` 的 `AC_FAILS_NEW` 与 `WRONG_PASSES_NEW` 行：
   - `原数据偏弱_错误AC实现被原数据放过`/`AC在新数据超时` → 写入原数据偏弱清单；
   - `WRONG_PASSES_NEW` → 从 `cache/submissions/<code>.json` 找 `subId` 对应源码，
     核实是否按当前题面真的错误；有合法漏洞则新增符合题面的测试点、把错解加入
     `plan.json.wrongSolutions`，用 `scripts/gen_data.py --phase check` 过质量门禁，
     再重跑 `eval --codes <q> --force` / `report` / `triage`，记录到 `_增强记录.md`；
   - 仅空白/格式差异、逻辑实际正确、合法上界内不超时 → 标为“非新数据偏弱”，不要伪造测试点；
2. `历史AC全部不支持新答案` / `样本不足` / 原数据 validator 失败：必须人工核对
   题面、原始输入、生成器与 std/brute；注意单组/多组格式、边界 `k=1`、小数位、
   int/long long 溢出、尾随空格/CRLF、原 zip 是别的题/缺首行 `n`/重复数字/`s==t` 等；
3. 产出 `_审计报告.md`、`summary_final.tsv`、`_原数据偏弱增强清单.md/.tsv`、
   `_增强记录.md`；跨课程整理 `_审计/_原数据问题题目总览.md/.tsv`（按题号去重合并）。
4. 增强后仅本地改数据/源码，**不直接改 OJ 数据**；需要同步/发布须另行确认并走重建
   验证流程。官方真题仅限 NOIP/CSP/NOI/IOI/USACO，跳过审计；其他来源均属自制题。

---

## 6. 坑与边界（必须遵守）

- `find-class` 的 `suggestions`（同一天不同时间段/邻近日期/相近课程）只作提示，**不要自动替老师改日期或班级**；确认后再走 `plan`/`apply`。
- `--kind both` 写入时两项独立，失败一项时保留已成功项并按 `results` / `createdId` 续跑，**不要整组重放提交**。
- 复习题单（`--kind review`）自动参考不把普通第 N 讲作业（如 `14_复习`）当通用复习题单；要复用请显式 `--ref-work-id`。review 允许在 completed 班级（学期结束/长假）创建，**只用于额外复习题单**，不要拿它绕过普通作业的保护。
- 写接口（`/teacher/addTest`、`/teacher/addClassTestList`、`/workTeacher/updateWork`、
  `/workTeacher/addTWorkTopic`）来自**前端 bundle 静态逆向，尚未真机实测写**；首次用先小范围（一个班）验证。
- 任何写操作前必须先 `plan` 给用户确认，不能直接 `apply`。
- 站点写不可逆（删班测/作业有 `deleteTest`/`deleteWork`，本 skill 不提供自动删除）；不要重复创建。`apply` 已做同名预检，不要绕过 `--allow-duplicate`。
- 不要用 `classroomNum` 上限直接把自然周顺推超限的班判为已结课，也不要未经核对就把名义课次当真实课次；看 `progress`/`warnings`，`needsReview` 必须由老师确认。
- `getTestList` / `getWorkList` 不校验归属；不要拿别人的 testId 乱读。
- 站点有 `code=500 网络出现错误` 的万能错误（参数缺失/坏记录/缺题面都可能是它）：不要盲目重试，先看载荷。
- 全局限速：单请求 0.15s 节流已在 `AscClient` 里；翻页 `pageSize ≤ 50`。
- 不要把班记录整条打印出来：里面有 `classroomPassword`、`classroomBulletin` 等，`assign.py` 只输出安全字段，自己拼消息时也别带。
- 不显示 token / 密码 / `ASC_AUTH_JSON` 原文。
- 功能 3 使用「当前会话 agent 驱动」：先 `--phase prepare`，由当前模型写 `<out>/agent/` 源码，再 `--phase check` 本地验证；CLI 不调用外部 LLM，也不要为了跑 CLI 另外配置/切换模型。
- 功能 4 的 OCR 密钥只从 APIKey 文件/环境读取，不打印、不写进任务目录；下载只允许 `gesp.ccf.org.cn`；默认走官方 PaddleOCR-VL Job API（`PP飞桨.txt` 令牌，模型 `PaddleOCR-VL-1.8`），保留旧 OpenAI 通道作备用。
- 功能 4 上传前必须先 `site-check`；编程题若题库缺失，题号由用户指定；`upload-problem`/`upload-paper`/`update-problem` 默认只读 plan，用户明确确认后才加 `--apply`；失败保留 `receipt.json` 续跑，不重复建考试/题。
- 功能 4 发布/修改题面后回读检查：GESP 客观题富文本必须有 katex-mathml 与 hljs code-block；编程题 `description` 不能带重复标题、`titlePrompt` 必须含数据范围/提示、公式用 `\leq/\geq/\ldots`。
- 功能 3 只保留生成器源码（`gen.cpp`/`std.cpp`/`validator.cpp`/`brute.cpp`/`plan.json`），不要保存完整 `.in/.ans` 到同步盘；旧 `gen.cpp`/`std.cpp` 必须重新生成，不能直接沿用。
- 官方真题仅限 NOIP/CSP/NOI/IOI/USACO，保留原始完整测试数据；GESP/蓝桥杯/海淀区及其他来源均属自制，需重新生成数据并按样例化保存。需要替换 OJ 数据时必须先完成生成器还原验证并由用户明确确认。
- 功能 5 审计只读爱思创/OJ；对爱思创不要提交代码/改题/探测 OSS，不要自己写 curl 绕过 `AscClient`；原数据 zip/提交源码/运行缓存不要放进同步盘。
- 功能 5 不能用“历史 AC 必对 / 历史 WA 必错”做机械判断：必须先按当前题面核实；新数据可能有格式/多组/边界 bug，历史 WA 也可能只是空白或格式差异；原数据也可能有违规输入或格式差异；详见 `references/problem-data-audit.md`。

---

## 7. 命令速查

> 平台：Windows 用 `python`；Linux/macOS 通常用 `python3`（下方示例的 `python` 按平台替换）。

```bash
python scripts/asc_api.py login                    # 本机登录页（老师手动输入手机号+密码）
python scripts/asc_api.py login --phone 138xxxxxxxx   # 纯终端：密码隐藏输入
python scripts/asc_api.py whoami                   # 看 role/id

python scripts/assign.py find-class --date 2026-12-27 --time 13:30
python scripts/assign.py find-class --date 2027-01-02 --time 上午 --lesson 14 --keyword 算法
python scripts/assign.py list --kind test --class-id 12851
python scripts/assign.py plan  --kind test --class-id 12851 --date 2026-12-27
python scripts/assign.py plan  --kind test --class-id 11856 --date 2026-12-26 --follow-ref-style   # 继承同讲参考项命名/描述/班测类型
python scripts/assign.py plan  --kind both --class-id 11749 --date 2027-01-02 --time 08:30-11:30 --follow-ref-style --summary
python scripts/assign.py plan  --kind review --class-id 11749 --date 2027-01-02 --per-lesson 2 --summary
python scripts/assign.py plan  --kind review --class-id 12851 --date 2026-12-27 --from-history --per-lesson 1
python scripts/assign.py plan  --kind work --class-id 12851 --date 2026-12-27 --questions A0647
python scripts/assign.py apply --kind test --class-id 12851 --date 2026-12-27 --questions A0647
python scripts/assign.py apply --kind both --class-id 11749 --date 2027-01-02 --time 08:30-11:30 --follow-ref-style
python scripts/assign.py apply --kind review --class-id 11749 --date 2027-01-02 --per-lesson 2
python scripts/assign.py add-questions --kind test --id 29114 --questions A0647 --apply

python scripts/gen_data.py --phase prepare --code A0645 --statement path/statement.md --samples path/samples --out out/A0645
python scripts/gen_data.py --phase check   --code A0645 --out out/A0645          # 当前会话模型生成后本地验证
python scripts/gen_data.py --phase prepare --code A0645 --statement path/statement.md --out out/A0645 --special-judge

# 功能 4：GESP 真题解析
python scripts/gesp.py setup --ocr-key-file /path/to/PP飞桨.txt --dmh /path/to/DataMakerHelper
python scripts/gesp.py doctor
python scripts/gesp.py download --year 2026 --month 9 --level 8 --apply --out work/26.09/pdf
python scripts/gesp.py ocr --pdf work/26.09/pdf/xxx.pdf --out work/26.09/ocr
python scripts/gesp.py normalize --input work/26.09/ocr/raw.md --out work/26.09/paper.md
python scripts/gesp.py validate --paper work/26.09/paper.md --mode submit
python scripts/gesp.py analysis-check --paper work/26.09/paper.md --compile
python scripts/gesp.py typst --paper work/26.09/paper.md --out work/26.09/analysis.typ --title "C++ 八级 真题解析" --date "2026 年 9 月"
python scripts/gesp.py data-prepare --paper work/26.09/paper.md --problem 1 --code A9086 --out work/26.09/T1
python scripts/gesp.py data-check --code A9086 --out work/26.09/T1 --package
python scripts/gesp.py site-check --paper work/26.09/paper.md --level 8 --year 2026 --month 9
python scripts/gesp.py update-problem --qid A9086 --statement work/26.09/T1/statement.md
python scripts/gesp.py update-problem --qid A9086 --statement work/26.09/T1/statement.md --apply
python scripts/gesp.py upload-problem --statement work/26.09/T1/statement.md --data-zip work/26.09/T1/A9086_data.zip --qid A9086 --title "生成树计数"
python scripts/gesp.py upload-paper --paper work/26.09/paper.md --level 8 --year 2026 --month 9 --ref "T1=A9086,T2=A9087"

# 功能 5：题目数据强度审计
python scripts/audit_strength.py all --course 算法八 --backup-root "/path/0x1800_OJ备份" --dmh ../DataMakerHelper
python scripts/audit_strength.py eval --course 算法八 --backup-root "/path/0x1800_OJ备份" --codes A2265 --force
python scripts/audit_strength.py triage --course 算法八 --backup-root "/path/0x1800_OJ备份" --dmh ../DataMakerHelper
```

可选环境变量：`ASC_AUTH_JSON`、`ASC_AUTH_FILE`、`ASC_BASE_URL`（测试用）、`ASC_PHONE`/`ASC_PASSWORD`（不推荐）。
所有子命令都支持 `--json`（返回结构化结果，便于在对话里核对字段）。

---

## 8. 扩展约定（功能 6+ 以后加）

1. 先在 `references/` 记清新接口（参数、返回、可信度：验证✅ / 静态逆向⚠️）。
2. 在 `scripts/asc_api.py` 加最小封装，在 `scripts/assign.py`（或新脚本）加子命令。
3. 在 `tests/` 补离线用例（用 `tests/fake_asc.py`，**不要连真实站点**）。
4. 更新本文件「功能清单」、`README.md`、`skill.json` 的 `version` 与 `changelog`。
5. 站点改版重逆向方法见 `references/endpoints.md` §1.4。
