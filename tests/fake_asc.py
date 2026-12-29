#!/usr/bin/env python3
"""本地假爱思创站点（离线回归用）——只实现 asc-teacher-helper 用到的端点。

启动后把 ASC_BASE_URL 指向 http://127.0.0.1:<port>/tiku 即可。
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

TOKEN = "test-satoken"


def _class(cid, name, weeks, have_time, start, password="secret"):
    return {
        "id": cid, "className": name, "classroomName": name,
        "classroomNum": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17],
        "classroomStuNum": 10, "season": "秋", "startTime": start, "endTime": None,
        "weeks": json.dumps(weeks, ensure_ascii=False), "haveTime": have_time,
        "isDelete": 0, "isOver": None, "newWork": 0,
        "classroomPassword": password, "classroomBulletin": "内部公告-不应出现在输出里",
    }


def add_holiday_fixture(state: "FakeState") -> None:
    """加入 26 秋算法六期晚班/午班：自然周 17，实际课次只排了 14 次。"""
    target = _class(1101, "(26秋)CSP-S组算法六期(教学服务)",
                    ["星期六"], "17:20-20:20", "2026-09-05")
    reference = _class(1102, "(26秋)CSP-S组算法六期(教学服务)",
                       ["星期六"], "13:30-16:30", "2026-09-05")
    target["classroomNum"] = list(range(1, 15))
    reference["classroomNum"] = list(range(1, 15))
    state.classes.extend([target, reference])

    def row(kind, rid, name, created, n):
        return {"testid" if kind == "test" else "workid": rid,
                ("testName" if kind == "test" else "workName"): name,
                "createTime": created, "endTime": "2028-01-01 08:00:00",
                "sum": n, "crater": "测试老师"}

    # 晚班已有记录到第 13 讲；第 14 讲尚未布置。
    state.tests[1101] = [
        row("test", 5101, "11_背包DP", "2026-12-05 17:00:00", 3),
        row("test", 5102, "12_树形DP1", "2026-12-12 17:00:00", 3),
        row("test", 5103, "13_树形DP2", "2026-12-19 17:00:00", 3),
    ]
    state.works[1101] = [
        row("work", 6101, "11_作业", "2026-12-05 19:00:00", 2),
        row("work", 6102, "12_作业", "2026-12-12 19:00:00", 2),
        row("work", 6103, "13_作业", "2026-12-19 19:00:00", 2),
    ]
    # 同课程午班提前一周完成第 14 讲；名称、描述、类型与题目都可供继承。
    state.tests[1102] = [
        row("test", 5900, "13_树形DP2", "2026-12-12 13:00:00", 3),
        row("test", 5901, "14_期末", "2026-12-19 13:06:00", 3),
    ]
    state.works[1102] = [
        row("work", 6900, "13_作业", "2026-12-12 16:00:00", 2),
        row("work", 6901, "14_复习", "2026-12-19 16:00:00", 4),
    ]
    state.test_questions[5901] = [
        {"score": 100, "topicId": "A0100", "topicName": "图论基础",
         "id": 105, "quesTypeId": 5},
        {"score": 100, "topicId": "A0200", "topicName": "图论进阶",
         "id": 106, "quesTypeId": 5},
        {"score": 100, "topicId": "A0647", "topicName": "区间和为K",
         "id": 107, "quesTypeId": 5},
    ]
    state.work_questions[6901] = [
        {"score": "100", "topicId": "A0001", "topicName": "求和",
         "id": 101, "quesTypeId": 5},
        {"score": "100", "topicId": "A0003", "topicName": "排序",
         "id": 103, "quesTypeId": 5},
        {"score": "100", "topicId": "A0100", "topicName": "图论基础",
         "id": 105, "quesTypeId": 5},
        {"score": "100", "topicId": "A0647", "topicName": "区间和为K",
         "id": 107, "quesTypeId": 5},
    ]
    state.test_details[5901] = {
        "id": 5901, "testName": "14_期末", "testClassroom": 1102,
        "testType": "IOI", "testDescribe": "1",
        "testCreatetime": "2026-12-19 13:06:00",
    }
    state.work_details[6901] = {
        "id": 6901, "workName": "14_复习", "workClassroom": 1102,
        "workDescribe": "1", "workCreatetime": "2026-12-19 16:00:00",
    }


def add_algorithm_seven_fixture(state: "FakeState") -> None:
    """26 秋算法七期：上午班在 2027-01-02 上第 14 讲；周日班已提前上过第 14 讲。"""
    morning = _class(1110, "(26秋)CSP-S组算法七期(教学服务)",
                     ["星期六"], "08:30-11:30", "2026-09-05")
    morning["classroomNum"] = list(range(1, 15))
    ref = _class(1111, "(26秋)CSP-S组算法七期(教学服务)",
                 ["星期日"], "17:20-20:20", "2026-09-06")
    ref["classroomNum"] = list(range(1, 15))
    state.classes.extend([morning, ref])

    def row(kind, rid, name, created, n):
        return {"testid" if kind == "test" else "workid": rid,
                ("testName" if kind == "test" else "workName"): name,
                "createTime": created, "endTime": "2028-01-01 08:00:00",
                "sum": n, "crater": "测试老师"}

    state.tests[1110] = [
        row("test", 5110, "12_状压DP", "2026-12-19 08:00:00", 3),
        row("test", 5111, "13_DP优化", "2026-12-26 08:30:00", 3),
    ]
    state.works[1110] = [
        row("work", 6110, "12_作业", "2026-12-19 11:00:00", 2),
        row("work", 6111, "13_作业", "2026-12-26 11:30:00", 2),
    ]
    state.tests[1111] = [
        row("test", 5902, "14_期末", "2026-12-20 17:00:00", 3),
    ]
    state.works[1111] = [
        row("work", 6902, "14_复习", "2026-12-20 20:00:00", 2),
    ]
    state.test_questions[5902] = [
        {"score": 100, "topicId": "T0436", "topicName": "算法七_期末_06",
         "id": 201, "quesTypeId": 5},
        {"score": 100, "topicId": "T0795", "topicName": "算法七_期末_07",
         "id": 202, "quesTypeId": 5},
    ]
    state.work_questions[6902] = [
        {"score": "100", "topicId": "A0502", "topicName": "中位数2",
         "id": 203, "quesTypeId": 5},
        {"score": "100", "topicId": "A1513", "topicName": "压缩比",
         "id": 204, "quesTypeId": 5},
    ]
    state.test_details[5902] = {
        "id": 5902, "testName": "14_期末", "testClassroom": 1111,
        "testType": "IOI", "testDescribe": "1",
        "testCreatetime": "2026-12-20 17:00:00",
    }
    state.work_details[6902] = {
        "id": 6902, "workName": "14_复习", "workClassroom": 1111,
        "workDescribe": "1", "workCreatetime": "2026-12-20 20:00:00",
    }


class FakeState:
    def __init__(self):
        self.requests: list[dict] = []
        self.classes = [
            _class(1001, "(26秋)算法四 周六班", ["星期六"], "13:30-16:30", "2026-09-05"),
            _class(1002, "(26秋)算法四 周三班", ["星期三"], "18:30-20:30", "2026-09-02"),
            _class(1003, "(26秋)算法四 周日班", ["星期日"], "09:00-12:00", "2026-09-06"),
            _class(1004, "(26秋)C++入门 周六班", ["星期六"], "09:00-12:00", "2026-09-05"),
            _class(1005, "(26秋)Python 周日班", ["星期日"], "09:00-12:00|13:30-16:30",
                   "2026-09-06"),
        ]
        self.questions = [
            {"id": 101, "displayId": "A0001", "title": "求和"},
            {"id": 102, "displayId": "A0002", "title": "最大值"},
            {"id": 103, "displayId": "A0003", "title": "排序"},
            {"id": 104, "displayId": "A0004", "title": "排序"},
            {"id": 105, "displayId": "A0100", "title": "图论基础"},
            {"id": 106, "displayId": "A0200", "title": "图论进阶"},
            {"id": 107, "displayId": "A0647", "title": "区间和为K"},
            {"id": 108, "displayId": "A0655", "title": "排队接水"},
        ]
        # 班级 → 已有测试列表（字段照真机 getTestList/getAllTest）
        self.tests: dict[int, list[dict]] = {
            1002: [{
                "testid": 5001, "testName": "17_模拟", "createTime": "2026-12-23 12:00:00",
                "endTime": "2027-01-01 08:00:00", "sum": 2, "crater": "测试老师",
            }],
            1004: [{
                "testid": 5003, "testName": "03_循环", "createTime": "2026-10-01 12:00:00",
                "endTime": "2027-01-01 08:00:00", "sum": 1, "crater": "测试老师",
            }],
        }
        self.test_questions: dict[int, list[dict]] = {
            5001: [
                {"score": 100, "topicId": "A0001", "topicName": "求和", "id": 101,
                 "quesTypeId": 5},
                {"score": 100, "topicId": "A0002", "topicName": "最大值", "id": 102,
                 "quesTypeId": 5},
            ],
            5003: [
                {"score": 100, "topicId": "A0100", "topicName": "图论基础", "id": 105,
                 "quesTypeId": 5},
            ],
        }
        self.works: dict[int, list[dict]] = {
            1002: [{
                "workid": 6001, "workName": "17_作业", "createTime": "2026-12-23 12:00:00",
                "endTime": "2027-01-01 08:00:00", "sum": 2, "crater": "测试老师",
            }],
        }
        self.work_questions: dict[int, list[dict]] = {
            6001: [
                {"score": "100", "topicId": "A0003", "topicName": "排序", "id": 103,
                 "quesTypeId": 5},
                {"score": "100", "topicId": "A0647", "topicName": "区间和为K", "id": 107,
                 "quesTypeId": 5},
            ],
        }
        self.test_details: dict[int, dict] = {
            5001: {"id": 5001, "testName": "17_模拟", "testClassroom": 1002,
                   "testType": "IOI", "testDescribe": "1"},
        }
        self.work_details: dict[int, dict] = {
            6001: {"id": 6001, "workName": "17_作业", "workClassroom": 1002,
                   "workDescribe": "1"},
        }
        self.next_test_id = 7001
        self.next_work_id = 8001
        self.fail_add_topics = False
        self.fail_add_topics_kind = None  # None / "test" / "work"
        self.fail_create = False
        self.auth_token = TOKEN
        self.gesp_exams: dict[int, dict] = {}
        self.gesp_programs: dict[int, list[dict]] = {}
        self.next_exam_id = 9001
        self.created_problems: dict[int, dict] = {}
        self.next_problem_id = 10001
        self.uploaded_cases: list[dict] = []

    # -- helpers --
    def find_question(self, qid: int):
        for q in self.questions:
            if q["id"] == int(qid):
                return q
        return None

    def add_test(self, payload: dict) -> dict:
        tid = self.next_test_id
        self.next_test_id += 1
        rec = {
            "id": tid,
            "testClassroom": payload.get("testClassroom"),
            "testName": payload.get("testName"),
            "testType": payload.get("testType"),
            "testCreatetime": payload.get("testCreatetime"),
            "testEndtime": payload.get("testEndtime"),
            "testAnswerStartShowtime": payload.get("testAnswerStartShowtime"),
            "testAnswerEndShowtime": payload.get("testAnswerEndShowtime"),
            "testDescribe": payload.get("testDescribe"),
        }
        self.test_details[tid] = rec
        self.test_questions[tid] = []
        item = {
            "testid": tid, "testName": rec["testName"],
            "createTime": rec["testCreatetime"], "endTime": rec["testEndtime"],
            "sum": 0, "crater": "测试老师",
        }
        self.tests.setdefault(int(payload.get("testClassroom") or 0), []).append(item)
        return {"testId": tid}

    def add_work(self, payload: dict) -> int:
        wid = self.next_work_id
        self.next_work_id += 1
        rec = {
            "id": wid,
            "workClassroom": payload.get("workClassroom"),
            "workName": payload.get("workName"),
            "workCreatetime": payload.get("workCreatetime"),
            "workEndtime": payload.get("workEndtime"),
            "workAnswerStartShowtime": payload.get("workAnswerStartShowtime"),
            "workAnswerEndShowtime": payload.get("workAnswerEndShowtime"),
            "workDescribe": payload.get("workDescribe"),
        }
        self.work_details[wid] = rec
        self.work_questions[wid] = []
        item = {
            "workid": wid, "workName": rec["workName"],
            "createTime": rec["workCreatetime"], "endTime": rec["workEndtime"],
            "sum": 0, "crater": "测试老师",
        }
        self.works.setdefault(int(payload.get("workClassroom") or 0), []).append(item)
        return wid


def make_handler(state: FakeState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_a):  # 静音
            pass

        def _send(self, obj, status=200):
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _record(self, method, path, query, body=None):
            state.requests.append({"method": method, "path": path,
                                   "query": query, "body": body})

        def _handle(self, method: str):
            parsed = urlparse(self.path)
            path = parsed.path
            if path.startswith("/tiku"):
                path = path[len("/tiku"):] or "/"
            query = {k: v[-1] for k, v in parse_qs(parsed.query).items()}
            body = None
            if method == "POST":
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw.decode("utf-8") or "{}")
                except ValueError:
                    body = None
            self._record(method, path, query, body)

            # ---------- GESP / 组卷 / 编程题上传（离线夹具） ----------
            if path == "/gesp/student/getListLabelCode":
                return self._send({"code": 200, "msg": "success", "data": {
                    "gesp_level": [
                        {"id": 15 + i, "labelName": f"GESP{c}级"}
                        for i, c in enumerate("一二三四五六七八")],
                    "past_year": [{"id": 95, "labelName": "2026真题"}],
                    "model_year": [{"id": 96, "labelName": "2026年模考题"}],
                }})
            if path == "/gesp/teacher/examAdd":
                eid = state.next_exam_id; state.next_exam_id += 1
                b = body or {}
                state.gesp_exams[eid] = {
                    "id": eid, "examName": b.get("examName"),
                    "questionList": [], "totalScore": 0,
                }
                state.gesp_programs[eid] = []
                return self._send({"code": 200, "msg": "success",
                                   "data": state.gesp_exams[eid]})
            if path == "/gesp/teacher/addExamQues":
                b = body or {}; eid = int(b.get("id") or 0)
                ex = state.gesp_exams.get(eid)
                if not ex:
                    return self._send({"code": 0, "msg": "考试不存在", "data": None})
                ex["questionList"] = b.get("questionList") or []
                ex["totalScore"] = sum(int(q.get("score") or 0) for q in ex["questionList"])
                return self._send({"code": 200, "msg": "success", "data": ex})
            if path == "/gesp/teacher/addExamProgramItem":
                b = body or {}; eid = int(b.get("id") or 0)
                ex = state.gesp_exams.get(eid)
                if not ex:
                    return self._send({"code": 0, "msg": "考试不存在", "data": None})
                state.gesp_programs[eid] = b.get("questionTypeList") or []
                ex["totalScore"] = sum(int(q.get("score") or 0) for q in ex["questionList"]) + \
                    sum(int(q.get("questionScore") or 0) for q in state.gesp_programs[eid])
                return self._send({"code": 200, "msg": "success", "data": ex})
            if path == "/gesp/teacher/examInfo":
                eid = int(query.get("examId") or 0)
                return self._send({"code": 200, "msg": "success",
                                   "data": state.gesp_exams.get(eid, {})})
            if path == "/gesp/teacher/listExamProgramItem":
                eid = int(query.get("examId") or 0)
                return self._send({"code": 200, "msg": "success", "data": {
                    "questionTypeList": state.gesp_programs.get(eid, [])}})
            if path == "/gesp/teacher/examList":
                recs = [{"id": e["id"], "examName": e["examName"]}
                        for e in state.gesp_exams.values()]
                return self._send({"code": 200, "msg": "success",
                                   "data": {"list": recs, "total": len(recs)}})
            if path == "/lable/TkChooseQuestion":
                return self._send({"code": 200, "msg": "success", "data": {
                    "knowledgeTwo": [{"id": 134, "knowledge": "其他"}],
                    "subjects": [{"id": 64, "subjectId": "其他"}],
                    "origins": [{"id": 38, "originId": "其他"}],
                    "knowledges": []}})
            if path == "/difficulty/getDifficultyList":
                return self._send({"code": 200, "msg": "success", "data": {
                    "difficultyBenchmarkings": [{"id": 2, "name": "其他"}]}})
            if path == "/api/admin/test_case":
                cid = 7000 + len(state.uploaded_cases) + 1
                state.uploaded_cases.append({"id": cid})
                return self._send({"code": 200, "msg": "success",
                                   "data": {"id": cid,
                                            "info": [{"score": 100, "testCaseId": 1}]}})
            if path == "/api/admin/problem":
                b = body or {}
                pid = state.next_problem_id; state.next_problem_id += 1
                state.created_problems[pid] = {**b, "id": pid,
                                               "title": b.get("title")}
                return self._send({"code": 200, "msg": "success",
                                   "data": state.created_problems[pid]})
            if path == "/api/admin/problem/update":
                b = body or {}
                pid = int(b.get("id") or 0)
                if not pid or pid not in state.created_problems:
                    return self._send({"code": 0, "msg": "题目不存在", "data": None})
                state.created_problems[pid] = {**state.created_problems[pid], **b, "id": pid}
                return self._send({"code": 200, "msg": "success",
                                   "data": state.created_problems[pid]})
            if path == "/api/getProblemOjDto":
                pid = int(query.get("problemId") or 0)
                return self._send({"code": 200, "msg": "success",
                                   "data": state.created_problems.get(pid, {})})

            if path == "/api/profile":
                return self._send({"code": 200, "msg": "success",
                                   "data": {"csrftoken": "csrf-test"}})
            if path == "/login/loginByPassword":
                return self._send({"code": 200, "msg": "success", "data": {
                    "tokenValue": state.auth_token, "sessionid": "sid-test",
                    "csrftoken": "csrf-test", "role": "teacher", "id": 487}})

            # 其余端点要 satoken
            if self.headers.get("satoken") != state.auth_token:
                return self._send({"code": 500, "msg": "未能读取到有效Token", "data": None})

            if path == "/classroomAdmin/getClass":
                page = int(query.get("page") or 1)
                ps = int(query.get("pageSize") or 20)
                search = str(query.get("search") or "")
                recs = [c for c in state.classes
                        if (not search) or (search in c["classroomName"])
                        or (search == str(c["id"]))]
                total = len(recs)
                start = (page - 1) * ps
                return self._send({"code": 200, "msg": "success",
                                   "data": {"records": recs[start:start + ps], "total": total}})
            if path == "/classroomTeacher/getByRoomId":
                cid = int(query.get("classId") or 0)
                rec = next((c for c in state.classes if c["id"] == cid), None)
                if not rec:
                    return self._send({"code": 0, "msg": "班级不存在", "data": None})
                # 照真机：这个详情接口的 weeks/haveTime/startTime 是 None
                brief = {k: rec.get(k) for k in rec}
                brief.update({"weeks": None, "haveTime": None, "startTime": None})
                return self._send({"code": 200, "msg": "success", "data": brief})

            if path == "/student/getAllTest":
                cid = int(query.get("classId") or 0)
                lst = state.tests.get(cid, [])
                return self._send({"code": 200, "msg": "success",
                                   "data": {"list": lst, "total": len(lst)}})
            if path == "/student/getAllWork":
                cid = int(query.get("classId") or 0)
                lst = state.works.get(cid, [])
                return self._send({"code": 200, "msg": "success",
                                   "data": {"list": lst, "total": len(lst)}})
            if path == "/student/getTestList":
                tid = int(query.get("testId") or 0)
                return self._send({"code": 200, "msg": "success",
                                   "data": state.test_questions.get(tid, [])})
            if path == "/student/getWorkList":
                wid = int(query.get("workId") or 0)
                return self._send({"code": 200, "msg": "success",
                                   "data": state.work_questions.get(wid, [])})
            if path == "/teacher/getClassTestList":
                tid = query.get("testId")
                if tid:
                    return self._send({"code": 200, "msg": "success",
                                       "data": state.test_questions.get(int(tid), [])})
                return self._send({"code": 200, "msg": "success", "data": []})
            if path == "/test/getTestDetailById":
                tid = int(query.get("testId") or 0)
                return self._send({"code": 200, "msg": "success",
                                   "data": state.test_details.get(tid, {})})
            if path == "/workTeacher/workAllTopic":
                wid = int(query.get("workId") or 0)
                return self._send({"code": 200, "msg": "success",
                                   "data": state.work_questions.get(wid, [])})
            if path == "/workTeacher/updateWorkById":
                wid = int(query.get("workId") or 0)
                return self._send({"code": 200, "msg": "success",
                                   "data": state.work_details.get(wid, {})})

            if path == "/questionTk/getPage":
                b = body or {}
                title = str(b.get("title") or "").lower()
                page = int(b.get("page") or 1)
                ps = int(b.get("pageSize") or 10)
                recs = [q for q in state.questions
                        if (not title) or title in q["displayId"].lower()
                        or title in q["title"].lower()]
                start = (page - 1) * ps
                return self._send({"code": 200, "msg": "success",
                                   "data": {"records": recs[start:start + ps],
                                            "total": len(recs)}})

            if path == "/teacher/addTest":
                if state.fail_create:
                    return self._send({"code": 500, "msg": "网络出现错误，请刷新界面!",
                                       "data": None})
                data = state.add_test(body or {})
                return self._send({"code": 200, "msg": "成功", "data": data})

            if path == "/teacher/addClassTestList":
                if state.fail_add_topics or state.fail_add_topics_kind == "test":
                    return self._send({"code": 500, "msg": "网络出现错误，请刷新界面!",
                                       "data": None})
                for it in (body or {}).get("list") or []:
                    tid = int(it.get("theListId") or 0)
                    q = state.find_question(int(it.get("questionId") or 0)) or {}
                    state.test_questions.setdefault(tid, []).append({
                        "score": int(it.get("score") or 100),
                        "topicId": q.get("displayId", ""),
                        "topicName": q.get("title", ""),
                        "id": int(it.get("questionId") or 0),
                        "quesTypeId": it.get("quesTypeId"),
                    })
                return self._send({"code": 200, "msg": "成功", "data": "添加成功"})

            if path == "/workTeacher/updateWork":
                if state.fail_create:
                    return self._send({"code": 500, "msg": "网络出现错误，请刷新界面!",
                                       "data": None})
                wid = state.add_work(body or {})
                return self._send({"code": 200, "msg": "成功", "data": wid})

            if path == "/workTeacher/addTWorkTopic":
                if state.fail_add_topics or state.fail_add_topics_kind == "work":
                    return self._send({"code": 500, "msg": "网络出现错误，请刷新界面!",
                                       "data": None})
                for it in (body or {}).get("list") or []:
                    wid = int(it.get("raceListId") or 0)
                    q = state.find_question(int(it.get("topicListId") or 0)) or {}
                    state.work_questions.setdefault(wid, []).append({
                        "score": str(it.get("score") or 100),
                        "topicId": q.get("displayId", ""),
                        "topicName": q.get("title", ""),
                        "id": int(it.get("topicListId") or 0),
                        "quesTypeId": it.get("quesTypeId"),
                    })
                return self._send({"code": 200, "msg": "成功", "data": "添加成功"})

            return self._send({"code": 404, "msg": f"unknown path: {path}", "data": None},
                              status=404)

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

    return Handler


class FakeAscServer:
    def __init__(self, state: FakeState | None = None):
        self.state = state or FakeState()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.state))
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.port = self.httpd.server_address[1]

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/tiku"

    def start(self) -> "FakeAscServer":
        self.thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def __enter__(self):
        return self.start()

    def __exit__(self, *_exc):
        self.stop()


if __name__ == "__main__":
    srv = FakeAscServer().start()
    print(srv.base_url)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        srv.stop()
