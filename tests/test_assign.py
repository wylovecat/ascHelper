#!/usr/bin/env python3
"""asc-teacher-helper 离线回归（本地 fake 爱思创站点，不触达真实站点）。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import schedule as sch  # noqa: E402
from fake_asc import (FakeAscServer, FakeState, _class, add_algorithm_seven_fixture,
                      add_holiday_fixture)  # noqa: E402


class ScheduleUnitTest(unittest.TestCase):
    def test_parse_weekdays(self):
        self.assertEqual(sch.parse_weekdays('["星期六"]'), {5})
        self.assertEqual(sch.parse_weekdays(["星期日", "周二"]), {6, 1})
        self.assertEqual(sch.parse_weekdays(None), set())

    def test_parse_time_segments(self):
        self.assertEqual(sch.parse_time_segments("13:30-16:30"), [(810, 990)])
        self.assertEqual(
            sch.parse_time_segments("09:00-12:00|13:30-16:30|09:00-12:00"),
            [(540, 720), (810, 990)])
        self.assertEqual(sch.parse_time_segments(""), [])

    def test_parse_user_date(self):
        self.assertEqual(sch.parse_user_date("2026-12-26"), date(2026, 12, 26))
        self.assertEqual(sch.parse_user_date("2026年12月27日"), date(2026, 12, 27))
        self.assertEqual(sch.parse_user_date("12月27日", today=date(2026, 12, 25)),
                         date(2026, 12, 27))
        self.assertEqual(sch.parse_user_date("明天", today=date(2026, 12, 25)),
                         date(2026, 12, 26))

    def test_natural_time_spec(self):
        morning = sch.parse_time_spec("上午")
        self.assertEqual(morning["segments"], [])
        self.assertTrue(sch.time_matches([(510, 690)], morning))   # 08:30-11:30
        self.assertFalse(sch.time_matches([(810, 990)], morning))  # 13:30-16:30
        self.assertFalse(sch.time_matches([(1040, 1220)], morning))  # 17:20-20:20
        afternoon = sch.parse_time_spec("午班")
        self.assertTrue(sch.time_matches([(810, 990)], afternoon))
        self.assertFalse(sch.time_matches([(1040, 1220)], afternoon))
        evening = sch.parse_time_spec("晚班")
        self.assertTrue(sch.time_matches([(1040, 1220)], evening))
        self.assertFalse(sch.time_matches([(510, 690)], evening))
        # 精确区间与口语词可以混用，且精确匹配优先保留
        mixed = sch.parse_time_spec("08:30-11:30|晚上")
        self.assertIn((510, 690), mixed["segments"])
        self.assertTrue(mixed["start_windows"])

    def test_relative_weekday_and_ambiguity_notes(self):
        today = date(2026, 12, 28)  # 周一
        self.assertEqual(sch.parse_user_date("本周六", today=today),
                         date(2027, 1, 2))
        self.assertEqual(sch.parse_user_date("下周六", today=today),
                         date(2027, 1, 9))
        self.assertEqual(sch.parse_user_date("周六", today=today),
                         date(2027, 1, 2))
        notes = sch.date_ambiguity_notes("下周六", date(2027, 1, 9), today=today)
        self.assertTrue(any("最近即将到来的星期六是 2027-01-02" in n for n in notes))
        self.assertTrue(any("跨年" in n for n in notes))
        bare = sch.date_ambiguity_notes("周六", date(2027, 1, 2), today=today)
        self.assertTrue(any("未说明本周/下周" in n for n in bare))
        self.assertEqual(sch.date_ambiguity_notes("2027-01-02", date(2027, 1, 2)), [])

    def test_add_years_at(self):
        self.assertEqual(sch.add_years_at("2026-12-26 13:30:00", 2),
                         "2028-12-26 13:30:00")
        self.assertEqual(sch.add_years_at("2028-02-29 08:30:00", 1),
                         "2029-02-28 08:30:00")

    def test_lesson_number(self):
        rec = {"startTime": "2026-09-05", "weeks": '["星期六"]'}
        self.assertEqual(sch.lesson_number(rec, date(2026, 12, 26)), 17)
        self.assertEqual(sch.nth_session_date(rec, 17), date(2026, 12, 26))
        self.assertEqual(sch.next_session_after(rec, date(2026, 12, 26)),
                         date(2027, 1, 2))
        self.assertIsNone(sch.lesson_number(rec, date(2026, 9, 1)))

    def test_estimate_progress_from_records_when_calendar_overruns(self):
        rec = {"id": 1101, "startTime": "2026-09-05",
               "weeks": '["星期六"]', "classroomNum": list(range(1, 15))}
        tests = [
            {"testName": "11_背包DP", "createTime": "2026-12-05 17:00:00"},
            {"testName": "12_树形DP1", "createTime": "2026-12-12 17:00:00"},
            {"testName": "13_树形DP2", "createTime": "2026-12-19 17:00:00"},
        ]
        works = [{"workName": "13_作业", "createTime": "2026-12-19 19:00:00"}]
        p = sch.estimate_progress(rec, date(2026, 12, 26), tests, works)
        self.assertEqual(p["lessonNo"], 14)
        self.assertEqual(p["source"], "records")
        self.assertEqual(p["nominalLessonNo"], 17)
        self.assertEqual(p["declaredTotal"], 14)
        self.assertEqual(p["observedMaxLessonNo"], 13)
        self.assertEqual(p["anchorDate"], "2026-12-19")
        self.assertFalse(p["needsReview"])
        self.assertEqual(sch.estimate_progress(rec, date(2026, 12, 19), tests, works)["lessonNo"], 13)
        done = sch.estimate_progress(rec, date(2027, 1, 2), tests, works)
        self.assertEqual((done["lessonNo"], done["source"]), (15, "completed"))

    def test_estimate_progress_ignores_records_created_after_target(self):
        rec = {"startTime": "2026-09-05", "weeks": '["星期六"]',
               "classroomNum": list(range(1, 15))}
        tests = [
            {"testName": "13_树形DP2", "createTime": "2026-12-19 17:00:00"},
            {"testName": "14_期末", "createTime": "2026-12-26 17:20:00"},
        ]
        p = sch.estimate_progress(rec, date(2026, 12, 19), tests, [])
        self.assertEqual((p["lessonNo"], p["observedMaxLessonNo"]), (13, 13))

    def test_estimate_progress_without_evidence_needs_review_not_closed(self):
        rec = {"startTime": "2026-09-05", "weeks": '["星期六"]',
               "classroomNum": list(range(1, 15))}
        p = sch.estimate_progress(rec, date(2026, 12, 26), [], [])
        self.assertIsNone(p["lessonNo"])
        self.assertEqual(p["source"], "unresolved")
        self.assertTrue(p["needsReview"])
        self.assertEqual((p["nominalLessonNo"], p["declaredTotal"]), (17, 14))

    def test_match_class_by_time(self):
        recs = [
            {"id": 1, "classroomName": "A", "weeks": '["星期六"]',
             "haveTime": "13:30-16:30", "startTime": "2026-09-05"},
            {"id": 2, "classroomName": "B", "weeks": '["星期六"]',
             "haveTime": "09:00-12:00", "startTime": "2026-09-05"},
            {"id": 3, "classroomName": "C", "weeks": '["星期日"]',
             "haveTime": "13:30-16:30", "startTime": "2026-09-06"},
        ]
        d = date(2026, 12, 26)  # 星期六
        hits = sch.match_classes(recs, d, sch.parse_time_spec("13:30"))
        self.assertEqual([r["id"] for r in hits], [1])
        hits = sch.match_classes(recs, d, None)
        self.assertEqual(sorted(r["id"] for r in hits), [1, 2])

    def test_same_course(self):
        self.assertTrue(sch.same_course({"classroomName": "算法四 周六班"},
                                        {"className": "算法四 周六班"}))
        # 同课程不同排班槽位（周X班）也算同课程
        self.assertTrue(sch.same_course({"classroomName": "算法四 周六班"},
                                        {"classroomName": "算法四 周日班"}))
        self.assertFalse(sch.same_course({"classroomName": "算法四 周六班"},
                                         {"classroomName": "算法五 周六班"}))
        self.assertFalse(sch.same_course({"classroomName": ""},
                                         {"classroomName": "算法四 周六班"}))

    def test_lesson_no_from_name(self):
        self.assertEqual(sch.lesson_no_from_name("第16次课 课堂练习"), 16)
        self.assertEqual(sch.lesson_no_from_name("17_模拟"), 17)
        self.assertEqual(sch.lesson_no_from_name("04模拟练习"), None)
        self.assertEqual(sch.lesson_no_from_name("01课"), 1)


class CliBase(unittest.TestCase):
    def setUp(self):
        self.state = FakeState()
        self.prepare_state()
        self.srv = FakeAscServer(self.state).start()
        self.tmp = tempfile.TemporaryDirectory()
        self.env = os.environ.copy()
        self.env.update({
            "ASC_BASE_URL": self.srv.base_url,
            "ASC_AUTH_FILE": str(Path(self.tmp.name) / "auth.json"),
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "ASC_AUTH_JSON": json.dumps({
                "satoken": "test-satoken", "sessionid": "sid",
                "csrftoken": "csrf", "X-CSRFToken": "csrf",
                "role": "teacher", "id": 487,
            }, ensure_ascii=False),
        })
        # 去掉可能影响测试的本机变量
        for k in ("ASC_TOKEN_JSON",):
            self.env.pop(k, None)

    def prepare_state(self):
        """子类可在 fake 站点启动前补充场景。"""

    def tearDown(self):
        self.srv.stop()
        self.tmp.cleanup()

    def run_cli(self, *args, script="assign.py", env_extra=None):
        env = self.env.copy()
        if env_extra:
            env.update(env_extra)
        p = subprocess.run(
            [sys.executable, str(SCRIPTS / script), *args],
            env=env, capture_output=True, text=True, timeout=120,
            cwd=str(ROOT),
        )
        return p

    def run_json(self, *args, **kw):
        p = self.run_cli(*args, "--json", **kw)
        try:
            return p.returncode, json.loads(p.stdout)
        except ValueError:
            self.fail(f"非 JSON 输出 rc={p.returncode}\nstdout={p.stdout}\nstderr={p.stderr}")

    def reqs(self, path):
        return [r for r in self.state.requests if r["path"] == path]


class FindClassTest(CliBase):
    def test_unique_match(self):
        rc, out = self.run_json("find-class", "--date", "2026-12-26",
                                "--time", "13:30")
        self.assertEqual(rc, 0)
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["matches"][0]["id"], 1001)
        self.assertEqual(out["matches"][0]["lessonNo"], 17)
        self.assertNotIn("classroomPassword", json.dumps(out, ensure_ascii=False))

    def test_multiple_matches(self):
        rc, out = self.run_json("find-class", "--date", "2026-12-27")
        self.assertEqual(rc, 0)
        self.assertEqual(sorted(x["id"] for x in out["matches"]), [1003, 1005])

    def test_short_auth_shape(self):
        short = json.dumps({"token": "test-satoken", "sid": "sid",
                            "csrf": "csrf", "role": "teacher", "id": 487})
        p = self.run_cli("find-class", "--date", "2026-12-26", "--time", "13:30",
                         "--json", env_extra={"ASC_AUTH_JSON": short})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["count"], 1)

    def test_bad_token(self):
        bad = json.dumps({"satoken": "wrong", "sessionid": "s",
                          "csrftoken": "c", "X-CSRFToken": "c"})
        p = self.run_cli("find-class", "--date", "2026-12-26", "--json",
                         env_extra={"ASC_AUTH_JSON": bad})
        self.assertEqual(p.returncode, 1)
        out = json.loads(p.stdout)
        self.assertIn("登录失效", out["error"])


class PlanTest(CliBase):
    def test_plan_specified_questions(self):
        rc, out = self.run_json(
            "plan", "--kind", "测试", "--class-id", "1001",
            "--date", "2026-12-26", "--questions", "A0001,A0002")
        self.assertEqual(rc, 0, out)
        self.assertTrue(out["preview"])
        self.assertEqual(out["kind"], "test")
        self.assertEqual(out["name"], "第17次课 课堂练习")
        pay = out["create"]["payload"]
        self.assertEqual(pay["testClassroom"], 1001)
        self.assertEqual(pay["id"], 0)
        self.assertEqual(pay["testType"], "OI")
        self.assertEqual(pay["testCreatetime"], "2026-12-26 13:30:00")
        self.assertEqual(pay["testEndtime"], "2028-12-26 13:30:00")
        self.assertEqual(pay["testAnswerStartShowtime"], "2026-12-26 16:30:00")
        self.assertEqual(pay["testAnswerEndShowtime"], "2028-12-26 16:30:00")
        self.assertEqual([q["questionId"] for q in out["questions"]], [101, 102])
        self.assertEqual(out["add"]["payloadTemplate"]["list"][0]["theListId"],
                         "<createdId>")
        self.assertNotIn("classroomPassword", json.dumps(out, ensure_ascii=False))
        # 只读：没有任何写请求
        self.assertEqual(self.reqs("/teacher/addTest"), [])

    def test_plan_question_ambiguous(self):
        rc, out = self.run_json(
            "plan", "--kind", "test", "--class-id", "1001",
            "--date", "2026-12-26", "--questions", "排序")
        self.assertEqual(rc, 1)
        self.assertFalse(out["ok"])
        self.assertEqual(len(out["candidates"]), 2)

    def test_plan_question_not_found(self):
        rc, out = self.run_json(
            "plan", "--kind", "test", "--class-id", "1001",
            "--date", "2026-12-26", "--questions", "Z9999")
        self.assertEqual(rc, 1)
        self.assertIn("找不到题目", out["error"])

    def test_plan_auto_reference_test(self):
        rc, out = self.run_json(
            "plan", "--kind", "test", "--class-id", "1001", "--date", "2026-12-26")
        self.assertEqual(rc, 0, out)
        ref = out["reference"]
        self.assertEqual(ref["classId"], 1002)
        self.assertEqual(ref["id"], 5001)
        self.assertEqual(ref["sessionDate"], "2026-12-23")
        self.assertEqual([q["questionId"] for q in out["questions"]], [101, 102])

    def test_plan_auto_reference_work(self):
        rc, out = self.run_json(
            "plan", "--kind", "作业", "--class-id", "1001", "--date", "2026-12-26")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["kind"], "work")
        ref = out["reference"]
        self.assertEqual(ref["id"], 6001)
        self.assertEqual([q["questionId"] for q in out["questions"]], [103, 107])
        pay = out["create"]["payload"]
        self.assertEqual(pay["workClassroom"], 1001)
        self.assertEqual(pay["workCreatetime"], "2026-12-26 16:30:00")
        self.assertEqual(pay["workEndtime"], "2028-12-26 16:30:00")
        self.assertEqual(pay["workAnswerStartShowtime"], "2028-12-26 16:30:00")
        self.assertEqual(pay["workAnswerEndShowtime"], "2030-12-26 16:30:00")

    def test_plan_no_reference_available(self):
        rc, out = self.run_json(
            "plan", "--kind", "test", "--class-id", "1004", "--date", "2026-12-26")
        self.assertEqual(rc, 1)
        self.assertIn("没有用 --questions 指定题目", out["error"])

    def test_plan_multi_class_needs_class_id(self):
        rc, out = self.run_json(
            "plan", "--kind", "test", "--date", "2026-12-27")
        self.assertEqual(rc, 1)
        self.assertEqual(len(out["candidates"]), 2)

    def test_plan_time_mismatch(self):
        rc, out = self.run_json(
            "plan", "--kind", "test", "--class-id", "1001",
            "--date", "2026-12-26", "--time", "09:00-12:00",
            "--questions", "A0001")
        self.assertEqual(rc, 1)
        self.assertIn("对不上", out["error"])

    def test_plan_window_overrides(self):
        rc, out = self.run_json(
            "plan", "--kind", "test", "--class-id", "1001", "--date", "2026-12-26",
            "--questions", "A0001",
            "--visible-start", "2026-12-26 14:00",
            "--visible-end", "2026-12-26 18:00",
            "--answer-start", "2026-12-26 17:00",
            "--answer-end", "2027-06-30 23:59:59")
        self.assertEqual(rc, 0, out)
        pay = out["create"]["payload"]
        self.assertEqual(pay["testCreatetime"], "2026-12-26 14:00:00")
        self.assertEqual(pay["testEndtime"], "2026-12-26 18:00:00")
        self.assertEqual(pay["testAnswerStartShowtime"], "2026-12-26 17:00:00")
        self.assertEqual(pay["testAnswerEndShowtime"], "2027-06-30 23:59:59")


class ApplyTest(CliBase):
    def test_apply_test_flow(self):
        rc, out = self.run_json(
            "apply", "--kind", "test", "--class-id", "1001",
            "--date", "2026-12-26", "--questions", "A0001,A0002")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["created"]["id"], 7001)
        self.assertEqual(out["questionsAdded"], 2)
        self.assertTrue(out["readback"]["ok"])
        self.assertEqual(out["readback"]["questionCount"], 2)
        creates = self.reqs("/teacher/addTest")
        self.assertEqual(len(creates), 1)
        self.assertEqual(creates[0]["body"]["testName"], "第17次课 课堂练习")
        adds = self.reqs("/teacher/addClassTestList")
        self.assertEqual(len(adds), 1)
        self.assertEqual(adds[0]["body"]["list"], [
            {"score": 100, "theListId": 7001, "questionId": 101, "quesTypeId": "5"},
            {"score": 100, "theListId": 7001, "questionId": 102, "quesTypeId": "5"},
        ])

    def test_apply_test_reference_flow(self):
        rc, out = self.run_json(
            "apply", "--kind", "test", "--class-id", "1001", "--date", "2026-12-26")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["created"]["id"], 7001)
        self.assertEqual(out["reference"]["id"], 5001)
        self.assertEqual(out["readback"]["questionCount"], 2)

    def test_apply_work_flow(self):
        rc, out = self.run_json(
            "apply", "--kind", "work", "--class-id", "1001",
            "--date", "2026-12-26", "--questions", "A0647")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["created"]["id"], 8001)
        self.assertEqual(out["readback"]["ok"], True)
        w = self.reqs("/workTeacher/updateWork")[0]["body"]
        self.assertEqual(w["workClassroom"], 1001)
        self.assertEqual(w["workName"], "第17次课 作业")
        a = self.reqs("/workTeacher/addTWorkTopic")[0]["body"]
        self.assertEqual(a["list"], [{"raceListId": 8001, "topicListId": 107,
                                      "score": 100, "quesTypeId": "5"}])

    def test_apply_add_failure_reports_resume(self):
        self.state.fail_add_topics = True
        rc, out = self.run_json(
            "apply", "--kind", "test", "--class-id", "1001",
            "--date", "2026-12-26", "--questions", "A0001")
        self.assertEqual(rc, 1)
        self.assertEqual(out["stage"], "add_questions")
        self.assertEqual(out["createdId"], 7001)
        self.assertIn("add-questions", out["error"])
        # 只建了一次，没重复创建
        self.assertEqual(len(self.reqs("/teacher/addTest")), 1)
        self.assertEqual(len(self.state.tests[1001]), 1)

    def test_apply_create_failure(self):
        self.state.fail_create = True
        rc, out = self.run_json(
            "apply", "--kind", "test", "--class-id", "1001",
            "--date", "2026-12-26", "--questions", "A0001")
        self.assertEqual(rc, 1)
        self.assertEqual(out.get("stage"), "create")
        self.assertEqual(self.reqs("/teacher/addClassTestList"), [])


class HolidayProgressCliTest(CliBase):
    """2026 秋算法六期：自然周第 17 次，实际因节假日只排 14 次。"""

    def prepare_state(self):
        add_holiday_fixture(self.state)

    def test_find_class_uses_recorded_progress(self):
        rc, out = self.run_json("find-class", "--date", "2026-12-26",
                                "--keyword", "算法六", "--time", "17:20")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["count"], 1)
        item = out["matches"][0]
        self.assertEqual(item["id"], 1101)
        self.assertEqual(item["lessonNo"], 14)
        self.assertEqual(item["progress"]["source"], "records")
        self.assertEqual(item["progress"]["nominalLessonNo"], 17)
        self.assertEqual(item["progress"]["declaredTotal"], 14)
        self.assertEqual(out["needs_review"], [])
        self.assertNotIn("classroomPassword", json.dumps(out, ensure_ascii=False))

    def test_unconfirmed_overflow_needs_review_and_blocks_blind_apply(self):
        ghost = dict(next(c for c in self.state.classes if c["id"] == 1101))
        ghost.update({"id": 1103,
                      "className": "(26秋)算法六 待核对班",
                      "classroomName": "(26秋)算法六 待核对班"})
        self.state.classes.append(ghost)
        rc, out = self.run_json("find-class", "--date", "2026-12-26",
                                "--keyword", "待核对班")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["count"], 0)
        self.assertEqual([x["id"] for x in out["needs_review"]], [1103])
        self.assertTrue(out["needs_review"][0]["progress"]["needsReview"])

        common = ("--kind", "test", "--class-id", "1103",
                  "--date", "2026-12-26", "--questions", "A0001")
        rc, plan = self.run_json("plan", *common)
        self.assertEqual(rc, 0, plan)
        self.assertIsNone(plan["progress"]["lessonNo"])
        self.assertTrue(plan["progress"]["needsReview"])
        self.assertTrue(any("课次待核对" in w for w in plan["warnings"]))

        rc, out = self.run_json("apply", *common)
        self.assertEqual(rc, 1, out)
        self.assertEqual(out["stage"], "progress_review")
        self.assertEqual(self.reqs("/teacher/addTest"), [])

        # 老师核对后显式给出名称及题目，允许写入。
        rc, out = self.run_json("apply", *common, "--name", "补测卷")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["created"]["id"], 7001)
        self.assertTrue(out["readback"]["ok"])

    def test_completed_class_is_not_matched_or_applied(self):
        rc, out = self.run_json("find-class", "--date", "2026-12-26",
                                "--keyword", "算法六", "--time", "13:30")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["count"], 0)
        self.assertNotIn("1102", [x["id"] for x in out["needs_review"]])

        args = ("--kind", "test", "--class-id", "1102", "--date", "2026-12-26",
                "--name", "加练卷", "--questions", "A0001")
        rc, plan = self.run_json("plan", *args)
        self.assertEqual(rc, 0, plan)
        self.assertEqual(plan["progress"]["source"], "completed")
        rc, out = self.run_json("apply", *args)
        self.assertEqual(rc, 1, out)
        self.assertEqual(out["stage"], "progress_review")
        self.assertEqual(self.reqs("/teacher/addTest"), [])

    def test_auto_reference_test_and_follow_reference_style(self):
        rc, out = self.run_json(
            "plan", "--kind", "test", "--class-id", "1101",
            "--date", "2026-12-26", "--follow-ref-style")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["progress"]["lessonNo"], 14)
        self.assertEqual(out["progress"]["source"], "records")
        self.assertEqual(out["name"], "14_期末")
        self.assertEqual(out["nameSource"], "reference")
        self.assertEqual(out["describe"], "1")
        pay = out["create"]["payload"]
        self.assertEqual((pay["testType"], pay["testDescribe"]), ("IOI", "1"))
        # 命名继承不改变 2 年时间窗规则。
        self.assertEqual((pay["testCreatetime"], pay["testEndtime"]),
                         ("2026-12-26 17:20:00", "2028-12-26 17:20:00"))
        self.assertEqual((pay["testAnswerStartShowtime"], pay["testAnswerEndShowtime"]),
                         ("2026-12-26 20:20:00", "2028-12-26 20:20:00"))
        self.assertEqual(out["reference"]["classId"], 1102)
        self.assertEqual(out["reference"]["id"], 5901)
        self.assertEqual(out["reference"]["sessionDate"], "2026-12-19")
        self.assertEqual([q["questionId"] for q in out["questions"]], [105, 106, 107])
        self.assertEqual(out["styleHint"]["reference"]["name"], "14_期末")
        self.assertEqual(out["styleHint"]["recentTarget"]["tests"][0], "13_树形DP2")
        self.assertTrue(any("课次校正" in w for w in out["warnings"]))
        self.assertEqual(out["existingSameName"], [])
        self.assertEqual(self.reqs("/teacher/addTest"), [])

    def test_auto_reference_work_and_follow_reference_style(self):
        rc, out = self.run_json(
            "plan", "--kind", "work", "--class-id", "1101",
            "--date", "2026-12-26", "--follow-ref-style")
        self.assertEqual(rc, 0, out)
        self.assertEqual((out["name"], out["describe"]), ("14_复习", "1"))
        pay = out["create"]["payload"]
        self.assertEqual((pay["workCreatetime"], pay["workEndtime"]),
                         ("2026-12-26 20:20:00", "2028-12-26 20:20:00"))
        self.assertEqual((pay["workAnswerStartShowtime"], pay["workAnswerEndShowtime"]),
                         ("2028-12-26 20:20:00", "2030-12-26 20:20:00"))
        self.assertEqual(out["reference"]["classId"], 1102)
        self.assertEqual(out["reference"]["id"], 6901)
        self.assertEqual([q["questionId"] for q in out["questions"]], [101, 103, 105, 107])

    def test_defaults_and_explicit_style_overrides(self):
        rc, out = self.run_json(
            "plan", "--kind", "test", "--class-id", "1101", "--date", "2026-12-26")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["name"], "第14次课 课堂练习")
        self.assertEqual(out["nameSource"], "default")
        self.assertEqual(out["create"]["payload"]["testType"], "OI")
        self.assertEqual(out["create"]["payload"]["testDescribe"], "第14次课 课堂练习")

        rc, out = self.run_json(
            "plan", "--kind", "test", "--class-id", "1101", "--date", "2026-12-26",
            "--follow-ref-style", "--name", "14_阶段测", "--describe", "自定义描述",
            "--test-type", "OI")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["nameSource"], "explicit")
        self.assertEqual((out["name"], out["describe"]), ("14_阶段测", "自定义描述"))
        self.assertEqual(out["create"]["payload"]["testType"], "OI")
        self.assertEqual(out["reference"]["id"], 5901)

    def test_follow_style_without_reference_is_rejected(self):
        rc, out = self.run_json(
            "plan", "--kind", "test", "--class-id", "1101", "--date", "2026-12-26",
            "--questions", "A0001", "--follow-ref-style")
        self.assertEqual(rc, 1, out)
        self.assertIn("--follow-ref-style 需要选中参考项", out["error"])

    def test_apply_inherits_style_and_blocks_duplicate_before_write(self):
        args = ("--kind", "test", "--class-id", "1101", "--date", "2026-12-26",
                "--follow-ref-style")
        rc, out = self.run_json("apply", *args)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["created"]["id"], 7001)
        self.assertEqual(out["created"]["name"], "14_期末")
        self.assertEqual(out["readback"]["questionCount"], 3)
        self.assertEqual(len(self.reqs("/teacher/addTest")), 1)
        self.assertEqual(self.state.test_details[7001]["testType"], "IOI")
        self.assertEqual(self.state.test_details[7001]["testDescribe"], "1")

        # 同名已有记录：第二次 apply 在 POST 前停止。
        rc, out = self.run_json("apply", *args)
        self.assertEqual(rc, 1, out)
        self.assertEqual(out["stage"], "duplicate_check")
        self.assertEqual(out["existing"][0]["id"], 7001)
        self.assertEqual(len(self.reqs("/teacher/addTest")), 1)

        # 老师明确允许同名重复时才继续创建。
        rc, out = self.run_json("apply", *args, "--allow-duplicate")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["created"]["id"], 7002)
        self.assertEqual(len(self.reqs("/teacher/addTest")), 2)


class SuggestionAndBothTest(CliBase):
    """口语条件找班、邻近日期建议、课堂练习+作业一次出方案/写入。"""

    def prepare_state(self):
        add_holiday_fixture(self.state)
        add_algorithm_seven_fixture(self.state)

    def test_find_class_natural_time_lesson_filter_and_completed(self):
        rc, out = self.run_json("find-class", "--date", "2027-01-02",
                                "--time", "上午", "--lesson", "14",
                                "--keyword", "算法")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["count"], 1)
        item = out["matches"][0]
        self.assertEqual(item["id"], 1110)
        self.assertEqual(item["lessonNo"], 14)
        self.assertEqual(out["lessonFilter"], 14)
        self.assertEqual(out["ambiguity"], [])

        rc, out = self.run_json("find-class", "--date", "2027-01-09",
                                "--keyword", "算法六", "--time", "下午")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["count"], 0)
        self.assertIn(1102, [x["id"] for x in out["completed"]])
        self.assertNotIn("secret", json.dumps(out, ensure_ascii=False))

    def test_find_class_suggests_near_date_course(self):
        rc, out = self.run_json("find-class", "--date", "2027-01-09",
                                "--time", "上午", "--lesson", "14",
                                "--keyword", "算法")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["count"], 0)
        self.assertTrue(out["suggestions"])
        hit = next(x for x in out["suggestions"] if x["id"] == 1110)
        self.assertEqual(hit["suggestDate"], "2027-01-02")
        self.assertEqual(hit["lessonNo"], 14)
        self.assertIn("邻近日期", hit["reason"])

    def test_plan_both_follow_reference_and_summary(self):
        common = ("--kind", "both", "--class-id", "1110",
                  "--date", "2027-01-02", "--time", "08:30-11:30",
                  "--follow-ref-style")
        rc, out = self.run_json("plan", *common)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["kind"], "both")
        self.assertEqual(out["date"], "2027-01-02")
        self.assertEqual([p["kind"] for p in out["plans"]], ["test", "work"])
        test_plan, work_plan = out["plans"]
        self.assertEqual(test_plan["name"], "14_期末")
        self.assertEqual(work_plan["name"], "14_复习")
        self.assertEqual(test_plan["describe"], "1")
        self.assertEqual(test_plan["create"]["payload"]["testType"], "IOI")
        self.assertEqual(test_plan["reference"]["classId"], 1111)
        self.assertEqual(work_plan["reference"]["classId"], 1111)
        self.assertTrue(test_plan["reference"]["candidatesConsidered"])
        self.assertIn("sameTimeSlot", test_plan["reference"])
        self.assertEqual([q["questionId"] for q in test_plan["questions"]], [201, 202])
        self.assertEqual([q["questionId"] for q in work_plan["questions"]], [203, 204])
        self.assertEqual((test_plan["visible"]["start"], test_plan["visible"]["end"]),
                         ("2027-01-02 08:30:00", "2029-01-02 08:30:00"))
        self.assertEqual((test_plan["answerVisible"]["start"],
                          test_plan["answerVisible"]["end"]),
                         ("2027-01-02 11:30:00", "2029-01-02 11:30:00"))
        self.assertEqual((work_plan["visible"]["start"], work_plan["visible"]["end"]),
                         ("2027-01-02 11:30:00", "2029-01-02 11:30:00"))
        self.assertEqual((work_plan["answerVisible"]["start"],
                          work_plan["answerVisible"]["end"]),
                         ("2029-01-02 11:30:00", "2031-01-02 11:30:00"))
        self.assertEqual(self.reqs("/teacher/addTest"), [])
        self.assertEqual(self.reqs("/workTeacher/updateWork"), [])

        rc, summary = self.run_json("plan", *common, "--summary")
        self.assertEqual(rc, 0, summary)
        self.assertEqual(summary["kind"], "both")
        for p in summary["plans"]:
            self.assertNotIn("create", p)
            self.assertNotIn("add", p)
            self.assertIn("questionCount", p)
            self.assertTrue(p["questionList"])

    def test_apply_both_flow_and_single_side_failure(self):
        common = ("--kind", "both", "--class-id", "1110",
                  "--date", "2027-01-02", "--time", "08:30-11:30",
                  "--follow-ref-style")
        rc, out = self.run_json("apply", *common)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["kind"], "both")
        self.assertEqual(out["results"]["test"]["created"]["id"], 7001)
        self.assertEqual(out["results"]["work"]["created"]["id"], 8001)
        self.assertTrue(out["results"]["test"]["readback"]["ok"])
        self.assertTrue(out["results"]["work"]["readback"]["ok"])
        self.assertEqual(len(self.reqs("/teacher/addTest")), 1)
        self.assertEqual(len(self.reqs("/workTeacher/updateWork")), 1)

        # 单边失败：班测成功，作业挂题失败；报告部分成功且不重复创建。
        self.state.fail_add_topics_kind = "work"
        rc, out = self.run_json("apply", *common, "--allow-duplicate")
        self.assertEqual(rc, 1, out)
        self.assertTrue(out["partial"])
        self.assertEqual(out["failedKind"], "work")
        self.assertEqual(out["stage"], "add_questions")
        self.assertEqual(out["createdId"], 8002)
        self.assertIn("test", out["results"])
        self.assertNotIn("work", out["results"])
        self.assertEqual(len(self.reqs("/workTeacher/updateWork")), 2)

    def test_plan_conflict_guidance(self):
        rc, out = self.run_json(
            "plan", "--kind", "test", "--class-id", "1110",
            "--date", "2027-01-02", "--questions", "A0001",
            "--lesson", "13", "--keyword", "算法六")
        self.assertEqual(rc, 0, out)
        types = [a["type"] for a in out["ambiguity"]]
        self.assertIn("lesson_mismatch", types)
        self.assertIn("class_name_mismatch", types)
        mismatch = next(a for a in out["ambiguity"] if a["type"] == "lesson_mismatch")
        self.assertEqual((mismatch["expected"], mismatch["actual"]), (13, 14))
        self.assertTrue(any("课次冲突" in w for w in out["warnings"]))
        self.assertTrue(any("班名冲突提示" in w for w in out["warnings"]))

    def test_reference_prefers_same_time_slot(self):
        ref2 = _class(1112, "(26秋)CSP-S组算法七期(教学服务)",
                      ["星期日"], "08:30-11:30", "2026-09-06")
        ref2["classroomNum"] = list(range(1, 15))
        self.state.classes.append(ref2)
        self.state.tests[1112] = [{
            "testid": 5903, "testName": "14_期末",
            "createTime": "2026-12-13 08:00:00",
            "endTime": "2028-01-01 08:00:00", "sum": 1, "crater": "测试老师",
        }]
        self.state.test_questions[5903] = [
            {"score": 100, "topicId": "T0999", "topicName": "同时间段题",
             "id": 205, "quesTypeId": 5},
        ]
        self.state.test_details[5903] = {
            "id": 5903, "testName": "14_期末", "testClassroom": 1112,
            "testType": "OI", "testDescribe": "2",
        }
        rc, out = self.run_json(
            "plan", "--kind", "test", "--class-id", "1110",
            "--date", "2027-01-02", "--time", "08:30-11:30")
        self.assertEqual(rc, 0, out)
        ref = out["reference"]
        self.assertEqual(ref["classId"], 1112)
        self.assertTrue(ref["sameTimeSlot"])
        self.assertIn("同一时间段", ref["reason"])
        self.assertGreaterEqual(len(ref["candidatesConsidered"]), 2)
        self.assertEqual([q["questionId"] for q in out["questions"]], [205])

    def test_plan_single_summary_json_omits_payloads(self):
        rc, out = self.run_json(
            "plan", "--kind", "test", "--class-id", "1110",
            "--date", "2027-01-02", "--questions", "A0001", "--summary")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("create", out)
        self.assertNotIn("add", out)
        self.assertEqual(out["questionCount"], 1)
        self.assertIn("A0001", out["questionList"][0])


class AddQuestionsAndListTest(CliBase):
    def test_add_questions_preview_then_apply(self):
        rc, out = self.run_json("add-questions", "--kind", "test", "--id", "5001",
                                "--questions", "A0647")
        self.assertEqual(rc, 0, out)
        self.assertTrue(out["preview"])
        self.assertEqual([q["questionId"] for q in out["questions"]], [107])
        self.assertEqual(self.reqs("/teacher/addClassTestList"), [])

        rc, out = self.run_json("add-questions", "--kind", "test", "--id", "5001",
                                "--questions", "A0647", "--apply")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["questionsAdded"], 1)
        self.assertEqual(out["readbackCount"], 3)
        a = self.reqs("/teacher/addClassTestList")[0]["body"]["list"]
        self.assertEqual(a, [{"score": 100, "theListId": 5001,
                              "questionId": 107, "quesTypeId": "5"}])

    def test_add_questions_skips_existing(self):
        rc, out = self.run_json("add-questions", "--kind", "test", "--id", "5001",
                                "--questions", "A0001", "--apply")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["questionsAdded"], 0)
        self.assertEqual(len(out["skippedExisting"]), 1)
        self.assertEqual(self.reqs("/teacher/addClassTestList"), [])

    def test_list(self):
        rc, out = self.run_json("list", "--kind", "test", "--class-id", "1002")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["items"][0]["id"], 5001)

    def test_add_questions_work(self):
        rc, out = self.run_json("add-questions", "--kind", "work", "--id", "6001",
                                "--questions", "A0655", "--apply")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["readbackCount"], 3)
        a = self.reqs("/workTeacher/addTWorkTopic")[0]["body"]["list"]
        self.assertEqual(a, [{"raceListId": 6001, "topicListId": 108,
                              "score": 100, "quesTypeId": "5"}])


if __name__ == "__main__":
    unittest.main(verbosity=2)


class LoginTest(unittest.TestCase):
    def test_login_writes_auth_file_and_whoami(self):
        srv = FakeAscServer().start()
        try:
            with tempfile.TemporaryDirectory() as td:
                auth_path = Path(td) / "auth.json"
                env = {k: v for k, v in os.environ.items() if not k.startswith("ASC_")}
                env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
                env.update({"ASC_BASE_URL": srv.base_url,
                            "ASC_AUTH_FILE": str(auth_path)})
                p = subprocess.run(
                    [sys.executable, str(SCRIPTS / "asc_api.py"), "login",
                     "--phone", "13800000000", "--password", "pw"],
                    env=env, capture_output=True, text=True, timeout=60)
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                out = json.loads(p.stdout)
                self.assertEqual(out["id"], 487)
                self.assertEqual(out["role"], "teacher")
                self.assertNotIn("test-satoken", p.stdout)
                self.assertTrue(auth_path.exists())
                if os.name != "nt":
                    # Windows 的 st_mode 不表示 POSIX 权限位，不作此断言。
                    self.assertEqual(auth_path.stat().st_mode & 0o777, 0o600)
                saved = json.loads(auth_path.read_text())
                self.assertEqual(saved["satoken"], "test-satoken")
                p2 = subprocess.run(
                    [sys.executable, str(SCRIPTS / "asc_api.py"), "whoami"],
                    env=env, capture_output=True, text=True, timeout=60)
                out2 = json.loads(p2.stdout)
                self.assertTrue(out2["ok"])
                self.assertEqual(out2["id"], 487)
                self.assertNotIn("test-satoken", p2.stdout)
        finally:
            srv.stop()
