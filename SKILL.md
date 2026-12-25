---
name: asc-teacher-helper
description: 爱思创（www.aisichuang.net/tiku）教师教学工作助手。利用已记录的接口文档，帮教师直接完成班级教学事务。当前已实现功能 1：布置班级课堂练习（班测）/ 家庭作业——按老师描述的时间定位班级、创建对应的班测或作业；指定了题目就按题号/题名加题，没指定就从「已上过同一课次的同课程班级」参考取题。触发：布置班测/课堂练习/测试/作业、给某个时间的班出题、把这个题加到班测、参考上次同课程班的题等。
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
    班级,
    教学工作
  ]
metadata:
  user_visible: true
---

# 爱思创教师助手 · asc-teacher-helper

> 适用：爱思创（aisichuang.net）平台上的教师日常教学工作。
> 接口依据：`references/endpoints.md`（teacherHelper 接口文档快照，2026-12-25）
> + `references/class-test-work-write-api.md`（**班测 / 作业 写接口**补充，2026-12-25 静态逆向）。

## 功能清单

| # | 功能 | 状态 | 入口 |
|---|---|---|---|
| 1 | 布置班级课堂练习（班测）/ 家庭作业 | ✅ 已实现 | `scripts/assign.py` |
| 2+ | （随使用后续添加） | — | 见文末「扩展约定」 |

---

## 0. 鉴权（先看）

所有请求都走 `scripts/asc_api.py`（已统一节流 0.15s、错误分类），**不要自己另写 curl**。

凭据来源（优先级从高到低）：

1. 环境变量 `ASC_AUTH_JSON`：四个鉴权头的 JSON 字符串，或指向 JSON 文件的路径
   （`satoken / X-CSRFToken / csrftoken / sessionid`，也认短名 `token / csrf / sid`，可带 `role / id`）。
2. 默认凭据文件 `~/.config/asc-helper/auth.json`，由登录命令写入（chmod 600）：
   ```bash
   python3 scripts/asc_api.py login --phone <手机号>   # 密码终端交互输入，不落盘
   python3 scripts/asc_api.py whoami                   # 只显示 role/id，不显示 token
   ```
3. 都没有 → 把上面那条 `login` 命令告诉用户，让用户自己在终端执行；**绝不要在对话里索要或回显密码/token**。

- 报错 `未能读取到有效Token` / `Token无效` → 登录失效：让用户重新 `login`，不要说成“题目不存在/参数错”。
- 站点业务失败是 `code != 200`（`scripts/asc_api.py` 会抛 `AscError` 并带上 msg）；`code=500 网络出现错误…` 多半是参数/坏记录，**重试写操作前先看方案是否对**。

---

## 1. 功能 1：布置班级课堂练习 / 作业

### 1.1 先做需求解析（对话里完成，不动站点）

从老师的话里提出四项，缺的用默认（见 1.4）：

| 项 | 怎么定 |
|---|---|
| 类型 `kind` | 「课堂练习 / 班测 / 测试」→ `test`；「作业 / 家庭作业」→ `work` |
| 时间 | 先把「今天/明天/周六/下周三/12月27日」换成绝对日期 `YYYY-MM-DD`（以会话当前日期为准）；有时间段就带上 `--time 13:30` 或 `13:30-16:30`。**跨年、指代不明（如“周六”有歧义）→ 问用户**。 |
| 班级 | 用日期 + 时间段去匹配（`find-class`）；老师说了班名/班号就加 `--keyword` 或直接 `--class-id` |
| 题目 | 老师给了题号/题名 → `--questions "A0647,A0655"`；**没给 → 不加 `--questions`，自动从同课程已上过的班参考**（`--auto-ref` 是默认行为） |

### 1.2 找班（只读）

```bash
python3 scripts/assign.py find-class --date 2026-12-27 --time 13:30 --json
```

- **0 个命中** → 用输出里的 `other_same_day` 给老师看，问他是不是时间/班名记错了。
- **多个命中** → 把候选（id、班名、周几、时间段、第几次课）列给老师选，然后用 `--class-id <ID>` 继续。**不要猜。**
- **1 个命中** → 直接继续。

### 1.3 出方案（只读，必须给用户看）

```bash
python3 scripts/assign.py plan --kind test --class-id <ID> --date 2026-12-27 \
  [--questions "A0647,A0655"] [--time 13:30-16:30] [--name "..."] [--json]
```

`plan` 只读、不写站点。把下面几项摘要给老师确认（**不要贴整段 JSON**，用条列）：

- 班级（id + 班名）与第几次课
- 班测/作业名称
- 可见时间、答案可见时间
- 题目清单（题号 + 题名，共几道）
- 参考来源（自动参考时：哪个班、哪次班测/作业、为什么是它）
- `warnings`（如日期不在上课星期内）

老师确认无误（或改参数重新 `plan`）后，再走下一步。

### 1.4 落库（写站点 —— 必须用户明确确认后执行）

同参数把 `plan` 换成 `apply`：

```bash
python3 scripts/assign.py apply --kind test --class-id <ID> --date 2026-12-27 \
  [--questions "..."] [--json]
```

`apply` 会：建班测/作业 → 挂题 → 回读核验，并输出：

- 新 `id`、名称、挂题数量
- `readback`：回读到的题目数是否与预期一致、缺哪些
- 若「已创建成功但挂题失败」：**不要重复创建**；按回执提示用
  `add-questions --kind test --id <新ID> --questions "..." --apply` 续跑。

执行完向老师汇报：**类型、id、名称、题目数、可见时间**，以及任何 `warnings`。

### 1.5 给已有的班测/作业补题

```bash
python3 scripts/assign.py add-questions --kind test --id 29114 --questions "A0647"        # 预览
python3 scripts/assign.py add-questions --kind test --id 29114 --questions "A0647" --apply # 执行
```

- 已在该班测/作业里的题会自动跳过（不重复挂）。
- 也支持 `--kind work --id <workId>`。

### 1.6 看某班已有的班测 / 作业

```bash
python3 scripts/assign.py list --kind test --class-id <ID> --json
```

（用于核对是否已布置过、拿参考来源。）

### 1.7 默认值（都可在命令行覆盖，`plan` 里会显示）

| 项 | 默认 |
|---|---|
| 名称 | `第N次课 课堂练习` / `第N次课 作业`（N = 按 `startTime + weeks` 推算的第几次课）；算不出 N → `课堂练习MMDD` / `作业MMDD` |
| 描述 | 默认同名称（站点要求非空） |
| 班测可见时间 | 上课开始 → 上课结束 |
| 班测答案可见 | 下课 → 7 天后 23:59:59 |
| 作业可见时间 | 下课 → 下次上课开始（无下次课则 7 天后 23:59:59） |
| 作业答案可见 | 作业可见结束 → 再 7 天 23:59:59 |
| 题分 | 每题 100 |
| 班测类型 | `OI`（可选 OI/ACM/IOI，`--test-type`） |
| 题型 | 编程题 `5`（`--ques-type` 可改 1/2/6/7） |

可选覆盖：`--name`、`--describe`、`--score`、`--visible-start/--visible-end`、`--answer-start/--answer-end`
（时间格式 `YYYY-MM-DD HH:MM[:SS]`）、`--ref-class-id`、`--ref-test-id / --ref-work-id`、`--test-type`、`--ques-type`。

### 1.8 「没指定题目时」怎么参考（核心口径）

`--questions` 没给时会自动找参考（`scripts/assign.py::find_reference_questions`）：

1. **同课程班级**：`className/classroomName` 相同的其它班；比较时会把末尾的「周X班 / N班」排班后缀去掉再比。
   排除当前班；可用 `--ref-class-id` 指定。
2. **已经上过**：按 `startTime + weeks` 推算候选班的第 N 次课（N = 目标班这一天的课次）；
   该次课日期必须**早于**目标日期（已上过）。取时间上最接近的那一个班。
3. **对应的题目**：从该班已有的**班测**（或作业）里挑那一份——优先 `createTime` 落在该次课当天的，
   其次名称里带同一课次编号的，再其次该日期前最新的一份；
   用 `GET /teacher/getClassTestList?testId=`（作业用 `/workTeacher/workAllTopic`）读它的题目。
4. 参考的班级 / 班测名 / 为什么选它 会写进 `plan["reference"]`，要给老师看一眼确认。
5. **找不到可信参考** → 明确报错，让老师用 `--questions` 或 `--ref-class-id/--ref-test-id` 指定，
   **不要**随手拿一个不相干的班凑数。

### 1.9 题目解析规则

- `--questions` 逗号/空格/顿号分隔，逐项走 `POST /questionTk/getPage {title: ...}` 模糊查：
  先精确匹配 `displayId`（如 `A0647`），再精确题名，再「唯一结果」；**命中多条或 0 条都直接报错并列候选**，不猜。
- 也可以直接写 `id:<题库内部id>` 跳过搜索。
- 写进载荷的 `questionId` 是**题库内部 id**（`questionTk/getPage` 记录的 `id`，也是 `getTestList` 的 `tkId`），
  不是题号 `A0647`。

---

## 2. 坑与边界（必须遵守）

- 写接口（`/teacher/addTest`、`/teacher/addClassTestList`、`/workTeacher/updateWork`、
  `/workTeacher/addTWorkTopic`）来自**前端 bundle 静态逆向，尚未真机实测写**；首次用先小范围（一个班）验证。
- 任何写操作前必须先 `plan` 给用户确认，不能直接 `apply`。
- 站点写不可逆（删班测/作业有 `deleteTest`/`deleteWork`，本 skill 不提供自动删除）；不要重复创建。
- `getTestList` / `getWorkList` 不校验归属；不要拿别人的 testId 乱读。
- 站点有 `code=500 网络出现错误` 的万能错误（参数缺失/坏记录/缺题面都可能是它）：不要盲目重试，先看载荷。
- 全局限速：单请求 0.15s 节流已在 `AscClient` 里；翻页 `pageSize ≤ 50`。
- 不要把班记录整条打印出来：里面有 `classroomPassword`、`classroomBulletin` 等，`assign.py` 只输出安全字段，自己拼消息时也别带。
- 不显示 token / 密码 / `ASC_AUTH_JSON` 原文。

---

## 3. 命令速查

```bash
python3 scripts/asc_api.py login --phone 138xxxxxxxx   # 登录并保存凭据（密码交互）
python3 scripts/asc_api.py whoami                      # 看 role/id

python3 scripts/assign.py find-class --date 2026-12-27 --time 13:30
python3 scripts/assign.py list --kind test --class-id 12851
python3 scripts/assign.py plan  --kind test --class-id 12851 --date 2026-12-27
python3 scripts/assign.py plan  --kind work --class-id 12851 --date 2026-12-27 --questions A0647
python3 scripts/assign.py apply --kind test --class-id 12851 --date 2026-12-27 --questions A0647
python3 scripts/assign.py add-questions --kind test --id 29114 --questions A0647 --apply
```

可选环境变量：`ASC_AUTH_JSON`、`ASC_AUTH_FILE`、`ASC_BASE_URL`（测试用）、`ASC_PHONE`/`ASC_PASSWORD`（不推荐）。
所有子命令都支持 `--json`（返回结构化结果，便于在对话里核对字段）。

---

## 4. 扩展约定（功能 2+ 以后加）

1. 先在 `references/` 记清新接口（参数、返回、可信度：验证✅ / 静态逆向⚠️）。
2. 在 `scripts/asc_api.py` 加最小封装，在 `scripts/assign.py`（或新脚本）加子命令。
3. 在 `tests/` 补离线用例（用 `tests/fake_asc.py`，**不要连真实站点**）。
4. 更新本文件「功能清单」、`README.md`、`skill.json` 的 `version` 与 `changelog`。
5. 站点改版重逆向方法见 `references/endpoints.md` §1.4。
