# 爱思创平台 API 接口文档（www.aisichuang.net）

> **站点**：爱思创题库 / OJ（`https://www.aisichuang.net`）——Vue SPA + Java（Sa-Token），基于 HOJ 改造，**无官方 API 文档**。
> **文档来源**：全部内容来自前端 JS 静态逆向与真实账号实测，按「基础约定 → 接口速查 → 取数链 → 接口详情 → 坑与边界」组织。
> **整理时间**：2026-12-24（核对 `backend/app/asc/client.py`、`backend/tools/probes/`）。
> **配套实现**：[`backend/app/asc/client.py`](../backend/app/asc/client.py)（`AscOJ`）；实测探针：[`backend/tools/probes/`](../backend/tools/probes/)；实测报告：`data/phase0_*.md`。

## 目录

1. 基础约定
2. 接口速查
3. 典型任务取数链
4. 已知不可达 / 能力边界
5. 接口详情
   - 5.1 班级与成员
   - 5.2 班级文件与 OSS
   - 5.3 课次（test）
   - 5.4 学情评价（evaluation）
   - 5.5 课堂练习与测试 / 家庭作业
   - 5.6 OJ 题库（编程题）
   - 5.7 初赛题与初赛组卷
   - 5.8 复赛 / 比赛
   - 5.9 GESP 题库 / 考试
   - 5.10 学生侧提交与做题数据
6. 已知缺陷与易踩坑
7. 限速与出站约定
8. 复现与验证
9. 维护约定

---

## 1. 基础约定

### 1.1 基址与响应格式

- **基址**：`https://www.aisichuang.net/tiku`。下文所有端点路径均省略该前缀（即 `/foo` 实际为
  `https://www.aisichuang.net/tiku/foo`）。
- **统一响应**：`{"code": 200, "msg": "...", "data": ...}`，`code != 200` 即业务失败。
- **全局鉴权**：站点对 `/tiku/**` 有全局鉴权，**未带 token 时连编造的假路径也回同一句
  `code=500 未能读取到有效Token`** —— 所以「端点是否存在」只能拿有效会话跑一次，
  HTTP 层区分不了（真不存在的路径是 HTTP 404 的只有 `/api/admin/problem/get-problem-cases`
  这类显式例外）。
- **非 JSON 端点**：`POST /oss/uploadOSS` 成功时响应体就是 URL 纯文本，不是响应信封；
  OSS 直链（`https://aisichuang.oss-cn-beijing.aliyuncs.com/...`）走普通 HTTP 状态码，不是站点端点。

### 1.2 鉴权（已验证）

1. `GET /api/profile` → `data.csrftoken`（未登录可访问）。
2. `POST /login/loginByPassword`，body `{"phone", "password"}` →
   `data.tokenValue`（可能嵌在 `data.tokenInfo.tokenValue`，两种形态都要兼容）、
   `sessionid`、`csrftoken`、`role`、`id`。
3. 之后每个请求带四个头：`satoken`、`X-CSRFToken`、`csrftoken`、`sessionid`。
4. 建议带浏览器 `User-Agent` 与 `Referer: https://www.aisichuang.net/`。
5. `role` 实测值：教师为字面 `teacher`，管理员为 `admin`（`role` 含 `admin` 判管理员）。

登录响应示意（字段以实测为准）：

```json
{
  "code": 200,
  "msg": "...",
  "data": {
    "tokenValue": "...",
    "sessionid": "...",
    "csrftoken": "...",
    "role": "teacher",
    "id": 487
  }
}
```

> **登录失败 ≠ 会话过期**：登录接口本身被判「Token 无效」通常是账号密码不对（或站点要求人机验证），
> 不应报成「已有会话失效」。`AscOJ.login()` 在此专门转成普通业务错误。

### 1.3 可信度分级

- **✅ 已验证**：真机实测通过。学生侧来自早前项目；教师侧来自 Phase 0（2026-09-17 真实教师账号，
  报告 `data/phase0_report.md`）；2026-09-20/21 初赛 / GESP / OJ 题库 / 复赛段由真管理员
  （尾号 4520）会话复测；2026-09-27 起学生侧 OJ 数据（growth / grounding）由真实教师会话逐条复测。
- **⚠️ 静态逆向**：从前端 JS（主包 `app.<hash>.js` + 教师 chunk）静态还原，方法与参数来自 webpack
  模块源码，未经真实账号实测。**站点改版后 chunk 哈希会变，别照抄旧名**。
- **❌ 实测不可用**：真机跑过且失败，留证见 [第 4 节](#4-已知不可达--能力边界)，不要再重复找。

### 1.4 站点改版后重新逆向的方法

抓首页 HTML 拿到新的 chunk hash → 下载 `app.<hash>.js` 提取路由表（`path:"..."` 与 `chunk-xxxx`
的对应）→ 定点下载教师相关 chunk → `grep -o 'url:"[^"]*"'` 提取端点。

> 页面 chunk 里的 `Object(n.v)(t)` 这类别名只说明「调的是某个 api 模块」，端点的 url 字面量要在
> **定义那个模块的文件**里找（该模块经 app 主包定义，不在页面 chunk 里）。参数以调用点为准。

### 1.5 通用错误语义速记

| 响应 | 含义 / 处理 |
|---|---|
| `code=500 未能读取到有效Token` | 未登录 / 令牌失效（助手侧统一转 401 要求重登） |
| `code=500 网络出现错误，请刷新界面!` | 站点万能错误：参数缺失、坏记录、题面缺失、后端异常都可能是它；**不要当网络抖动重试了事**，按各接口的坑排查 |
| `code=500 暂无操作权限` | 当前角色无权限（如 teacher 调 admin 专属写接口） |
| `code=1000 ...` | 业务校验失败（如删除非空题库：`删除失败，请先删除试题！`） |
| `code=0 ...` | 业务拒绝 / 无数据（如 `班级不存在`、`未查询到数据`） |
| HTTP 404 | 真正不存在（如 HOJ 上游用例读接口） |

---

## 2. 接口速查

> 一行一端点。参数、返回字段、踩坑见[第 5 节](#5-接口详情)对应域。
> 状态：✅ 真机实测通过 · ⚠️ 静态逆向或半验证 · ❌ 实测不可用。
> 「客户端」列 = [`backend/app/asc/client.py`](../backend/app/asc/client.py) 里 `AscOJ` 的封装方法名
> （「—」= 尚未封装，要用先加封装）。

### 2.1 鉴权（登录）

| 方法 | 端点 | 用途 | 状态 | 客户端 |
|---|---|---|---|---|
| GET | `/api/profile` | 取 `csrftoken`（未登录可访问） | ✅ | `login` |
| POST | `/login/loginByPassword` | 手机号 + 密码登录，回 `tokenValue/sessionid/csrftoken/role/id` | ✅ | `login` |

### 2.2 班级 / 成员

| 方法 | 端点 | 用途 | 状态 | 客户端 |
|---|---|---|---|---|
| GET | `/classroomAdmin/getClass` | 班级列表（教师 = 名下；管理员 = 全机构） | ✅ | `get_classes` |
| GET | `/classroomTeacher/getByRoomId` | 单班详情（含上传开关当前值） | ✅ | `get_classroom` |
| GET | `/stundent/ClassMembers` | 班级成员（`realName/nickName/id`） | ✅ | `class_members` |
| GET | `/classroomTeacher/updateBulletin` | 改班级公告（写） | ⚠️ | — |
| POST | `/teacher/addStudent` | 加学生（写） | ⚠️ | — |
| POST/GET | `/teacher/delTeacherClass` | 删班级（写，危险） | ⚠️ | — |

### 2.3 班级「文件」/ OSS

| 方法 | 端点 | 用途 | 状态 | 客户端 |
|---|---|---|---|---|
| GET | `/student/getClassFile` | 某班已上传文件列表（`classId + studentId + role` 三件套） | ✅ | `class_files` |
| GET | `/rmclassfile` | 删单个文件（参数是**行的 id**） | ✅ | `delete_class_file` |
| GET | `/classroomTeacher/getClassFileUploadSetting` | 读该班文件上传开关 | ✅ | `get_class_file_upload_setting` |
| GET | `/classroomTeacher/updateClassFileUploadSetting` | 改该班上传开关（写） | ✅ | `set_class_file_upload_setting` |
| GET→POST→POST | `/oss/policy` → OSS 直传 → `/shangchuanwenjian` | 上传班级文件三步 | ⚠️ | — |
| POST | `/oss/uploadOSS` | 题面插图上传（**响应体即 URL 纯文本**，非 JSON） | ✅ | `upload_oss` |
| GET | `/oss/getStsToken` | 取 STS 三件套（仅上传权限，不能枚举/下载桶） | ✅ | — |
| HEAD | `https://aisichuang.oss-cn-beijing.aliyuncs.com/<name>` | 文件直链取体积/真实类型/死链（**匿名**，非站点端点） | ✅ | `head_file` |

### 2.4 课次（test）

| 方法 | 端点 | 用途 | 状态 | 客户端 |
|---|---|---|---|---|
| GET | `/teacher/getClassTestList` | 班级课次列表 | ✅ | `get_class_test_list` |
| POST | `/teacher/addTest` | 建课次 | ⚠️ | `add_test` |
| GET | `/teacher/getTestDetailById` | 课次详情（参数名 `id`） | ⚠️ | `get_test_detail_by_id` |
| POST | `/teacher/addClassTestList` | 批量建课次 | ⚠️ | — |
| GET | `/teacher/getTestBySomeone` | 按人查课次 | ⚠️ | — |
| POST | `/teacher/deleteTest` | 删课次（危险） | ⚠️ | — |
| GET | `/test/getTestDetailById` | 课次详情（与 `/teacher/getTestDetailById` 并列的静态逆向版） | ⚠️ | — |

### 2.5 学情评价（evaluation）

| 方法 | 端点 | 用途 | 状态 | 客户端 |
|---|---|---|---|---|
| GET | `/evaluation/evaluationPage` | 待审核评价列表（也是历史语料拉取来源） | ✅ | `evaluation_page` |
| GET | `/evaluation/lookEvaluationDraft` | 按生×课次查 已提交评价/草稿/积分记录 | ✅ | `look_evaluation_draft` |
| POST | `/evaluationDraft/addOrUpdateEvaluationDraft` | 存站点草稿（写） | ✅ | `save_evaluation_draft` |
| POST | `/evaluation/addEvaluation` | 正式提交评价（写） | ✅ | `add_evaluation` |
| POST | `/evaluation/updateEvaluation` | 改评价（写） | ⚠️ | `update_evaluation` |
| GET | `/evaluation/checkEvaluation` | 审核展示开关 | ⚠️ | `check_evaluation` |
| POST | `/miniProgram/awardScore` | 奖励积分（写） | ✅ | `award_score` |
| GET | `/evaluation/getEvaluationByClassIdAndStudentId` | 按生×班查评价 | ❌ 500 | — |

### 2.6 课堂练习与测试 / 家庭作业

| 方法 | 端点 | 用途 | 状态 | 客户端 |
|---|---|---|---|---|
| GET | `/student/getAllTest` | 班级测试列表（`{list,total}`） | ✅ | `get_all_test` |
| GET | `/student/getTestDetail` | 单生某测试完成情况（`NumberOfPasses/sum`） | ✅ | `get_test_detail` |
| GET | `/student/getTestList` | 某测试的**题目清单**（`userId+testId`；`userId`=学生则带逐题 `is_do/score`） | ✅ | `get_test_list` |
| GET | `/student/getTestRanking` | 某测试排行（题目列表降级来源） | ✅ | `get_test_ranking` |
| GET | `/student/getAllWork` | 班级作业列表（**班级级**，换 `studentId` 结果不变） | ✅ | `get_all_work` |
| GET | `/student/getWorkList` | 单生作业逐题明细（与 `getTestList` 同形） | ✅ | `get_work_list` |
| GET | `/student/getWorkRanking` | 某作业**全班**成绩（一次拿全） | ✅ | `get_work_ranking` |
| GET | `/workSub/getSubListNow` | — | ❌ 500 | `work_sub_list_now` |

### 2.7 学生侧 OJ 提交（growth / grounding 数据源）

| 方法 | 端点 | 用途 | 状态 | 客户端 |
|---|---|---|---|---|
| GET | `/studentSubmitTkRecords/pagePlus` | 按**题名**（模糊）拉提交流水（单数 = 题库公开提交；对部分学生**严重不全**） | ✅ | `submissions` |
| GET | `/studentsSubmitTk/pagePlus` | 某**题全站**提交（复数；`name`=题号，`userId` 可精确过滤） | ✅ | `problem_submissions`（按生×题） |
| GET | `/studentsSubmitTk/getPageByUserId` | 某生**跨题全部**题库提交（`userId` 必传；按 `questionTk` 顺序，含代码） | ✅ | `all_submissions` |
| GET | `/studentsSubmitTk/getOneBySubId` | 单条提交详情（`subCode`=代码全文；参数是 `id`） | ✅ | `detail` / `get_one_submission` |
| GET | `/student/getTakeNotes` | 个人中心「练习」页 = **该生做过的全部题**（比流水权威） | ✅ | `take_notes` |
| GET | `/studentsSubmitTk/getUserSubmit` | 个人中心「题目展示」= 通过/提交计数 | ✅ | — |
| POST | `/questionTk/getPage` | 题库分页（按题名/题号查记录） | ✅ | `question_page` / `question_tk_page` |
| POST | `/questionTk/getDetailById` | 题库详情（`{questionId,userId}` → `data.all`=整篇 markdown 题面） | ✅ | `question_detail_by_id` |
| GET | `/student/getTestQuestionInput` / `/student/getWorkQuestionInput` | 测试点 input/output | ❌ 500 | — |

### 2.8 OJ 题库（编程题，出题辅助用）

| 方法 | 端点 | 用途 | 状态 | 客户端 |
|---|---|---|---|---|
| POST | `/questionTk/getPage` | 题库列表（查重/复查题号） | ✅ | `question_tk_page` |
| GET | `/lable/TkChooseQuestion` | 建题标签（知识点/课程/来源） | ✅ | `problem_labels` |
| GET | `/difficulty/getDifficultyList` | 难度基准列表 | ✅ | `problem_labels` |
| POST | `/api/admin/test_case` | 上传测试用例 zip（HOJ 风格 1.in/1.out） | ✅ | `upload_test_case` |
| POST | `/api/admin/problem` | 建 OJ 编程题 | ✅ | `create_problem` |
| POST | `/api/admin/problem/update` | 改 OJ 编程题 | ✅ | `update_problem` |
| GET | `/api/getProblemOjDto` | 按内部 id 读回题目全量（含 `testCase` OSS 直链） | ✅ | `get_problem_oj_dto` |
| GET | `/api/deleteTk` | 删 OJ 题（慢接口） | ✅ | `delete_problem_tk` |
| GET | `/admin/tkIsShow` | 题目显隐切换 | ⚠️ | — |
| GET | `/api/admin/problem/get-problem-cases` | 读用例内容（HOJ 上游接口） | ❌ 404 | — |

### 2.9 初赛题与初赛组卷

| 方法 | 端点 | 用途 | 状态 | 客户端 |
|---|---|---|---|---|
| GET | `/paper/page` | 初赛试卷列表（`state="0"`=初赛） | ✅ | `paper_page` |
| GET | `/paper/getPaperById` | 试卷详情（判存在/复查落卷） | ✅ | `get_paper_by_id` |
| DELETE | `/paper/deletePaper/{id}` | 删试卷（**只认路径参数**） | ✅ | `delete_paper` |
| POST | `/paper/getXTPage` | 初赛题列表 | ✅ | `get_xt_page` |
| GET | `/paper/findProblemById` | 按 problemId 读题详情 | ✅ | `find_problem_by_id` |
| GET | `/paper/getKnowledge` | 组卷框架知识点 | ✅ | `get_knowledge` |
| POST | `/paper/queryXTByParam` | 组卷选题检索 | ✅ | `query_xt_by_param` |
| POST | `/paper/createSingleChoice` | 建初赛单选题（仅 admin） | ✅ | — |
| POST | `/paper/createProcess` | 建阅读题 | ⚠️ | — |
| POST | `/paper/updateProblem` | 改题（仅 admin） | ✅ | — |
| DELETE | `/paper/deleteProblem` | 删题（query 参数） | ✅ | — |
| GET | `/paper/problemIsShow` | 题目显隐切换 | ⚠️ | — |
| POST | `/paper/createPaper` | 建卷/题入卷/定分（同一端点三语义） | ✅ | `create_paper` |
| POST | `/paper/saveFrameworkParams` | 存组卷框架 | ✅ | `save_framework_params` |
| POST | `/paper/updatePaper` | 改试卷基本信息（**不落题目**） | ✅ | `update_paper` |
| GET | `/admin/cs/setIsShow` | 显隐切换 | ❌ teacher 会话 | — |

### 2.10 GESP 题库 / 考试

| 方法 | 端点 | 用途 | 状态 | 客户端 |
|---|---|---|---|---|
| GET | `/gesp/student/getListLabelCode` | 考级/真题年份/模考年份标签表（`examAdd` 三个 id 的唯一依据） | ✅ | `gesp_label_codes` |
| POST | `/gesp/teacher/examAdd` | 建考试 | ✅ | `exam_add` |
| GET | `/gesp/teacher/examInfo` | 考试详情（单选/判断 + totalScore） | ✅ | `exam_info` |
| POST | `/gesp/teacher/addExamQues` | 提交单选/判断入卷（**整体替换**） | ✅ | `exam_ques_add` |
| POST | `/gesp/teacher/addExamProgramItem` | 挂编程题（**整体替换**，按 displayId） | ✅ | `exam_program_add` |
| GET | `/gesp/teacher/listExamProgramItem` | 已挂编程题列表（题号读回口） | ✅ | `exam_program_list` |
| GET | `/gesp/teacher/examRemove` | 删考试（参数 `examId`） | ✅ | `exam_remove` |
| POST | `/gesp/teacher/addExamDraft` | 存考试草稿（与提交分仓） | ✅ | — |
| GET | `/gesp/teacher/getExamDraft` | 读考试草稿 | ✅ | — |
| GET | `/gesp/teacher/getListLabel` | 分类 / 子分类标签 | ✅ | — |
| GET | `/gesp/teacher/getAllColor` | 标签颜色表 | ✅ | — |
| POST | `/gesp/teacher/getQuesBankList` | 题库列表 | ✅ | — |
| POST | `/gesp/teacher/addQuesBank` | 新建/编辑题库（带 `id` 即 upsert） | ✅ | — |
| GET | `/gesp/teacher/removeQuesBank` | 删题库 | ✅ | — |
| POST | `/gesp/teacher/questionList` | 题目列表（模糊搜题名） | ✅ | — |
| GET | `/gesp/teacher/question` | 单题详情（`qid`=内部 id） | ✅ | — |
| POST | `/gesp/teacher/addQuesItem` | 往题库加题 | ✅ | — |
| POST | `/gesp/teacher/updateQuestion` | 按记录整体更新 | ✅ | — |
| GET | `/gesp/teacher/questionDelete` | 删题（内部 id） | ✅ | — |
| POST | `/gesp/teacher/addLabel` | 新建标签/子项（兼编辑分类） | ✅ | — |
| POST | `/gesp/teacher/updateLabel` | 编辑子项 | ✅ | — |
| GET | `/gesp/teacher/delLabel` | 删标签/子项 | ✅ | — |
| POST | `/gesp/teacher/examList` | 考试列表 | ✅ | — |
| POST | `/gesp/teacher/addProgram` | —（**全站零引用，死代码**） | ⚠️ | — |

### 2.11 复赛 / 比赛

| 方法 | 端点 | 用途 | 状态 | 客户端 |
|---|---|---|---|---|
| GET | `/race/getRaceList` | 比赛列表 | ✅ | — |
| GET | `/race/getRaceIllustrate` | 比赛信息 + 说明（必须带 `userId`） | ✅ | — |
| GET | `/race/getRaceRanking` | 比赛排行（分页参数是 `size/current`） | ✅ | — |
| GET | `/race/getTopicList` | 学生视角题目列表（带作答状态） | ✅ | — |
| GET | `/race/getTopicDetail` | 题目详情 | ✅ | — |
| GET | `/race/getQuestionListbyRaceId` | 已挂题目回显 | ✅ | — |
| GET | `/race/getAllQuestion` | 挑编程题数据源（同 OJ 题库） | ✅ | — |
| POST | `/teacherRace/setTeacherRace` | 建赛 | ✅ | — |
| POST | `/teacherRace/updateRace` | 改赛 | ✅ | — |
| GET | `/teacherRace/updateRaceById` | 建赛表单回显 | ✅ | — |
| POST | `/teacherRace/updateTeacherTopic` | 题目挂进/替换比赛 | ✅ | — |
| GET | `/teacherRace/deleteTeacherRace` | 删赛 | ✅ | — |
| GET | `/race/writeRaceRanking` | 导出 Excel | ⚠️ | — |
| GET | `/race/raceIsShow` | 比赛显隐 | ⚠️ | — |

---

## 3. 典型任务取数链

> 「某个任务该走哪几条端点」——命中即止，别「都试一遍」。

| 想拿什么 | 端点链（→ 命中即止） |
|---|---|
| 某课次/某测试的**题目清单** | `getTestList {userId, testId}` |
| 单生某测试**逐题明细**（`is_do`/`score`/逐次提交 `allSubRecords`） | `getTestList {userId=学生, testId}` |
| 单生某测试**通过数** | `getTestDetail {studentId, testId}` → `NumberOfPasses`/`sum` |
| 某作业**全班成绩** | `getWorkRanking {workId}` |
| 单生某作业**逐题明细** | `getWorkList {userId, workId}`（**先过归属锁**：站点自己不校验作业属不属于该班） |
| **某次提交的代码/判定** | `getOneBySubId {id}`，批量 0.15s 间隔（**先证明 `subId` 属于该生该课次** —— 站点不校验归属） |
| 学生「**做过的全部题**」 | `getTakeNotes {studentId, …}` ← **权威源**；提交流水 `pagePlus` 只是子集 |
| 个人中心**通过题数** | `getUserSubmit {userId}`（`passQuestionCount`；与题单 `passTotal` 略有出入，以题单为准） |
| 某题**全站提交** | `studentsSubmitTk/pagePlus {name=题号, userId}`（`userId=0`=全站） |
| 某生**跨题全部提交** | `studentsSubmitTk/getPageByUserId {userId}`（`displayId`/`title` 为空，需再按 `questionTk` 反查题号） |
| **题面**（任意题） | `questionTk/getPage {title}` 拿内部 id → `getProblemOjDto {problemId}`；读不到时降级 `questionTk/getDetailById {questionId, userId}` |
| **题面**（站点「题库→点进一题」同款，含 `data.all`） | `questionTk/getDetailById {questionId, userId}` |
| **测试数据（用例）** | 无接口；仅约 1/5 的题可经 `getProblemOjDto` 的 `testCase`（OSS zip 直链）拿到 —— 见 [5.6](#56-oj-题库编程题) 小节末 |
| **课次维度**（班级内练习 vs 课外刷题） | 唯一来源是**课次链**：`getAllTest(classId)` → 课次 → `getTestList(userId, testId)`；**任何 `pagePlus` 都没有班级/课次维度** |

---

## 4. 已知不可达 / 能力边界

- `GET /evaluation/getEvaluationByClassIdAndStudentId` → 恒 `code=500`（用 `lookEvaluationDraft` 替代）。
- `GET /workSub/getSubListNow` → 恒 500，弃用。
- `GET /student/getTestQuestionInput`、`GET /student/getWorkQuestionInput` → 各种参数都只回通用 500，证实不了存在。
- `GET /api/admin/problem/get-problem-cases`（HOJ 上游的用例读接口）→ 本站是**真 HTTP 404**。
- **测试数据**：除 `getProblemOjDto.testCase`（约 1/5 的题有，OSS zip 直链、匿名可下）外，
  **站点没有任何「按题读用例内容」的接口**；OSS 桶匿名列举 403；`/oss/getStsToken` 只给上传权限
  （签名后 List/Get 均 AccessDenied）；题目附件字段全库为空。⇒ ~80% 的题用例在公开 API 上拿不到。
- `GET /clazz/student/question`（题面）**只在学生会话下通**，助手教师会话恒 500 —— 教师侧题面走
  `questionTk/getDetailById`。
- `GET /user/getMyself` → 2026-09-23 起两种会话都 500，`creater` 一律写「爱思创」不取会话名。
- `POST /oss/uploadOSS` → **无删除接口**，传上去的图留在站点 OSS（调用方须自行按内容复用，别重复上传）。
- `GET /studentSubmitTkRecords/pagePlus` → 有**毒记录**缺陷（个别坏记录毁掉整个分页窗口），
  绕过办法见 [6.1](#61-pageplus-的毒记录缺陷)。
- `GET /api/deleteTk` → 读操作偏慢（60s 客户端稳定），**超时 ≠ 没删成**，以 `getPage` 复查为准。
- `/tiku/**` 全局鉴权：**未带 token 时假路径也回 `code=500 未能读取到有效Token`**，HTTP 层区分不了
  「存在 / 不存在」。
- **教师会话拿不到「某生某题」的提交记录**：六种带学生身份的组合均 0 条（见 [6.3](#63-教师会话下拿不到某生某题的提交记录)）。
- **站点写操作**（出题/建卷/发布等）由本仓策略收口：经管理员审核后执行；班级文件上传开关是唯一例外。

---

## 5. 接口详情

### 5.1 班级与成员

| 端点 | 方法 | 参数 | 状态与备注 |
|---|---|---|---|
| `/classroomAdmin/getClass` | GET | `page,pageSize,search` | **[已验证]** 实测 total=187；记录字段：`id, className, classroomName, classroomNum, classroomStuNum, season, startTime, endTime, weeks, isDelete, isOver, announcements, branchSchool, classroomBulletin, classroomCreateTeacher, classroomCreateTime, classroomDescribe, classroomFileUpload, haveTime, newWork, classroomPassword`。**实测字段语义**：`classroomNum` 是课次号列表 `[1,2,…,N]`（取 max 即总课次，非整数！）；原生 `season` 用单字且**夏季写作“暑”**；`startTime` 为 `YYYY-MM-DD`；`haveTime` = **上课时间段**（如 `13:30-16:30`、`17:20-20:20`、`08:00-12:00`，187 班实测）；`weeks` 是星期名 JSON 数组（轮课日，187 班实测分布：1 天 81 班=春秋长线每周一次、7 天 53 班=寒暑假期每天上课、2-6 天为冲刺/一对一；展示规则：全周→“每天”、单日→“每周六”、多日→“周六、周日”按周一~周日排序，见 `app/util.py:weeks_display`）。年份/季度标记可靠来源：`season` + `startTime` |
| `/classroomTeacher/getByRoomId` | GET | `classId` | **[已验证]** 返回单个班级详情对象；`classroomFileUpload` 即文件上传开关当前值（1/0） |
| `/classroomTeacher/updateBulletin` | GET | 待验证 | [静态逆向] 更新班级公告 |
| `/stundent/ClassMembers` | GET | `classId` | **[已验证]** 返回数组，成员字段：`realName, nickName`（注意大写 N）`, id`；路径拼写错误是站点原生如此 |
| `/teacher/addStudent` | POST | 待验证 | [静态逆向] 添加学生 |
| `/teacher/delTeacherClass` | POST/GET | 待验证 | [静态逆向] 删除班级（危险，不自动探测） |

> 成员响应兼容：真机是裸数组；部分部署/网关会包成 `{records:[...]}` 或 `{list:[...]}`。
> `AscOJ.members_of` 统一兼容；落库型调用方用 `strict=True`，形状不认识时抛错而不是当空名册。

### 5.2 班级「文件」/ OSS

站点每个班 `classCenter/Navigation` 下有一条 `{path:"file", title:"爱思创 - 文件"}` 子路由
（页面 chunk `chunk-3ae29d8a.<hash>.js`，模块 `92ab`；列表调用落在 app 主包 `7ef9` 模块）。
页面给教师三样：文件上传开关、「管理文件」（切换删除列）、「上传文件」；
表格四列 文件名称/上传时间/上传人/下载（下载列是 `el-link href=address`）。
教师对**自己班**有删/改开关的权限。

| 端点 | 方法 | 参数 | 状态与备注 |
|---|---|---|---|
| `/student/getClassFile` | GET | **`classId` + `studentId`（必须）+ `role`** | **[已验证 2026-09-25]** 某班已上传文件列表；`data` 为行数组，行字段 `id / fileName / fileDescribe / fileUploadTime / fileUploadMan / fileClassroom / address`（下载直链）`/ download / role`。**⚠️ `studentId` 必填且非空** —— 站点用它定位「当前查看者」；只传 `classId`（或 `studentId=""`）后端抛异常、统一回 `code=500 网络出现错误，请刷新界面！`，一次也读不到。`studentId` **不是**班里的学生，而是**查看者本人**的 id（教师会话下即教师 id，实测 487 读到自己的班文件）。`role` 站点**不校验**（teacher/admin/student/空串/乱值五种取值返回行完全一致，故管理员会话照带无风险） |
| `/rmclassfile` | GET | `id`（行的 id，**不是 classId**） | **[已验证 2026-09-26]** 删除单个文件（不可逆）；站点删前弹确认框。真机复验：拿审计里报「已删除 ok」的 4 个文件去站点复查，**全都真的没了**（两个班直接空了）—— 参数就是行的 `id` |
| `/classroomTeacher/getClassFileUploadSetting` | GET | `classId` | **[已验证 2026-09-25]** 读该班「文件上传开关」；`data` 实测为整数 `1`/`0`（页面按 `1===data \|\| true===data` 判）。班不存在时回 `code=0 msg=班级不存在`（业务拒绝，不是 500） |
| `/classroomTeacher/updateClassFileUploadSetting` | GET | `classId, fileUploadEnabled`（1/0） | **[已验证 2026-09-28·用户实跑]** 改该班「文件上传开关」；站点写操作。助手侧唯一用例是「一键关上传」，2026-09-28 由教师在界面真跑一次「一键关闭所有班级上传」，回执与功能均正常 |
| `/oss/policy` → 直传 OSS → `/shangchuanwenjian` | GET→POST→POST | 见下 | [静态逆向] 上传文件三步：① `GET /oss/policy` 拿 `{accessId, policy, signature, dir, host}`；② 直传阿里云 OSS（host，表单带 key=文件名）；③ `POST /shangchuanwenjian` 落 `{fileName, address(host+"/"+文件名), fileDescribe, fileUploadMan, fileClassroom}`（上传页 chunk `chunk-6503c412.<hash>.js`） |
| `/oss/uploadOSS` | POST | multipart 字段 `file`（无额外表单） | **[已验证 2026-09-30 真机，教师会话]** 题目编辑器（mavon-editor，「添加试题/教师新建题目」共享 chunk）的**插图上传通道 —— 不是死代码**（2026-09-23 的「不需要」结论已作废）。**HTTP 200 响应体就是图片 URL 纯文本**（不是 `{code,data}` JSON 包裹，故 `AscOJ._request` 加了 `raw=True` 通道），形如 `https://aisichuang.oss-cn-beijing.aliyuncs.com/<yyyy-MM-dd>/<uuid>.<ext>`；**无内容校验**（文本冒充 .png 也收）；**无删除接口**（同图重传留双份 → 调用方必须自行落 image_map 复用）。发布链路的题面插图走它，`AscOJ.upload_oss` |
| `/oss/getStsToken` | GET | 无 | **[已验证]** 取 STS 三件套（仅上传权限，不能枚举/下载桶） |

> **文件直链是 aliyun OSS（不是站点端点）**：`address` =
> `https://aisichuang.oss-cn-beijing.aliyuncs.com/<文件名>`。
> `HEAD` 它（2026-09-26 实测，**不需要登录**）能拿到 `Content-Length`（体积）、`Content-Type`
> （真实类型）、`Last-Modified`，并识别**死链** —— 抽查 24 个文件有 1 个 404，且某些班级里
> 植物大战僵尸那几个 zip 已经 404 而**记录仍在站点的文件列表里**（实体没了、行还在）。
> 测试点/附件直链同理可用。助手侧对它的出站**收口在 `AscOJ.head_file`**（同一道并发闸 +
> 礼貌间隔 + https 主机白名单，防 SSRF），明细见
> [`design/2026-09-26-班级文件识别与清理.md`](../design/2026-09-26-班级文件识别与清理.md) §4。
>
> teacherHelper 侧只落了**查看/删/开关/识别/导出**几条（上传暂不做）；本工具把删除
> （**单个与批量**）**收窄到管理员**，普通教师只能查看 —— 这是策略，不是站点限制。
> 见 `app/routes/class_files.py` 与 AGENTS.md。

> **逆向方法提醒**：页面 chunk 里的 `Object(n.v)(t)` 这类别名只说明「调的是某个 api 模块」，
> 端点的 url 字面量要在**定义那个模块的文件**里找（该模块经 app 主包定义，不在页面 chunk 里）——
> 2026-09-25 首版只按 `url:"..."` grep 页面 chunk，漏了主包，参数也就照抄了半截
> （`classId` 而已），于是线上 192 个班全灭。**参数以调用点为准：列表接口的 `params` 是
> `{...class_List}` = `{studentId, classId, role}` 三件套。**

### 5.3 课次（test，对应「每次课」）

| 端点 | 方法 | 参数 | 状态与备注 |
|---|---|---|---|
| `/teacher/addTest` | POST | 待验证 | [静态逆向] 新建课次；**日期字段以 getClassTestList 非空返回的字段为准**（样本班返回空列表，尚未见字段） |
| `/teacher/addClassTestList` | POST | 待验证 | [静态逆向] 批量建课次 |
| `/teacher/getClassTestList` | GET | `classId,page,pageSize` | **[已验证]**（样本班暂无课次，返回空数组） |
| `/teacher/getTestBySomeone` | GET | 待验证 | [静态逆向] 按人查课次 |
| `/teacher/deleteTest` | POST | 待验证 | [静态逆向] 删课次（危险，不自动探测） |
| `/teacher/getTestDetailById` | GET | `id` | [静态逆向] 课次详情（题目列表候选来源之一） |
| `/test/getTestDetailById` | GET | `id` | [静态逆向] 课次详情（并列版本） |

### 5.4 学情评价（evaluation）

| 端点 | 方法 | 参数 | 状态与备注 |
|---|---|---|---|
| `/evaluation/evaluationPage` | GET | `page,pageSize,search` | **[已验证]**（样本教师暂无历史记录，total=0）；审核列表；记录含 `classId,className,teacherName,studentName,updateTime,state`（1=已审核）；**也是历史语料的拉取来源** |
| `/evaluation/getEvaluationByClassIdAndStudentId` | GET | `classId,studentId` | ❌ **实测 500（“网络出现错误”）**，疑似要求已存在评价；**可弃用**——`lookEvaluationDraft` 已覆盖同一能力 |
| `/evaluation/addEvaluation` | POST | 见下方载荷 | **[已验证·真实站点 2026-09-17]** 正式提交评价（等同站点「提交学情」），载荷含 `state:0, display:0`，提交后站点侧为待审核 |
| `/evaluation/updateEvaluation` | POST | 同上，带 `id` | [静态逆向] 更新评价 |
| `/evaluation/checkEvaluation` | GET | `id,display` | [静态逆向] 审核；display=1 展示 / 0 不展示 |
| `/evaluation/lookEvaluationDraft` | GET | `studentId,classId,classNum` | **[已验证]** 返回 `{state, evaluation, evaluationDraft, scoreRecord}`（无记录时仅 state+scoreRecord 键）；`state=="已有评价"` 时表单锁定 |
| `/evaluationDraft/addOrUpdateEvaluationDraft` | POST | 见下方载荷 | **[已验证·真实站点 2026-09-17]** 暂存草稿（站点原生草稿机制）；助手「存站点草稿」按钮即用它，载荷 `{classNum, 五维文本, studentId, classId}`（未带 school 亦可），站点评价页可见 |
| `/miniProgram/awardScore` | POST | `studentId,classId,classNum` + 五维分数 | **[已验证·真实站点 2026-09-17]** 奖励积分；四维满分硬编码 10/20/30/40（teacherSuggestion 0）；`lookEvaluationDraft` 返回的 `scoreRecord`（camelCase 键）有值即已积分；助手行内「积分」按钮用它，已积分的显示“已积分·总分”并禁用 |

**评价载荷**（从前端 `condition-evaluate` 页还原，确定可信）：

```json
{
  "classNum": 1,
  "workCondition": "作业情况……",
  "classroomPerformance": "课堂表现……",
  "acquisitionOfKnowledge": "知识掌握……",
  "practiceSituation": "练习情况……",
  "teacherSuggestion": "老师建议……",
  "studentId": 123, "classId": 45, "school": "...", "className": "...",
  "state": 0, "display": 0
}
```

前端表单校验：五个文本维度均 required。

**导回站点已有评价的正确姿势（2026-09-17 实测确认）**：`/evaluation/evaluationPage` 只列待审核项，
**不能**用它导入教师自己的历史评价（实测 total=0）；应逐生调用 `lookEvaluationDraft`
（studentId+classId+classNum），已提交的评价在返回的 `evaluation` 字段中（五维文本齐全），
`state=="已有评价"`。teacherHelper 的「导入站点已有评价」按钮即按此法实现（逐生调用，回写草稿
submitted 态 + 自动沉淀语料库，source=`asc:{class}:{lesson}:{student}` 幂等去重）。

### 5.5 课堂练习与测试 / 家庭作业

> 2026-09-17 Phase 2 实测，是学情评价的数据源。

| 端点 | 方法 | 参数 | 实测结果 |
|---|---|---|---|
| `/student/getAllTest` | GET | `studentId,classId,page,pageSize` | **[已验证]** 班级的课堂练习与测试列表，`{list,total}`；条目字段：`testid, testName, createTime, endTime, sum`（题目数）`, socres, isSubmit, crater`（创建人） |
| `/student/getTestDetail` | GET | `studentId,testId` | **[已验证]** 单个学生的完成情况：`NumberOfPasses`（通过题数）/`sum`（总题数），另含 `sore, gameState, type, testName` 等；**返回体里若内嵌 `records/problems/list` 逐题数组，teacherHelper 会优先用它做逐题明细**（2026-09-17 加，尚未遇到真实样本） |
| `/student/getTestList` | GET | `userId,testId` | **[已验证 2026-09-17 真实教师账号]** 某次测试的题目列表（与 `getWorkList` 对称）。teacherHelper 用它取「本次课练习题目」来推算知识点，**并且逐生用它（传学生 userId）取单生逐题明细（is_do/score）**，供「练习情况」点名具体题目。实测（2026-09-17 18:15，评价抽屉「诊断练习接口」）：端点通，返回 3 道题（题名形如「堆」「瑞瑞的木板」「公交车乘客」），**逐题通过状态可解析**；`/student/getTestDetail` 同时返回 `NumberOfPasses/sum`（实测 3/3）。解析不出 is_do/score 时仍自动退回通过题数，拉不到时降级到 `getTestRanking` → `/teacher/getTestDetailById`。**2026-09-19 补充实测**：学生视角条目还带 **`allSubRecords`**（该生该题每一次提交：`subId/score/sub_static(WA…)/createTime/number`）与 **`maxScoreId`**（最高分那次提交的 subId）、`records`（提交次数）—— 这正是站点「测试排行 → 点分数看代码」的数据源；「最新一次」= number 最大的那条 |
| `/student/getTestRanking` | GET | `testId` | **[已验证]** 返回 `{list:[]}`（样本为空，不依赖）；有提交时推测与 `getWorkRanking` 同形（嵌套 `list[].list[]` 含 title/questionId），题目列表的降级来源 |
| `/student/getAllWork` | GET | `studentId,classId,page,pageSize` | **[已验证]** 家庭作业列表，条目字段：`workid, workName, createTime, endTime, sum, socres, isSubmit, crater, teacher`。**2026-10-04 实测：这是「班级级」清单** —— `classId` 决定返回哪份清单，**换 `studentId` 返回完全一致**（同一班任意学生给同样的 9 份作业）；助手侧签名 `get_all_work(class_id, student_id=0, page, page_size)`（class 在前）。**它同时是作业的归属锁依据**：班级作业清单里没有的 work_id 一律不认（站点 `getWorkList` 自己不校验，见 `routes/eval/submissions.py` `_work_in_class`） |
| `/student/getWorkRanking` | GET | `workId` | **[已验证]** **一次拿到全班作业成绩**：`{list:[{workChartsUser`（学生姓名）`, workChartsScores`（百分制）`, list:[每题{score,title,displayId...}]}]}`；不在名单=未见提交/批改记录 |
| `/student/getWorkList` | GET | `userId,workId` | **[已验证 2026-10-04 补真机形状]** 单生作业逐题明细，**与 getTestList 同形**：学生**交过**的题带 `allSubRecords`（`subId/score/createTime/number`，`workTestId`=workId，站点不带判定）+ `maxScoreId`/`records`/`displayId`/`tkId`/`title`/`quesTypeId`/`testSubId`；没做过的题 `records=0`/`maxScoreId=null` 且**不带 `allSubRecords`**（解析侧跳过）。交过的题 `getOneBySubId(maxScoreId)` 能取代码全文（实测 1133 字）。**注意**：本条只认 (userId,workId)，**不校验 work 属不属于这个班** → 归属锁必须由调用方补 |
| `/workSub/getSubListNow` | GET | `workId` | ❌ 实测 500，弃用 |

学情评价的数据映射约定：「练习情况」← 本次课的课堂练习与测试（先逐题：`getTestDetail` 内嵌数组
或 `getTestList` 学生视角的 is_do/score；都拿不到则退回 `getTestDetail` 通过题数/总题数）；
「作业情况」← 上一次课的家庭作业（`getWorkRanking` 全班得分，未在名单中以「未见提交/批改记录」温和表述）。
数据源在 UI 可人工改选；自动建议：课次日期与 `createTime` 同日期优先，否则按创建时间序数兜底。
「知识掌握」← 本节课知识点（教师填写 / 课程大纲 / 由 `getTestList` 的题目 + 同课程同课次历史评价推算），
详见 README「本节课知识点」一节。

### 5.6 OJ 题库（编程题）

> 2026-09-21 Phase 0 实测，管理员会话，报告 `data/phase0_race_report.md`。
> 路由来源：`questionBank/Conservator`（题库>新建题目，chunk-7749b576）、
> `questionBank/ConservatorSubmit`（题库>教师题目）、`GESP/Addprogramming`（从 OJ 题库选编程题进考试/比赛，chunk-4fcb5592）。
> 实测脚本 `backend/tools/probes/probe_race_api.py`（写闭环 A）。
> 这组是 **HOJ 风格 OJ 后台**接口，与 `/questionTk`（GESP 题库）同库存异表。

| 端点 | 方法 | 参数/载荷 | 状态与备注 |
|---|---|---|---|
| `/questionTk/getPage` | POST | `{page,pageSize,title,role,userId,difficultyDenchmarking:null,difficultyRating:0,knowledgeId,origin,level:0,ruleType,course}` | **[已验证]** OJ 题库列表（total=4424）。记录：`id, title, titleDescribe, passRate, creater, createTime, tkEnclosure, isShowScore…`（列表行不含 input/output） |
| `/lable/TkChooseQuestion` | GET | 无 | **[已验证]** `{knowledges[4], knowledgeTwo[85], subjects[12], origins[27]}` —— 建题页知识点/课程/来源三个穿梭框的数据源；`knowledge`/`subject` 提交的是**二三级叶子 id** |
| `/difficulty/getDifficultyList` | GET | 无 | **[已验证]** `difficultyBenchmarkings:[{id,name…}]`（3=语法入门 4=小学 6=普及-…） |
| `/api/admin/test_case` | POST | **multipart** `file`（zip，HOJ 风格 1.in/1.out）+ 表单 `spj:false` | **[已验证]** 返回 `{id(32 位 hex), info:[{stripped_output_md5, input_size, output_size, input_name, output_name, score}]}` —— score 为 null 时按均分处理。**坑（2026-09-23 三方对照钉死）：只认根级扁平 zip** —— DataMakerHelper 嵌套原包（`problem-10/tests/1.in` + README/solution 等）直接 `code=500 网络出现错误`；发布前一律 `kp_submit.flatten_zip` 重建（复用 parse_zip 配对、`.ans`→`.out`、剔除无关文件），摊平后 20 点全认。**上传大包客户端超时给 120s**（`AscOJ.UPLOAD_TIMEOUT`） |
| `/api/admin/problem` | POST | 见下方「建题载荷」 | **[已验证]** 创建 OJ 编程题，返回完整题目对象（**含新题 `id`**）。**`_id`（题号）必须 1~7 字符**。见下方坑位 |
| `/api/admin/problem/update` | POST | 同上（create 形状 body + `id`=题目内部 id） | **[已验证]** 改题成功（返回完整对象）。**坑（2026-09-23）**：必须发 **create 形状的载荷** —— 把 `getProblemOjDto` 的回显原样发过去会 `code=500 网络出现错误`（多余/缺失字段都有嫌疑）；稳妥拼法 = `kp_submit.build_problem_payload(...)` 重建再补 `id` |
| `/api/getProblemOjDto` | GET | `problemId` | **[已验证]** 题目全量回显（`_id, title, description, input/output, samples, io_mode, time_limit`(ms) `/memory_limit`(MB) `, difficulty…`）；**不存在的 id 报 `code=500 网络出现错误`**（可当删除后复查用，但与真实网络错误难区分，建议再 getPage 按题名复查）。**2026-10-03 教师会话实测**：题面六块字段名逐一对上 —— `description` / `input_description` / `output_description` / `samples:[{input,output}]` / `titlePrompt`（问题提示） / `hint`（题目背景），外加 `time_limit` / `memory_limit`；取数链 = `getPage(title=题号)` 记录的 **`id`** → 本端点（记录行虽带 `input/output` 等旧键，**实测这些键恒为空**，不是题面来源）。**⚠️ 2026-10-04 真机：题面行缺失的题恒 500** —— 课次 `去重排序2`（A0474/1262）、`点名`（A0480/1356）、`跳高比赛1`（A0625/558）都能读，同课次的 `k-集合`（**A0626 / 内部 id 560**）恒 `code=500`；此时 `getPage` 记录里 `titleDescribe/input/output/titlePrompt` 也全空，`/paper/findProblemById`（返回 `{problemCs}` 形状）与 `/paper/getXTPage?search=A0626`（0 条）都兜不住。**结论**：该 code 与网络错误同码同文、识别不了 —— 但同一题还能走下方「题库详情」链取到题面（2026-10-04 用户 HAR 实测）；两条都取不到才降级（`app/problem_statement.py` 落空占位、界面注明） |
| `/api/deleteTk` | GET | `tkId` | **[已验证]** 删除 OJ 题；**读操作偏慢**（本机 20s 超时删了第二次才回包，60s 客户端稳定）—— 超时 ≠ 没删成，以复查为准 |
| `/admin/tkIsShow` | GET | `tkId, isShowQuestion(0/1)` | [静态逆向] 题目显隐切换（ConservatorSubmit 页 ifshow） |
| `/api/admin/problem/get-problem-cases` | GET | — | ❌ 真 HTTP 404 |

#### 建题载荷

复刻前端 `ques` + `save()` 追加，下划线字段照抄站点拼写：

| 字段 | 类型 | 说明 |
|---|---|---|
| `_id` | string | 题号（1~7 字符）；`getPage` 记录里对应的键是 `displayId`（无 `_id`） |
| `id` | int | 仅编辑时带（题目内部 id） |
| `creater` | string | 固定 `"爱思创"`（2026-09-23 用户定，与站点现有题惯例一致） |
| `title` | string | 题名 |
| `description` | string | 题目描述（markdown）；**发出去前去掉开头的同名 `## 题目描述` 标题行**，否则站点字段名 + 内容标题重复显示 |
| `input_description` | string | 输入格式 |
| `output_description` | string | 输出格式（输出段**切到下一个标题**，样例/说明不混入） |
| `titlePrompt` | string | **问题提示**：说明/提示 + 数据范围（曾误塞 hint，已归位） |
| `hint` | string | **题目背景**：题面 `## 背景` 段才有内容，否则空 |
| `samples` | array | `[{input, output}]`，**必填非空**（`[]` 直接 `code=500 网络出现错误`） |
| `time_limit` | int | ms，如 1000（2026-10-04 起教师上传表单可填，留空=1000） |
| `memory_limit` | int | MB，如 256（同上，留空=256） |
| `difficultyDenchmarking` | string | 难度基准 id（拼写原样，见 `/difficulty/getDifficultyList`） |
| `difficultyRating` | int | 1.. |
| `difficulty` | string | `"Low"` |
| `origin` | string | 来源 id 字符串 |
| `source` | string | 来源 |
| `visible` | bool | `true` |
| `share_submission` | bool | `false` |
| `tags` | array | `["oi"]` |
| `languages` | array | `["C","C++","Golang","Java","JavaScript","Python2","Python3"]` |
| `template` | object | `{}` |
| `spj` / `spj_language` / `spj_code` / `spj_compile_ok` | bool/string | `false` / `"C"` / `""` / `false` |
| `rule_type` | string | `"OI"` |
| `io_mode` | object | `{"io_mode":"Standard IO","input":"input.txt","output":"output.txt"}` |
| `isShowScore` | — | 「显示分数」开关（取值以站点为准） |
| `isShowQuestion` | — | 「公开」开关（取值以站点为准） |
| `tkEnclosure` | — | 附件 |
| `questionTkVideoDto` | object | `{pngs,pngsDescription,videos,videosDescription}` |
| `knowledge` | array | 知识点叶子 id |
| `subject` | array | 课程 id |
| `test_case_id` | string | 来自 `/api/admin/test_case` |
| `test_case_score` | — | 与 `test_case_id` 配套 |
| `videoIdList` | array | `[]` |

**建题/改题坑位（2026-09-23 真机二分钉死）**：

1. **`samples` 必填** —— `[]` 直接 `code=500 网络出现错误`（hint/标签/说明空都无关）。
   发布前 `extract_samples` 从题面抽**成对**样例（四式标签都认：粗体 `**输入：**`、洛谷/LOJ
   标题式 `### 输入 #1`、**样例在前式** `#### 样例输入 #1`、裸行 `输入：`，围栏 ```/~~~；
   标签式全空时「样例」标题节内围栏两两配对兜底 —— `输入格式`/`输出格式` 段**必须排除**否则错配），
   抽不出**提交时就 400、发布再兜一道**（都不动站点，且 400 回执**带出未识别的疑似样例行**供定位）。
2. **请求字段叫 `_id`，`getPage` 记录的题号键是 `displayId`**（无 `_id`）—— 查重/读回两处都认
   `displayId or _id`。
3. `/user/getMyself` 自 2026-09-23 起两种会话都 `code=500`；**`creater` 统一写「爱思创」**，
   不再取会话名/getMyself。
4. 改题必须发 **create 形状的载荷 + `id`**，不能把 `getProblemOjDto` 回显原样发回。

**题面读取链与降级**：

1. `POST /questionTk/getPage {title: 题号或题名}` → 取记录的内部 `id`；
2. `GET /api/getProblemOjDto {problemId: id}` → 六块题面字段（snake_case）；
3. 若该题恒 500（题面缺失），改走 `POST /questionTk/getDetailById {questionId, userId}` →
   `data.all` 整篇 markdown 题面（字段 camelCase，见 [5.10](#510-学生侧提交与做题数据)）。

#### 测试数据的读回能力（两个方向不对称）

2026-10-02 真机（教师会话）实测：**题面人人可读，用例只有约 1/5 的题可读**。

- **唯一的用例回读口** = `getProblemOjDto` 的 **`testCase`** 字段 = 用例 zip 的阿里云 OSS 直链，
  **匿名可下**（实测 A1187[NOI1995]石子合并：`https://aisichuang.oss-cn-beijing.aliyuncs.com/<yyyy-MM-dd>/<uuid>.zip`，
  无登录 HEAD 200 / `Content-Type: application/zip` / 下载是含 10 组 `mergeN.in/.out` 的真 zip；
  **注意 zip 内保留原始文件名，不是 `1.in/1.out`**）。
- **约 20% 命中率**：分层抽样 92 题（每 50 题取 1）命中 18 题；但 92 题**全部**都有 `test_case_id`
  ⇒ 另外 ~80% 的题数据存在**判题侧库里，公开 API 拿不到**（要进站点自己的 DB/服务器）。
  比例本身是估计值（抽样只覆盖 92/4555，分布不均，疑似与建题来源/通道有关，未定论）。
- **站点自己也不回读用例**：207 个 JS chunk + app.js 全量 grep，涉及用例的只有「管理员-新建题目」
  （el-upload 传 `/api/admin/test_case`）与提交详情的判定展示；编辑已有题时只把 `test_case_id`/`test_case_score`
  原样带过去 —— **真管理员在网页上也看不到已有测试数据**。
- **已逐条排除的旁路（别再重复找）**：① OSS 桶匿名列举 403；② `GET /oss/getStsToken` 任何登录用户可拿到
  STS 三件套，但**只给上传权限**（签名后 List/GetObject 均 `AccessDenied by authorizer's policy`）；
  ③ 题目附件 `annex`/`tkEnclosure` 全库为 0（没有“数据当附件”的退路）；④ 提交详情 `getOneBySubId`
  只回 `subCode/subStatic/errInfo/timeCost/memoryCost`，**不回声任何测试点 input/output**
  （`infoVo.data` 只有逐测试点的 `feedback/real_time/memory/result`，见 [5.10](#510-学生侧提交与做题数据)）；
  ⑤ `/student/getTestQuestionInput`、`/student/getWorkQuestionInput` 各种参数都只回通用 500，证实不了存在。
- **本仓相关**：teacherHelper 自己发布过的编程题（gesp 链路）本地留着原始 zip
  （`<数据目录>/submissions/<id>/data.zip`），所以“拉不到”对**自产题**无影响；对别人的题就是上面那个 ~20%。

### 5.7 初赛题与初赛组卷

> 2026-09-20 Phase 0 实测，报告 `data/phase0_preliminary_report.md`。
> 路由来源：`app.660efb50.js` 路由表 → `Preliminary/topicList`（初赛题目管理）、
> `Preliminary/createdTopic`（出题页，chunk-064d39b5）、`Preliminary/newTopic`（组卷向导，chunk-4573b8f1）、
> `Competition/CompetitionShow`（比赛页，初赛 tab=chunk-67b67890）。
> 实测脚本 `backend/tools/probes/probe_preliminary_api.py`。

**权限口径（2026-09-20 两轮实测：教师会话 487 + 真管理员会话，尾号 4520）**：ASC 侧 `role=teacher` 时
初赛题的**创建/编辑/删除被服务端拒**（`code=500 暂无操作权限`；UI 侧印证：题目管理页的添加/编辑/删除
按钮只对 `role∈{admin,super-admin}` 显示，teacher 只有「查看」）；**role=admin 时建/改/删全部放行，
闭环实测通过**（建题→查回→改题→删题，零残留）。建卷/删卷/框架校验/读接口两种角色都放行。

**落卷机制（真管理员会话实测，本项目最重要的发现）**：题目落卷**不走 updatePaper**。
updatePaper 只用于改试卷基本信息（`{startTime, endTime, ...表单字段}`），对
`single/processRead/processPrefect` 列表**视而不见** —— 报「修改成功」但题目根本不落卷
（getPaperById 复查 single=null）。此前十几次“静默不落卷”全是打错端点。真实组卷向导四步
（基本信息/框架/添加题目/填写分数）里，step1、step3、step4 调的都是 **createPaper**
（webpack 导出映射：j=createPaper、b=updatePaper）：step3
`createPaper{id, single:[{...题,point}], processRead, processPrefect}` 只回显预览（processScore=[0,0]），
**只有 step4 带 `isFour:1` 的那次 createPaper 才真正把题目写进试卷**。框架行的 knowledge 与题目不一致
也不影响落卷（实测）；题目项建议复刻前端形状（题目记录去掉 displayTitle、加 `name`，再加 `point`）。

| 端点 | 方法 | 参数/载荷 | 状态与备注 |
|---|---|---|---|
| `/paper/page` | GET | `page,pageSize,search,state:"0"` | **[已验证]** 初赛列表（比赛>初赛 tab）。记录：`id, state`（1=进行中 2=已结束…由起止时间算出）`, displayId`（D 开头）`, title, startTime, endTime, createBy, isShow`。**坑：search 无结果时报 `code=0 "未查询到数据"` 而不是空列表**；search 能命中 displayId/标题子串 |
| `/paper/getPaperById` | GET | `paperId` | **[已验证]** 含 `limitTime`（浮点）`, level, totalScore, description, isRandom, isShow, password, typeTime, single[], processRead[], processPrefect[], processScore`；single 项=题目记录+`point`（每题分）；processRead 项=阅读材料（`text` 含题号行号代码）+`num, score, problemCsList[]`（子题带 `processId`）。**不存在的 paperId 报 `code=500 "试卷不存在"`**（可当删除后复查用） |
| `/paper/getXTPage` | POST | `page,pageSize,search,titleType`（`""`=全部、`"0"` 单选、`"1"` 阅读、`"2"` 完善） | **[已验证]** 题目列表（admin 会话 1148 题，teacher 会话 1108 —— 差值=管理员可见的草稿/隐藏题）。记录：`id`（内部 id=problemId）`, displayId, displayTitle, title`（题干 markdown）`, titleType, knowledge, isShow, createBy, subNum`。**注意列表行不含 answer/optA..D，要拿全字段走 findProblemById** |
| `/paper/findProblemById` | GET | `problemId, titleType`（可带 `NoOperate`） | **[已验证]** 返回 `problemCs`：单选题含 `answer`（小写字母）`, optA..optD, point, answerAnalysis, processId` |
| `/paper/queryXTByParam` | POST | `page,pageSize,search,knowledge,titleType`（`"0"/"1"/"2"` 字符串） | **[已验证]** 组卷挑题弹窗。**坑：knowledge 必填，空串服务端报错；`"全部"`=不过滤（933 题）**；titleType 必须字符串，传数字报错 |
| `/paper/getKnowledge` | GET | 无 | **[已验证]** `{singleKnowledge[], readKnowledge[], prefectKnowledge[]}`，首项都是「全部」 |
| `/paper/createSingleChoice` | POST | `{type:"0", displayId, displayTitle, knowledge, text`（题干 md）`, title, answer, optA..optD}` | **[已验证·admin 会话闭环]** teacher 会话报 `暂无操作权限`，admin 放行；**返回 data=null 不带回 id**，查回用 getXTPage(search 标题) 拿 problemId；**displayId 不能空**（空报 `题目ID不能为空`）。题目类型：0=单选 1=阅读 2=完善 |
| `/paper/createProcess` | POST | `{...basic_information, processQuestions:[{title,answer,optA..D,type,titleType}]}` | [静态逆向] 阅读题创建：`basic_information={type,displayId,displayTitle,knowledge,text}`，listArr 每项一个小题 |
| `/paper/updateProblem` | POST | 单选：`{titleType:N, problemCs:{...题目全字段}}`；阅读：`{titleType:N, processDetail:{...basic_information, problemCsList:[...]}}` | **[已验证·admin 会话闭环]** admin：真 id 返回成功（data=null）；假 id 报 `更新失败`（=权限已过、数据校验在后）；teacher 报 `暂无操作权限`（权限检查在数据校验之前） |
| `/paper/deleteProblem` | DELETE | `problemId, titleType`（query 参数） | **[已验证·admin 会话闭环]** admin 删探针题干净（getXTPage 复查无痕）；teacher 报 `暂无操作权限` |
| `/paper/problemIsShow` | GET | `id, titleType` | [静态逆向] 题目显示/隐藏切换 |
| `/paper/createPaper` | POST | **step1 建卷**：`{displayId, title, limitTime("15".."180" 字符串), level(0/1/2), description, password, paperTime:[start,end], id:""}`；**step3 题入卷**：`{id, single:[{...题,point}], processRead:[{...题,score}], processPrefect:[...]}`；**step4 定分**：`{isFour:1, id, single, processRead, processPrefect}` | **[已验证·admin 会话四步闭环]** step1 返回 `{id}`（level：低0 中1 高2）；step3 只回显预览（processScore=[0,0]）；**step4（isFour=1）才真正落卷**。坑：同一个调用是三个语义，全靠 `id` 是否为空串和 `isFour` 区分；`DELETE /paper/deletePaper?id=N`（query 形式）404，必须走 `/paper/deletePaper/{id}` |
| `/paper/saveFrameworkParams` | POST | `{papaerId`（源码拼错，照抄）`, single:[{knowledge,num,score,total}], read:[...], prefect:[...]}` | **[已验证]** 返回「存储试卷校验信息成功」；**服务端按知识点校验题量**（假知识点报 `选择题知识点为x的数量不足`）；前端校验 sum=100；getPaperById 不回显框架（校验信息存了但读不回） |
| `/paper/updatePaper` | POST | 改基本信息：`{startTime, endTime, ...表单字段}` | **[已验证·语义澄清]** 只改试卷 meta，**对 single/processRead/processPrefect 视而不见**（报「修改成功」但题目不落卷 —— 这是此前“落卷失败”的假象根源，见上方「落卷机制」）；id 传 paperId 键名会报「修改失败」，必须 `id` |
| `/paper/deletePaper/{id}` | DELETE | 路径参数 | **[已验证]** 删探针卷干净（getPaperById 随后报「试卷不存在」） |
| `/admin/cs/setIsShow` | GET | `id, isShow` | **[已验证·失败]** teacher 会话报 `网络出现错误`（大概率也是 admin 专属） |

### 5.8 复赛 / 比赛

> 2026-09-21 Phase 0 实测，管理员会话，报告 `data/phase0_race_report.md`。
> 路由来源：`Competition/CompetitionTopic`（复赛列表，chunk-3991a6fa）、
> `Competition/createNewTopic`（新建比赛，chunk-97a423cc 内模块 eb6a，含 establish 建赛表单 + addtopic 题目信息两步）、
> 比赛详情页（afcf816a/2d6820ac/23f37f19 均为同一 api 模块 1e74 的拷贝）。

| 端点 | 方法 | 参数/载荷 | 状态与备注 |
|---|---|---|---|
| `/race/getRaceList` | GET | `page,size,search` | **[已验证]** total=97。记录：`id, raceState`（2=已结束…）`, raceName, raceType`（ACM/IOI/OI）`, raceCreatetime, raceEndtime, raceCreator`（姓名）`, racePassword, answerBegins, answerEnd, isShow`。search 命中子串 |
| `/race/getRaceIllustrate` | GET | `raceId, userId` | **[已验证]** 返回数组：`[0]` 比赛信息（`answer:bool` 是否已可看答案）、`[1]` 说明（`raceExplainUrl, question` 题数`, raceDescribe, raceMessage, raceExplainId, renshu` 人数）。**必须带 userId**（只传 raceId 报 500） |
| `/race/getRaceRanking` | GET | `userId:0, raceId, size, current, search` | **[已验证]** 分页参数是 **size/current** 不是 page/pageSize！返回 `{total, race{…含 racePassword}, list[{raceChartsScores, list1[每题]}], raceTopicLists`（题数）`, raceSecords`（提交数）}` |
| `/race/getTopicList` | GET | `raceId, userId` | **[已验证]** `{isStart, raceChartsLists:[{Score, State, DisplayId, Title, sub_score, Id}], list}` —— 学生视角题目列表（带作答状态） |
| `/race/getTopicDetail` | GET | `topicId, raceId, userId` | **[已验证]** 返回数组（题目详情：题面/输入输出/level 等）；chunk-0e08ee96 里取 `data[1]` 当头部 |
| `/race/getQuestionListbyRaceId` | GET | `raceId` | **[已验证]** 已挂题目回显：`[{id`（=topicListId）`, topicId`（题号）`, topicName, score}]` —— addtopic 页 added_Topic 的数据源 |
| `/race/getAllQuestion` | GET | `search, page, pageSize` | **[已验证]** 复赛挑编程题的数据源（同 OJ 题库），记录同 questionTk |
| `/teacherRace/setTeacherRace` | POST | `match` 载荷见下 | **[已验证]** 返回 `{raceId, isRace:false, state:true}` |
| `/teacherRace/updateRace` | POST | `{...match, id: raceId}` | **[已验证]** 改比赛成功（返回 null） |
| `/teacherRace/updateRaceById` | GET | `raceId, userId` | **[已验证]** 建赛表单回显：`Id, raceName, racePassweord`（源码拼错）`, raceCreatetime, raceEndtime, answerBegins, answerEnd, raceDescribe, raceExplainUrl, raceEnclosure…` |
| `/teacherRace/updateTeacherTopic` | POST | `{list:[{raceListId, topicListId, score, quesTypeId}]}` | **[已验证]** 题目挂进/替换比赛；`quesTypeId`：**5=编程题 1=单选 2=判断 6=试卷（不可改分） 7=课后练习**；返回 null |
| `/teacherRace/deleteTeacherRace` | GET | `raceId` | **[已验证]** 删赛（返回 null）；getRaceList 按名复查即零残留 |
| `/race/writeRaceRanking` | GET | `raceId…` | [静态逆向] 提交记录导出 Excel（文件名“X提交记录.xlsx”） |
| `/race/raceIsShow` | GET | 待验证 | [静态逆向] 比赛显隐切换 |

**`setTeacherRace` 载荷**（建赛表单 establish 的 match，必填：raceName 1-100 / raceType /
racePassword / raceDescribe / raceCreatetime / raceEndtime / answerBegins / answerEnd）：

```json
{
  "raceName": "...", "raceType": "ACM|IOI|OI", "racePassword": "...",
  "raceCreatetime": "YYYY-MM-DD HH:mm:ss", "raceEndtime": "YYYY-MM-DD HH:mm:ss",
  "answerBegins": "...", "answerEnd": "...", "raceDescribe": "markdown",
  "raceExplainUrl": "OSS 封面名", "raceCreator": "姓名字符串",
  "raceMessage": "123", "startTime": [], "answerArr": []
}
```

**addtopic 题目管理**：单选/判断走 `/gesp/teacher/questionList`（见 GESP 段，载荷
`{examTitle,page,pageSize,qbktype:"1"/"2",qbkLabelId:[]}`），试卷走 `/gesp/teacher/examList`；
**试卷类型挂进比赛后 score 不可编辑**（前端禁用）；提交整组题目即一次 `updateTeacherTopic`
（列表整体替换，删题=重新提交去掉该题的 list）。

> 复赛（比赛）里的「编程题」就是 OJ 题库那批题：`GET /race/getAllQuestion {search,page,pageSize}`
> 返回 `{list:[{id, topicId`（题号 A0001 式）`, topicName, score:100}]}`，与 `questionTk/getPage` 同库存同 id。

### 5.9 GESP 题库 / 考试

> 2026-09-20 Phase 0 实测，管理员会话，报告 `data/phase0_gesp_report.md`。
> 路由来源：主包 `app.660efb50.js` 路由表 → `GESP/QuestionManagement`（试题管理）、
> `GESP/AddQuestion`（添加试题）、`GESP/LabelSettings`（标签设置）、`GESP/MyQuestionBank`（我的题库）、
> `GESP/Addprogramming`（添加编程题=组卷挑题）。实测脚本 `backend/tools/probes/probe_gesp_api.py`
> （凭据优先复用库内管理员会话 asc_auth）。

**路径前缀与鉴权**：全部端点挂在与现有教师侧相同的 `/tiku` 前缀下（即
`https://www.aisichuang.net/tiku/gesp/...`），四个鉴权头同现有约定；管理员与教师会话均可访问
（本次用管理员实测）。

| 端点 | 方法 | 参数 | 状态与备注 |
|---|---|---|---|
| `/gesp/teacher/getListLabel` | GET | `labelId`（0=全部分类） | **[已验证]** 分类对象：`id, labelName, labelValue, labelCode, parentId, showIndex, status, labelColor, questionBankCount, questionCount, children[]`；传子分类 id 返回其子项数组 |
| `/gesp/teacher/getAllColor` | GET | 无 | **[已验证]** `[{id, colorName, colorValue}]` |
| `/gesp/student/getListLabelCode` | GET | `code:"gesp_level,past_year,model_year,question_type"` | **[已验证]** `data` 为四键字典，值为标签数组（题库标签下拉的数据源）。**也是 examAdd 三个标签 id 的唯一取值依据**（2026-09-23 起 `asc.gesp_label_codes` 收口）：`gesp_level`=`GESP一~八级`（15/16/59/60/61/62/63/67）、`past_year`=`{年}真题`（2026→95…）、`model_year`=`{年}年模考题`（2026→96…） |
| `/gesp/teacher/getQuesBankList` | POST | `page,pageSize` | **[已验证]** 题库记录：`id, bankName, bankType`（=question_type 分类标签 id）`, isDel, shareQuestionFlag, addPracticeFlag, questionType, questionCount, gespLabels[]` |
| `/gesp/teacher/addQuesBank` | POST | `bankName, bankType, addPracticeFlag("0"/"1"), shareQuestionFlag("0"/"1"), questionType, bankLabels[]` | **[已验证]** 新建/编辑复用同端点（编辑传 `id` 即 upsert）；返回完整题库对象含新 id |
| `/gesp/teacher/removeQuesBank` | GET | `id`（题库内部 id） | **[已验证]** 删非空题库报 `code=1000 "删除失败，请先删除试题！"`；空库删除返回 `true` |
| `/gesp/teacher/questionList` | POST | `page,pageSize,examTitle`（模糊搜题名） | **[已验证]** 题目记录：`id`（内部 id）`, questionId`（如 PKJ02h05/G120260901）`, questionTypeId`（1=单选 2=判断）`, questionTypeName, questionTitle, questionName`（题干富文本）`, answer, questionAnswer`（解析）`, isDel, labels[]` |
| `/gesp/teacher/question` | GET | `qid`（=题目内部 id） | **[已验证]** 单题详情，字段同 questionList 记录 |
| `/gesp/teacher/addQuesItem` | POST | `id`（题库内部 id）`, questionList:[题目对象]` | **[已验证]** 往题库加题；题目对象见下 |
| `/gesp/teacher/updateQuestion` | POST | `questionList:[题目对象]`（对象含内部 id） | **[已验证]** 按记录整体更新，返回更新后数组 |
| `/gesp/teacher/questionDelete` | GET | `qid`（=题目**内部 id**；传 questionId 字符串会 `code=500 "网络出现错误"`） | **[已验证]** 成功返回 `1` |
| `/gesp/teacher/addLabel` | POST | 分类：`labelCode, labelName, parentId:0, description`；子项：`id, parentId`（分类 id）`, labelName, labelValue, labelColor, isActive` | **[已验证]** 新建标签/子项；分类编辑也走 addLabel |
| `/gesp/teacher/updateLabel` | POST | 同子项表单（含 id） | **[已验证]** 子项编辑 |
| `/gesp/teacher/delLabel` | GET | `labelId` | **[已验证]** 分类与子项通用，成功返回 `null` |
| `/gesp/teacher/examList` | POST | `page,pageSize` | **[已验证]** 考试记录：`id, examIdName, examName, examPassword, examTime, examTimeLimit, startTime/endTime`（中文格式） |
| `/gesp/teacher/examInfo` | GET | `examId` | **[已验证 2026-09-23]** 返回考试全量对象；`questionList`=单选/判断**已提交**的题、`totalScore`（=2*单选+2*判断+25*编程，受管标准 §1 骨架）可当第三方判据。**坑：`questionTypeList` 是“题型分组”**（每组带组分 `questionScore` 与组内 `questionList`），**不是编程题列表、displayId 恒为 null** —— 编程题读回必须走 `/listExamProgramItem`（真站点验收抓出，拿它对题号必然恒空）。另：题对象读回**没有 `answerIndex` 键、`rightFlag` 恒 0 —— 与官方真题卷（exam317）逐字段同形，不是 bug**，判题依据是 `answer` 字段 |
| `/gesp/teacher/examAdd` | POST | ExamForm 表单：`{examName, examPassword, startTime, submitTime, endTime, examTime, examRemark, examTimeLimit(0=限时/1=不限), gespLevel, yearsExam, mockExams, showFlag}` | **[已验证 2026-09-23]** 建考试，返回完整对象含新 `id` 与自动生成的 `examIdName`。**空考级（gespLevel/yearsExam/mockExams 传空串）站点接受**；**字符串标签 id 站点也会强转成 int**（同 examTime 先例，发布载荷传 str 实测 examInfo 读回 int）；三个标签惯例：**真题挂 yearsExam、模拟挂 mockExams、另一边留空**（exam317/309 对照实测）。`examIdName` **删建会复用**（318 删后 319 拿到同号）—— 回指站点唯一键是 `id`；`examName` 统一格式 `GESP_{年}_{月}月_{级别}级_{真题 \| 模拟题}`（**站点现有考试已普遍在用**，examList 实测）。**考试基本信息由教师提交时设置**（2026-09-23 用户定：时长/最短交卷/自由·限时/起止/密码/说明/可见性，`kp_submissions.payload.exam_settings`）；日期字段格式 **`yyyy-MM-dd HH:mm:ss`**（date-picker `value-format` 逆向）；校验镜像站点 rules：限时（0）必填起止、时长≥最短交卷、说明≤500、showFlag 0=隐藏/1=公开、examTimeLimit 0=限时/1=自由练习。**起止时间两字段始终展示给教师**（站点表单同款；自由练习填了也生效 —— 2026-09-23 用户实测：藏在限时分支里会导致“发布后时间仍为空”） |
| `/gesp/teacher/examRemove` | GET | **`examId`** | **[已验证 2026-09-23]** 删考试，返回 `data=null`；删后 examList 按名复查无痕 |
| `/gesp/teacher/addExamDraft` | POST | `{id, questionList}` | **[已验证 2026-09-23]** 存**草稿**仓（getExamDraft 读回同一仓）；草稿**不进 examInfo.questionList、不计 totalScore** |
| `/gesp/teacher/getExamDraft` | GET | `id` | **[已验证 2026-09-23]** 读草稿，`data.questionList`；data 同时带考试基本信息与 `questionTypeList` 等全字段 |
| `/gesp/teacher/addExamQues` | POST | `{id, questionList}` | **[已验证 2026-09-23]** 出题页「提交」——**整体替换** examInfo.questionList（第二次提交只剩第二次的题）；返回 examInfo 形状。**发布走它，不走 addExamDraft（草稿/已提交分仓）** |
| `/gesp/teacher/addExamProgramItem` | POST | `{id, questionTypeList:[题库记录+showIndex+questionScore]}` | **[已验证 2026-09-23]** 把 tiku 题库题（按 `displayId` 引用，附 `questionScore`）挂进考试，**整体替换**；返回 examInfo 形状（totalScore 同步重算） |
| `/gesp/teacher/listExamProgramItem` | GET | `examId` | **[已验证 2026-09-23]** 已挂编程题列表，`data.questionTypeList`（按 displayId 复查的读回口） |
| `/gesp/teacher/addProgram` | POST | 载荷未知 | **[已验证·死代码 2026-09-23]** 12 个 GESP 相关 chunk 的导出字母 `H` **无任何组件调用**（全站零引用），载荷无从逆向；空载荷 `{}` / `{id,questionList:[]}` 被 `code=1000 添加失败` 拒。**发布链路不需要**（编程题入卷走 addExamProgramItem） |

**组卷端点实测报告（2026-09-23，管理员会话，建-验-删零残留）**：`data/phase0_gesp_exam_report.md`
（探针 `backend/tools/probes/probe_gesp_api.py --exam`）；同日**真站点发布验收**又抓出第三处语义
（见 examInfo 行的坑）。四条关键语义：

1. **草稿与提交分仓**：`addExamDraft` 只进草稿仓（getExamDraft）；`addExamQues` 才落
   `examInfo.questionList` 并计 totalScore —— 发布用后者；
2. **两个 add 接口都是整体替换**：重试=重交整表，天然幂等；复查按精确计数；
3. **复查三口分工**：`examInfo.questionList` 计数、`examInfo.totalScore` 第三方判据、
   **编程题 displayId 只在 `listExamProgramItem` 里**（`examInfo.questionTypeList`
   是题型分组，displayId 恒 null —— 名字像、语义不同）；
4. 编程题挂载**只引用 displayId，不改题本身**。

**题目对象形状**（出题页 72a6e01e 静态还原 + addQuesItem 实测吻合）：

```
{questionId: "G{等级}{yyyy}{mm}{两位序号}"（考级真题用 GZ 前缀 —— 2026-09-23
   generateQuestionId 逆向钉死:`yearsExam ? GZ : G`,序号=卷内同前缀已有序号数+1,
   padStart(2);例 G820230301 = 模拟 8 级 2023-03 01 号),
 questionTitle: **同 questionId**（生成器 `questionId = questionTitle = id`
   —— 用户说的“一二两行是题号、第三行才是题面”;题面只进 questionName）,
 type: "single"|"judge"|"coding", questionName(题干,**富文本 HTML**),
 questionOptionList: [{optionTitle:"A".."D", optionValue(富文本 HTML), rightFlag:0(真机恒 0,查看页靠 answer 匹配不靠它)}],
 **判断题的选项 = `[{optionTitle:"正确",optionValue:"正确",rightFlag:0},
 {optionTitle:"错误",…}]` 两项（2026-09-23 真题317/309 对照;发空数组会让
 “查看试卷”只剩题面没有选项 —— 编辑页有是因为它自己构造,用户实测抓出）**,
 questionAnswer(正确答案, single=选项字母, judge="正确"/"错误",**富文本 HTML**),
 answer, answerIndex(0 起,判断题为 null),
 questionTypeId: single=1, judge=2(, coding=3), score: 2(默认),
 questionLabelList: []}
```

**富文本方言**（2026-09-23 官方题 G520260925 存量实测 + chunk-81fa91c2 逆向）：
出题页字段存的是 **HTML**（编辑用 `mavon-editor`，`change(md,html)` 出 HTML，入库前剥
`.katex-html`）—— 公式 = `<span class="katex"><span class="katex-mathml">
<math><semantics>…<annotation encoding="application/x-tex">…</annotation>
</semantics></math></span></span>`（**无 katex-html、无 xmlns**，浏览器原生 MathML）；
代码块 = `<pre class="code-block"><code class="hljs language-x">…</code></pre>`，
C/C++ 围栏内容预先生成 hljs token span（2026-10-21 起；站点显示页只吃存库 HTML）；助手侧
`app/mdhtml.py:md_to_site_html` 按此方言转换。**范围仅出题页三字段**：
OJ 编程题的 description/input/output/hint/titlePrompt **站点自己存的就是 md**
（A0003 存量实证），保持 md 不转。

**关键口径**：出题页只支持录入单选/判断；编程题是从 tiku 题库（`questionTk/getPage`，记录含 `displayId`）
挑题组卷，按 `displayId` 引用 —— 与助手共享题库 `display_id` 同源，第二期“助手出题”可做单选/判断全量 +
编程题组卷引用。

### 5.10 学生侧提交与做题数据

> 已验证，供 OJ 数据 grounding / growth / 学生代码调试复用。

| 端点 | 用途 | 关键坑 / 字段 |
|---|---|---|
| `GET /studentSubmitTkRecords/pagePlus` | 按**题名**（模糊）拉提交流水（单数版=题库公开提交） | `name` 是模糊匹配**题名**，统计前必须按 `records[].displayId` 精确过滤；`memoryCost` 单位是**字节**；有**毒记录**缺陷（见 [6.1](#61-pageplus-的毒记录缺陷)）。**教师会话下拿不到“某生某题”**：带学生身份过滤的六种组合（`userId`/真实姓名/昵称 × `role=teacher \| student`）一律 0 条（见 [6.3](#63-教师会话下拿不到某生某题的提交记录)） |
| `GET /studentsSubmitTk/pagePlus` | 某**题全站**提交（复数版，站点「所有提交记录」页用的；也作「某生某题全部提交」`problem_submissions`，2026-10-22 实测能拿到刚提交的记录） | 参数 `name` 传**题号**、`userId` 精确按生过滤（`userId=0`=全站）、`status` 筛。实测 A0647 一题 2423 条/201 人，比单数版更全（A0647：18 vs 7 条）。**连打会回通用 500，间隔 ≥1s**。**同样没有班级/课次维度**；`name` 为空会 500。**只在调用方明确给了题号时用** —— 个人提交记录表对部分学生严重不全（线上某生 4704 只有 43 条、停在 6-26），按题号补全靠它 |
| `GET /studentsSubmitTk/getPageByUserId` | 某生**跨题全部**题库提交（**姓名-only 完整扫描的数据源**，2026-10-24 真机） | 参数 `page`/`pageSize`/`userId`。返回该生整张题库提交表，含 `subCode`/`subStatic`/`time`/`questionTk`；`displayId`/`title` 为空，需再走 `questionTk/getDetailById(questionTk)` 反查。**按 `questionTk` 排序、不是时间序**，要完整只能翻完（本仓每页 100、最多 150 页）；`pageSize=1` 可只取 `total` 做「总数没变」轻核对。**不需要 `name`** |
| `GET /studentsSubmitTk/getOneBySubId` | 单条提交详情 | **[已验证 2026-09-19 真实教师会话；逐测试点 2026-10-24 实测]** **`subCode` = 代码全文**，另有 `subStatic/subScore/codeLanguage/timeCost/memoryCost/compileFeedback/errInfo`；**`infoVo.data` = 逐测试点结果**（`{test_case, feedback, real_time`(ms) `, memory`(字节) `, result}`，不含 input/output）；**总体判定与逐点结果可以不同**（线上 A1553 总体 WA、第 7/8/10 点 TLE、第 9 点 MLE）；**参数名是 `id`**（传 `subId` 会 500）；**不带任何归属校验**（按 id 全站可查）⇒ 助手路由必须先证明 `subId ∈ 该生该课次提交序列`（`app/routes/eval/submissions.py`）；返回体里 `createTime` 是题目元数据，**提交时间看 `time`**；批量拉 0.15s 间隔。客户端 `detail` / `get_one_submission`；解析 `app/oj.py::test_points` |
| `GET /student/getTakeNotes` | 个人中心「练习」页 = 该账号**做过的全部题**（`pass`/`failed` 两表 + `passTotal`/`failedTotal`） | **[已验证 2026-09-27 真机]** 参数 `{studentId, passPage, passPageSize, failedPage, failedPageSize}`（**五个都要传，缺了回通用 500**）；每条 `{questionId, displayId, questionName}`；**无深分页/无毒记录**（`ps=200` 翻 8 页 1.3s 取回 1409+52）。**这是“通过题数/做过的题”的权威源**，详见 [6.4](#64-做过的全部题的权威源--提交流水)。客户端 `take_notes` |
| `GET /studentsSubmitTk/getUserSubmit` | 个人中心「题目展示」= 通过/提交**计数** | `userId` → `{subCount, passQuestionCount, subPassCount}`（**字符串数字**，站点自报）；`passQuestionCount` 与题单 `passTotal` 会差几十，**以题单为准** |
| `POST /questionTk/getPage` | 题库分页（按题名/题号查记录，拿内部 `id`） | 见 [5.6](#56-oj-题库编程题)；客户端 `question_page` / `question_tk_page` |
| `POST /questionTk/getDetailById` | 题库详情（站点「首页→题库→点进一题」真正用的那条） | **[已验证 2026-10-04：用户 HAR 实测 + 助手教师会话复测]** body `{questionId`（题库记录 id）`, userId`（查看者本人 id）`}`（必须 **POST**；GET 或错键都 500）；`data.all` = 整篇 markdown 题面，分块字段 `titleDescribe`/`inputForm`/`outputForm`/`titleBackground`/`titlePrompt`/`input`+`output`（样例）`/timeLimit`+`memoryLimit`（**camelCase**，与 getProblemOjDto 的 snake_case 不同）`/ojId`/`displayId`。**用途**：`getProblemOjDto` 对个别题恒 500（如 A0626/内部 id 560）时它能正常回内容 ⇒ AI 代码调试题面链的第 2 条（`AscOJ.question_detail_by_id` → `app/problem_statement.py`）。定位法：读站点 bundle（`chunk-980e5ba8`） |

**判定归一**（`subStatic`/`feedback` → AC/WA/TLE/MLE/RE/CE/PE）、首个失败测试点归因逻辑参考早前项目
`oj_pull.py` 的 `_norm_verdict` / `_first_failed_case`。**短码必须精确匹配，绝不能子串匹配** ——
`ACCEPTED` 里含 `CE`（A-CE-PTED），子串匹配会把“通过”判成“编译错误”；认不出记 `?` 不猜。

**提交列表的字段形状**（`pagePlus` 记录）：`displayId/title/studentId/subStatic/time/subScore` 等；
判定与详情都走 `getOneBySubId`。`problem_submissions(user_id, display_id)` 是「某生某题的全部提交」，
只在调用方明确给了题号时使用（`name` 为空会 500），是学生代码调试按题号查询的精准补强。

---

## 6. 已知缺陷与易踩坑

### 6.1 `pagePlus` 的“毒记录”缺陷

列表接口里有**个别坏记录**，**任何包含它的分页窗口**都回那句无信息量的
`code=500 网络出现错误，请刷新界面！`（2026-09-27 真机定位）。

- **定位套路**（同类“站点通用 500”通用）：①看**是否某页失败而下一页正常** —— 是，就排除偏移/分页上限
  （真上限会连续失败）；②用 `pageSize=10`、再 `pageSize=1` **逐层细分**把失败收敛到具体一条；
  ③按 id 直接 `getOneBySubId` 复核 —— 也 500 即坐实是该记录本身坏。实测某教师 2177 条提交里 **4 条**坏记录
  （偏移 613/1561/1575/1730）。
- **毒记录不是分页上限**：不同 `pageSize` 下“失败边界会漂”，正是因为坏记录落进了不同窗口 ——
  别被这个假象骗去加页数上限。
- **绕过**：growth 同步用**能整除的步长逐层等份二分**（保持页对齐）把坏记录隔离出来跳过、邻居照常取回；
  单条连试 3 次才判坏（防瞬时抖动误判丢数据）；**整窗一条都读不出来 = 站点故障，如实抛错**，
  别把故障当“个别坏记录”静默跳过；请求预算 `BAD_RECORD_BUDGET` 兜底。真站端到端：取回 2173/2177、跳 4、72.5s。

### 6.2 两个 `pagePlus` 的口径（最易踩）

- **单数 `/studentSubmitTkRecords/pagePlus`**（我们一直用的）：该生在**题库**的公开提交
  （`name`=题名/题号、`userId`、`status`）。
- **复数 `/studentsSubmitTk/pagePlus`**：**该题全站**提交（`name` 传题号、`userId` 精确过滤、
  `userId=0`=全站）；更全但同样无课次维度。
- **两者都不是“班级内练习”**：同题同生给的是该生题库公开提交（本课次没做的题照样回旧提交）。
  **唯一带课次口径的源是课次链**：`getAllTest(classId)` → 课次 → `getTestList(userId, testId)`
  （天然只含该生该课次，含 `is_do`/`score`/`allSubRecords`）。要做“课内 vs 课外”**必须**走这条链，
  不能用任何 `pagePlus`。growth 插件即用 `sync_lessons()` 建「题目→班级/课次」映射
  （真机 1078 课次/1277 题/585s，故设 7 天复用窗口）。

### 6.3 教师会话下拿不到“某生某题”的提交记录

2026-09-17 四轮实测定案：

1. `name` 必须传**题名**（传题号 displayId 返回 0）；
2. 教师会话按题名查能拿到 20 条，但属于本题的 6 条作者全是**别的账号**（最新一条 2024-07-15，
   而本班学生 2026-09 才提交），**本人不在样本中**；
3. 六种带学生身份的组合一律 0 条 —— 手里能当身份的只有 ClassMembers 的 `studentId`，而站点给的
   `nickName` 常是占位符“请输入文本”。

**结论**：teacherHelper 的 `asc.oj_grounding` 默认关闭（`false`），只在「诊断练习接口」保留探测
（五种组合各试一次并落 `endpoint_probes` 表）。想要学生维度的提交数据，只能走学生自己的会话。

### 6.4 「做过的全部题」的权威源 ≠ 提交流水

用 `pagePlus` 拉全某教师账号 2177 条流水，**只对应 742 道 AC 题**；而 `getTakeNotes` 的
`passTotal=1409`（站点「题目展示」也显示 1409）—— **靠流水永远到不了站点数字**。
所以分工：通过题数/做过的题用 `getTakeNotes`（`solved_source` 标注来源）；流水只留给需要
**时间/判定细节**的能力值、曲线、弱项（题单没有提交时间/次数）。growth 插件即
“提交流水 + 题单”两趟同步。

### 6.5 归属校验必须由调用方补

站点多个接口**不校验对象归属**：

- `getWorkList(userId, workId)` 不校验 work 属不属于该班 → 先用 `getAllWork(classId)` 过归属锁
  （`routes/eval/submissions.py::_work_in_class`）。
- `getOneBySubId(id)` 按 id 全站可查 → 先证明 `subId ∈ 该生该课次提交序列`。
- `getClassFile(classId)` 的 `studentId` 是查看者本人，不是“查哪个学生”。

### 6.6 响应/字段的坑速记

- `classroomNum` 是课次号数组（取 max），不是整数；`season` 夏季写作“暑”。
- `getPage` 题号键是 `displayId`；建题请求键是 `_id`。
- `getProblemOjDto` 用 snake_case（`input_description` 等），`questionTk/getDetailById` 的
  `data.all` 用 camelCase（`inputForm` 等）。
- 题面「问题提示」= `titlePrompt`，「题目背景」= `hint`，别对调。
- 提交 `memoryCost`/`memory` 单位是**字节**；`timeCost`/`real_time` 是 ms。
- 提交时间看 `time`，`createTime` 是题目元数据。
- 分页参数不统一：`getClass`/`getPage` 等用 `page/pageSize`；`getRaceRanking` 用 `size/current`。
- 删除 `/paper/deletePaper` 只认路径参数 `/paper/deletePaper/{id}`；`/api/deleteTk` 慢，超时以复查为准。
- 列表接口的 `search` 无结果时 `/paper/page` 回 `code=0` 而不是空数组。

---

## 7. 限速与出站约定

本项目对爱思创站点出站的硬约定（详见 `AGENTS.md` 与 `backend/app/asc/client.py`）：

- 所有请求（含 OSS 直链 `HEAD`）只走 `app/asc/client.py` 的收口，不得绕过；
- 全局并发 ≤ 4、单教师并发 ≤ 2（名额落库 `outbound_slots`，多副本共享同一份额度）；
- 单请求礼貌间隔默认 0.15s（`AscOJ.throttle`），同一会话的 `_polite` 用锁互斥；
- 列表翻页 `pageSize ≤ 50`，单次任务上限 2000 条（个别全量补扫场景例外，如
  `getPageByUserId` 每页 100、最多 150 页）；
- 批量拉 `getOneBySubId` 间隔 ≥ 0.15s；`studentsSubmitTk/pagePlus` 连打会 500，间隔 ≥ 1s；
- 上传测试用例/大包超时单独放宽到 120s（`AscOJ.UPLOAD_TIMEOUT`）；
- OSS 直链只放行 https + `asc.file_host` 主机白名单，不跟随跳转（防 SSRF）；
- 站点写操作（出题/建卷/发布等）一律经管理员审核后执行；班级文件上传开关是唯一允许教师直写的例外；
- 探测脚本只手动跑，离线回归不触达真实站点（`TH_FAKE=1` 或本地假站点）。

---

## 8. 复现与验证

现役探针（`backend/tools/probes/`，会打真实站点，手动运行）：

| 脚本 | 覆盖 |
|---|---|
| `probe_teacher_api.py` | 教师侧接口 Phase 0 / Phase 2 数据源（只读） |
| `probe_gesp_api.py` | GESP 教师侧 + 题库/组卷写闭环（`--write` / `--exam`，含清理） |
| `probe_preliminary_api.py` | 初赛题与初赛组卷（`--write` 写闭环含清理） |
| `probe_race_api.py` | 复赛 / 编程题题库（`--write` 写闭环含清理） |
| `probe_common.py` | 会话选择（fake 过滤、最多试 5 条）、`user_id/role` 回填、报告脱敏（共用） |

用法（`cd backend` 后）：

```bash
.venv/bin/python tools/probes/probe_gesp_api.py            # 只读
.venv/bin/python tools/probes/probe_gesp_api.py --write    # 写闭环（建-验-删）
```

凭据优先级：`ASC_AUTH_JSON` 环境变量 → 本地库里最近一次真实登录会话 → 手机号/密码交互登录。
报告落在 `<TH_DATA_DIR>`（默认 `backend/../data/`）。

已归档的一次性探针（`backend/tools/probes-archive/`，只供回溯，不要重跑）：
`probe_asc_oss.py`（`/oss/uploadOSS` 原始响应）、`probe_work_list.py`（`/student/getWorkList` 形状）、
`probe_mineru.py`（MinerU，非爱思创站点）。

---

## 9. 维护约定

1. 本文是**索引与详细记录同源**：状态/参数变了先改[第 5 节](#5-接口详情)对应条目，再同步[第 2 节](#2-接口速查)总表，
   别只改一处。
2. 新实测结论请标注日期与账号角色（教师 / 管理员）；「静态逆向」的条目在真机验证后改为「已验证」，
   并写清参数名/返回形状。
3. 新的逆向结论优先补进对应业务域；不可用的旧路径移到[第 4 节](#4-已知不可达--能力边界)，不要留在可用表里。
4. 站点改版（chunk 哈希变化）后，按 [1.4](#14-站点改版后重新逆向的方法) 重新提取端点，并复核本文所有「已验证」条目。
