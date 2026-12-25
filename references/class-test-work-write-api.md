# 班测 / 作业 写接口补充（2026-12-25 静态逆向）

> `references/endpoints.md` 是 teacherHelper 接口文档在 2026-12-25 的快照，里面「课堂练习与测试 / 家庭作业」只有**读接口**。
> 这篇补上「布置班测 / 布置作业」需要的**写接口**，全部来自当前站点前端 bundle
> （`https://www.aisichuang.net/js/app.660efb50.js`，与 endpoints.md 同日 hash 一致）的静态逆向；
> 其中读接口 / 题目字段已在真实会话做**只读**复核（2026-12-25）。
> ⚠️ **写接口本身尚未在真实站点实测**：第一次用请先拿一个班小范围验证，再批量用。

## 0. 术语与字段口径

| 词 | 站点对象 | 主要端点前缀 |
|---|---|---|
| 班测 / 课堂练习 / 测试 | test（班级中心 → 课堂练习与测试） | `/teacher/*`、`/test/*` |
| 作业 / 家庭作业 | work（班级中心 → 家庭作业） | `/workTeacher/*` |
| 题号 | `displayId`（如 `A0647`、`PS20407`），搜索/展示用 | `questionTk/getPage` 记录里的 `displayId` |
| 题库内部 id | `questionTk/getPage` 记录的 `id` | 挂题时 `questionId` / `topicListId` 用它 |
| 题型 `quesTypeId` | `5`=编程题 `1`=单选 `2`=判断 `6`=试卷 `7`=课后练习 | 挂题载荷里的字符串 |

实测（只读）：`getTestList` 里的 `tkId` 等于 `questionTk/getPage` 的 `id`（A0126 → id 1286 = tkId 1286）。

## 1. 建 / 改班测基本信息

`POST /teacher/addTest`（JSON body）

```json
{
  "testClassroom": 12851,
  "id": 0,
  "testName": "第17次课 课堂练习",
  "testType": "OI",
  "testCreatetime": "2026-12-27 13:30:00",
  "testEndtime": "2028-12-27 13:30:00",
  "testAnswerStartShowtime": "2026-12-27 16:30:00",
  "testAnswerEndShowtime": "2028-12-27 16:30:00",
  "testDescribe": "第17次课 课堂练习"
}
```

- `id`：新建传 `0`；编辑传 `testId`（同一接口）。
- 返回 `data` 是 `{"testId": <新 id>}`（前端 `testBaseMess` 取 `data.testId` 进入下一步挂题）。
- 前端表单校验（照抄即安全）：`testName` 3~20 字；`testDescribe` 必填；两个时间范围必填；`testType` ∈ `OI|ACM|IOI`。
- 来源：`chunk-caee2382`（路由 `testBaseMess`，组件 `c823`，`saveWork()`）。
- 回显：`GET /test/getTestDetailById?testId=<id>` → 返回 `id, testName, testClassroom, testCreatetime, testEndtime, testType, testDescribe, testAnswerStartShowtime, testAnswerEndShowtime ...`（**只读实测已通**）。

## 2. 给班测挂题

`POST /teacher/addClassTestList`（JSON body）

```json
{"list": [
  {"score": 100, "theListId": 29114, "questionId": 1286, "quesTypeId": "5"}
]}
```

- `theListId` = 刚建的 `testId`；`questionId` = 题库记录内部 `id`；`quesTypeId` = 字符串 "5"（编程题）。
- 来源：`chunk-caee2382` → `submit_topic_list()` 把 `SubmitTable` 的
  `{score, topicListId, raceListId, quesTypeId}` 映射成 `{score, theListId, questionId, quesTypeId}`；
  选题目组件在 `chunk-44eaacfb`（`addtopic`）。
- 题源对应（前端 `addtopic.btnTypeList`）：
  - 编程题 `5`：`POST /questionTk/getPage` 的记录 `id`；
  - 单选/判断 `1`/`2`：`POST /gesp/teacher/questionList` 的记录 `id`；
  - 试卷 `6` / 课后练习 `7`：`POST /gesp/teacher/examList` 的记录 `id`。
- 回读：`GET /teacher/getClassTestList?testId=<testId>` → `[{score, topicId, topicName, id, quesTypeId}]`
  （**2026-12-25 只读实测已通**）。注意：同端点传 `classId` 返回 `[]`（旧文档写的“班级课次列表”口径不可靠；
  前端编辑页 `added_Test()` 就是传 `{testId}` 取题目清单的）。

## 3. 建 / 改作业基本信息

`POST /workTeacher/updateWork`（JSON body）

```json
{
  "workClassroom": 12851,
  "id": 0,
  "workName": "第17次课 作业",
  "workCreatetime": "2026-12-27 16:30:00",
  "workEndtime": "2028-12-27 16:30:00",
  "workAnswerStartShowtime": "2028-12-27 16:30:00",
  "workAnswerEndShowtime": "2030-12-27 16:30:00",
  "workDescribe": "第17次课 作业"
}
```

- 返回 `data` 直接是 `workId` 数字/数字串（前端 `Number(a)` 后当 `raceListId` 用）。
- 前端校验：`workName` 1~20 字；`workDescribe` 必填；两个时间范围必填。
- 来源：`chunk-07d1f79a`（路由 `new-work`，组件 `c47c`，`saveWork()`）。
- 回显：`GET /workTeacher/updateWorkById?workId=<id>`（**只读实测已通**）。

## 4. 给作业挂题

`POST /workTeacher/addTWorkTopic`（JSON body）

```json
{"list": [
  {"raceListId": 31776, "topicListId": 1286, "score": 100, "quesTypeId": "5"}
]}
```

- ⚠️ 与班测的字段名**不同**：作业是 `raceListId` + `topicListId`，不是 `theListId` + `questionId`。
- 来源：`chunk-07d1f79a` 的 `submit_topic_list()` 原样把 `SubmitTable` 的
  `{raceListId, topicListId, score, quesTypeId}` 交给 `addTWorkTopic`。
- 回读：`GET /workTeacher/workAllTopic?workId=<workId>` → 同形状题目数组（**只读实测已通**）。

## 5. 本 skill 用到的读接口（都在 endpoints.md 有档）

| 端点 | 参数 | 用途 / 备注 |
|---|---|---|
| `GET /classroomAdmin/getClass` | `page,pageSize,search` | 班级列表。字段含 `classroomName,className,weeks(JSON串),haveTime,startTime,endTime,classroomNum,isDelete,isOver`。**2026-12-25 复核：`search` 同时命中班级 id 与班名**；`classroomNum` 是 `[1..N]` 数组（`max` = 总课次，可判断课程是否已上完）。 |
| `GET /student/getAllTest` | `studentId,classId,page,pageSize` | 班测列表 `{list:[{testid,testName,createTime,endTime,sum,...}],total}`；教师用自己 id 当 `studentId` 即可（全班级）。 |
| `GET /student/getAllWork` | 同上 | 作业列表（`workid,workName,createTime,endTime,sum,...`）。 |
| `POST /questionTk/getPage` | `page,pageSize,title,role,userId,difficultyDenchmarking:null,difficultyRating:0,knowledgeId:"",origin:"",level:0,ruleType:"",course:""` | 按题号/题名模糊搜题库。返回 `records[{id,displayId,title,...}]`；**必须再精确核题号**。 |
| `GET /teacher/getClassTestList` | `testId` | 班测题目回显 `[{score,topicId,topicName,id,quesTypeId}]`。 |
| `GET /workTeacher/workAllTopic` | `workId` | 作业题目回显，同形。 |
| `GET /test/getTestDetailById` | `testId` | 班测基本信息回显。 |
| `GET /workTeacher/updateWorkById` | `workId` | 作业基本信息回显。 |

## 6. 写后回读核验（脚本已做）

1. 建完：`GET /test/getTestDetailById?testId=` / `GET /workTeacher/updateWorkById?workId=` 看名字、时间是否落上；
2. 挂题后：`GET /teacher/getClassTestList?testId=` / `GET /workTeacher/workAllTopic?workId=` 数题目、
   对照期望的 `questionId` 有没有缺；
3. 如挂题失败：**不要重复创建** —— 用 `assign.py add-questions --kind test|work --id <新 id> ... --apply` 续跑。

## 7. 证据与改版后重找方法

- 主包：`app.660efb50.js`（与 endpoints.md §1.4 的 hash 一致）。
- 相关 chunk：
  - `chunk-caee2382.*.js` → 新建/编辑班测（`testBaseMess`，`/teacher/addTest`、`/teacher/addClassTestList`）
  - `chunk-44eaacfb.*.js` → 选题目页 `addtopic`（`questionTk/getPage`、`gesp/teacher/questionList`、`examList`）
  - `chunk-07d1f79a.*.js` → 新建/编辑作业（`workTeacher/updateWork`、`workTeacher/addTWorkTopic`）
  - `chunk-8e34bd32.*.js` → 班测简介页（`classExamForm`）
  - API 模块 `1b42` 在多个 chunk 内重复（同一组函数，不同压缩导出字母）。
- 重找：`grep -oE 'url:"[^"]+"' chunk-*.js | sort -u`，或按上面组件号找 `Object(<api>.<letter>)` 调用点看参数形状。

## 8. 课次与命名：2026-12-26 真实观察

- 26秋 CSP-S组算法六期（教学服务）有两个同名平行班：id=11856（周六 17:20–20:20）与 id=11779（周六 13:30–16:30）。
  两者 `startTime=2026-09-05`、`weeks=["星期六"]`、`classroomNum=[1..14]`、`isOver=null`。
- 按 `startTime + weeks` 自然周顺推到 2026-12-26 是第 **17** 个周六，但实际课程只有 14 次：
  id=11856 布置前的班测/作业记录到 `13_树形DP2` / `13_作业`（创建于 2026-12-19），下一周六应为第 14 讲；
  id=11779 已在 2026-12-19 建过 `14_期末`（班测 id=29133，3 题）与 `14_复习`（作业 id=31797，14 题）。
  因此不能把 `名义周次 > classroomNum max` 直接当“课程已结束”，也不能无条件取 min(名义值, 总课次)（之后每个周六都会看起来像第 14 讲）。
- 可用的进度证据：`getAllTest(classId)` / `getAllWork(classId)` 返回项的 `testName` / `workName` 和 `createTime`。
  名称里可识别的讲次编号（`schedule.lesson_no_from_name`）给出已上到的最大课次；其最晚创建日期吸附到最近上课日作锚点，
  再按上课星期顺推到目标日。id=11856 在 12月19日的记录最大为 13，锚点 12月19日，到 12月26日 +1 得 14。
  这是依赖教师命名与创建时间（离上课日 ±7 天内）的启发式，不是平台权威排课表；证据不足必须标 `needsReview`。
- 同一课程的命名不是通用默认：本案例最近记录为 `14_期末` / `14_复习`，描述 `"1"`，班测 `testType="IOI"`，每题 100 分。
  这些可从 `/test/getTestDetailById?testId=`、`/workTeacher/updateWorkById?workId=` 读取并由
  `plan --follow-ref-style` 采用；时间窗不继承，仍按主可见/答案可见各 2 年。历届命名有 `14_期末练习`、`算法六_14期末` 等变体，
  所以不要根据“14”或“期末”自行拼名称，复制已选同讲参考项最稳。
