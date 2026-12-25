# asc-teacher-helper（爱思创教师助手 skill）

辅助爱思创（[aisichuang.net](https://www.aisichuang.net)）教师完成教学工作的 Agent Skill。
接口全部来自已记录的接口文档（`references/endpoints.md`）与本次补充的静态逆向记录
（`references/class-test-work-write-api.md`）。

## 当前功能

| # | 功能 | 说明 |
|---|---|---|
| 1 | 布置班级课堂练习（班测）/ 家庭作业 | 按老师描述的时间定位班级 → 创建班测/作业 → 加题（指定题号/题名，或自动参考同课程已上过的班的题） |

后续功能按使用需要追加。

## 目录

```
SKILL.md                              # Skill 入口（Agent 读这个）
skill.json                            # 清单（版本 / 关键词 / 资源 / 变更）
references/
  endpoints.md                        # 接口文档快照（源自 teacherHelper/docs/endpoints.md，2026-12-25）
  class-test-work-write-api.md        # 班测/作业 写接口补充（静态逆向 + 只读复核）
scripts/
  asc_api.py                          # 爱思创接口客户端（标准库；登录 / 节流 / 错误分类）
  schedule.py                         # 班级时间匹配 / 课次推算（纯函数）
  assign.py                           # 功能 1 CLI：find-class / plan / apply / add-questions / list
tests/
  fake_asc.py                         # 本地假站点（离线回归，不触达真实站点）
  test_assign.py                      # 30 项回归
```

## 快速开始

```bash
# 1) 登录（密码终端输入，不落盘；写入 ~/.config/asc-helper/auth.json）
python3 scripts/asc_api.py login --phone <手机号>

# 2) 按时间找班
python3 scripts/assign.py find-class --date 2026-12-27 --time 13:30

# 3) 出方案（只读，不发写请求）
python3 scripts/assign.py plan --kind test --class-id 12851 --date 2026-12-27

# 4) 老师确认后落库
python3 scripts/assign.py apply --kind test --class-id 12851 --date 2026-12-27
```

没有指定题目时，`plan` 会自动从「同课程、已上过同一课次」的班级里找对应的班测/作业作参考；
也可以 `--questions "A0647,A0655"` 指定题目，或 `--ref-class-id/--ref-test-id` 指定参考。

也可以不在终端登录，直接用环境变量：`ASC_AUTH_JSON` = 四个鉴权头的 JSON 字符串（或文件路径）；
`auth.json` 的格式与 `~/.probe/asc_auth.json` 一类短名格式都兼容（token/sid/csrf/role/id）。

## 回归

```bash
python3 -m unittest discover -s tests -v
```

全部走本地 fake 站点（`tests/fake_asc.py`），不触达真实爱思创站点。

## 已知边界

- **写接口未真机实测**：`/teacher/addTest`、`/teacher/addClassTestList`、`/workTeacher/updateWork`、
  `/workTeacher/addTWorkTopic` 来自 2026-12-25 站点前端 bundle（`app.660efb50.js`）静态逆向；
  读接口与题型、`getClassTestList?testId=` / `workAllTopic` 等已只读复核。第一次使用请先拿一个班试。
- 同课程/课次推断基于 `startTime + weeks`（不排除节假日调课）；`plan` 会打印「第 N 次课」供老师核对，
  不对可用 `--name` 改。
- 课次编号识别（`schedule.lesson_no_from_name`）为精简版，只用于参考匹配的兜底，不参与决定题目的正确性。

## 注册到 Agent（可选）

本机 skill 目录以软链指过来即可，例如：

```bash
ln -s /home/wyao/GitHub/ascHelper ~/.config/office-raccoon/agent/skills/asc-teacher-helper
```
