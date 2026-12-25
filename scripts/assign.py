#!/usr/bin/env python3
"""asc-teacher-helper · 功能 1：布置班级课堂练习（班测）/ 家庭作业。

命令（默认只出方案，加 --apply 才真正写站点）：

  find-class   按日期 + 时间段找候选班级
  plan         生成布置方案（班级、名称、可见时间、题目、参考来源）
  apply        执行方案：建班测/作业 → 挂题 → 回读核验
  add-questions 给已有的班测/作业补题（--apply 才写）
  list         看某班已有的班测 / 作业

接口依据：references/endpoints.md（爱思创接口文档）+
          references/class-test-work-write-api.md（写接口静态逆向补充）。
所有写接口来自前端 bundle 静态逆向（2026-12-25），首次使用请先小范围验证。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from asc_api import (  # noqa: E402
    AscAuthError,
    AscClient,
    AscError,
    interactive_login,
    needs_first_login,
)
import schedule as sch  # noqa: E402

KIND_ALIASES = {
    "test": "test", "班测": "test", "课堂练习": "test", "测试": "test",
    "work": "work", "作业": "work", "家庭作业": "work",
}
QUES_TYPE_PROGRAMMING = "5"   # 5=编程题 1=单选 2=判断 6=试卷 7=课后练习
DEFAULT_VISIBLE_YEARS = 2
DEFAULT_ANSWER_VISIBLE_YEARS = 2


class CliError(RuntimeError):
    def __init__(self, message: str, **extra):
        super().__init__(message)
        self.payload = {"ok": False, "error": message, **extra}


# ---------- 小工具 ----------

def norm_kind(value: str) -> str:
    k = KIND_ALIASES.get(str(value or "").strip().lower())
    if k is None:
        k = KIND_ALIASES.get(str(value or "").strip())
    if k is None:
        raise CliError(f"未知类型：{value}（可用：test/班测/课堂练习 或 work/作业）")
    return k


def emit(obj: dict, as_json: bool, lines: list[str] | None = None) -> None:
    if as_json:
        print(json.dumps(obj, ensure_ascii=False, indent=2))
    else:
        for ln in (lines if lines is not None else []):
            print(ln)


def _is_delete(rec: dict) -> bool:
    return rec.get("isDelete") in (1, True, "1")


def class_brief(rec: dict, d: date | None = None) -> dict:
    """只输出安全字段（绝不带 classroomPassword / classroomBulletin 等）。"""
    out = {
        "id": rec.get("id"),
        "name": sch.class_name(rec),
        "weeks": sch.weeks_text(rec),
        "haveTime": sch.schedule_text(rec),
        "startTime": rec.get("startTime"),
        "endTime": rec.get("endTime"),
    }
    if d is not None:
        out["lessonNo"] = sch.lesson_number(rec, d)
    return out


def _get_class_by_id(client: AscClient, class_id: int) -> dict:
    # 1) search 直接查（实测 search 同时命中班级 id 与班名）
    try:
        d = client.get_classes(page=1, page_size=10, search=str(class_id))
        for r in d.get("records") or []:
            if str(r.get("id")) == str(class_id):
                return r
    except AscError:
        pass
    # 2) 翻全量兜底
    for r in client.all_classes():
        if str(r.get("id")) == str(class_id):
            return r
    raise CliError(f"找不到班级 id={class_id}")


def _load_classes(client: AscClient, keyword: str = "") -> list[dict]:
    if keyword:
        recs = client.all_classes(search=keyword)
        if recs:
            return recs
    return client.all_classes()


def _split_tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[,，、;；\s]+", str(text or "").strip()) if t]


def _parse_dt_arg(text: str) -> str:
    return sch.parse_datetime_arg(text).strftime("%Y-%m-%d %H:%M:%S")


# ---------- find-class ----------

def cmd_find_class(args) -> int:
    try:
        d = sch.parse_user_date(args.date)
    except ValueError as e:
        raise CliError(str(e))
    spec = sch.parse_time_spec(args.time) if args.time else None
    client = AscClient()
    recs = _load_classes(client, args.keyword or "")
    matches = sch.match_classes(recs, d, spec, args.keyword or "")
    matches.sort(key=lambda r: (r.get("startTime") or "", r.get("id") or 0), reverse=True)
    all_items = [class_brief(r, d) for r in matches]
    limit = max(1, int(getattr(args, "limit", 40) or 40))
    items = all_items[:limit]
    extra = []
    if not all_items:
        # 同一天（星期）但时间段不符的候选，帮用户判断是不是没说对时间
        for r in recs:
            ok, _ = sch.match_class(r, d, None, args.keyword or "")
            if ok:
                extra.append(class_brief(r, d))
    obj = {
        "ok": True,
        "date": d.isoformat(),
        "weekday": sch.weekday_cn(d),
        "time": args.time or "",
        "count": len(all_items),
        "truncated": len(all_items) > len(items),
        "matches": items,
        "other_same_day": extra[:20] if not all_items else [],
    }
    lines = [f"日期 {d.isoformat()}（{sch.weekday_cn(d)}）"
             + (f"  时间 {args.time}" if args.time else "")]
    if items:
        lines.append(f"找到 {len(items)} 个候选班级：")
        for it in items:
            lines.append(
                f"- id={it['id']} | {it['name']} | {it['weeks']} {it['haveTime']} | "
                f"开班 {it['startTime'] or '—'} | 第{it['lessonNo']}次课"
                if it.get("lessonNo") else
                f"- id={it['id']} | {it['name']} | {it['weeks']} {it['haveTime']} | "
                f"开班 {it['startTime'] or '—'}")
    else:
        lines.append("没有匹配的班级（日期+时间段）。")
        if extra:
            lines.append("同一天（未按时间过滤）的班级：")
            for it in extra[:20]:
                lines.append(f"- id={it['id']} | {it['name']} | {it['haveTime']}")
    emit(obj, args.json, lines)
    return 0


# ---------- 题目解析 ----------

def _q_item(rec: dict, score: int, ques_type: str, source: str) -> dict:
    return {
        "questionId": int(rec.get("id")),
        "quesTypeId": str(ques_type),
        "displayId": str(rec.get("displayId") or ""),
        "title": str(rec.get("title") or ""),
        "score": int(score),
        "source": source,
    }


def resolve_specified_questions(client: AscClient, tokens: list[str],
                                score: int, ques_type: str = QUES_TYPE_PROGRAMMING) -> list[dict]:
    """按题号 / 题名查题库 → 标准题目项。查不到或歧义都明确报错，不猜。"""
    out: list[dict] = []
    seen: set[int] = set()
    for tok in tokens:
        tok = tok.strip().replace("：", ":")
        if not tok:
            continue
        if tok.lower().startswith("id:"):
            try:
                qid = int(tok.split(":", 1)[1])
            except ValueError:
                raise CliError(f"题目 id 写法应是 id:12345，收到 {tok!r}")
            item = {"questionId": qid, "quesTypeId": str(ques_type),
                    "displayId": "", "title": f"#{qid}", "score": int(score),
                    "source": "specified:id"}
        else:
            data = client.question_page(title=tok, page=1, page_size=20)
            recs = data.get("records") or data.get("list") or []
            exact = [r for r in recs if str(r.get("displayId") or "").lower() == tok.lower()]
            if not exact:
                exact = [r for r in recs if str(r.get("title") or "").strip() == tok]
            if len(exact) == 1:
                chosen = exact[0]
            elif len(exact) > 1:
                cands = [{"id": r.get("id"), "displayId": r.get("displayId"),
                          "title": r.get("title")} for r in exact[:10]]
                raise CliError(f"题号/题名 {tok!r} 命中多条题库记录，请改用 id:<题库内部id> 指定",
                               candidates=cands)
            elif len(recs) == 1:
                chosen = recs[0]
            elif not recs:
                raise CliError(f"题库里找不到题目：{tok}（可用题号如 A0647 或题名；也可用 id:题库内部id）")
            else:
                cands = [{"id": r.get("id"), "displayId": r.get("displayId"),
                          "title": r.get("title")} for r in recs[:10]]
                raise CliError(f"题目 {tok!r} 命中 {len(recs)} 条，无法确定是哪一道；请改传精确题号/题名或 id:<题库内部id>",
                               candidates=cands)
            item = _q_item(chosen, score, ques_type, "specified")
        if item["questionId"] in seen:
            continue
        seen.add(item["questionId"])
        out.append(item)
    if not out:
        raise CliError("没有解析出任何题目")
    return out


def _questions_from_record_items(items: list, score: int, source: str) -> list[dict]:
    out: list[dict] = []
    seen: set[int] = set()
    for it in items or []:
        if not isinstance(it, dict):
            continue
        qid = it.get("id") or it.get("questionId") or it.get("tkId")
        if qid in (None, ""):
            continue
        try:
            qid = int(qid)
        except (TypeError, ValueError):
            continue
        if qid in seen:
            continue
        seen.add(qid)
        out.append({
            "questionId": qid,
            "quesTypeId": str(it.get("quesTypeId") or it.get("quesType") or "5"),
            "displayId": str(it.get("topicId") or it.get("displayId") or ""),
            "title": str(it.get("topicName") or it.get("title") or ""),
            "score": int(score),
            "source": source,
        })
    return out


def read_questions_from_existing(client: AscClient, kind: str, ref_id: int,
                                 score: int) -> list[dict]:
    """读一个已有班测/作业的题目（教师侧回显接口；失败退回学生侧 getTestList/getWorkList）。"""
    src = f"reference:{kind}:{ref_id}"
    if kind == "test":
        items = client.get_test_questions(ref_id)
    else:
        items = client.get_work_questions(ref_id)
    out = _questions_from_record_items(items, score, src)
    if out:
        return out
    # 降级：/student/getTestList 或 /student/getWorkList（需教师自己的 userId）
    try:
        if kind == "test":
            raw = client.get_test_list(client.user_id, ref_id) or []
        else:
            raw = client.get_work_list(client.user_id, ref_id) or []
    except AscError:
        raw = []
    return _questions_from_record_items(raw, score, src + ":student-view")


def _item_name(it: dict) -> str:
    return str(it.get("testName") or it.get("workName") or "")


def _item_date(it: dict) -> str:
    return str(it.get("createTime") or "")[:10]


def _pick_reference_item(items: list[dict], sess: date, tno: int | None,
                         target: date) -> dict | None:
    """从候选班已有的班测/作业里挑“对应那一次”的一份。"""
    if not items:
        return None
    same_day = [it for it in items if _item_date(it) == sess.isoformat()]
    if same_day:
        if tno:
            exact = [it for it in same_day if sch.lesson_no_from_name(_item_name(it)) == tno]
            if exact:
                return sorted(exact, key=_item_date)[-1]
        return sorted(same_day, key=_item_date)[-1]
    if tno:
        by_no = [it for it in items if sch.lesson_no_from_name(_item_name(it)) == tno]
        if by_no:
            return sorted(by_no, key=_item_date)[-1]
    before = [it for it in items
              if _item_date(it) and _item_date(it) < target.isoformat()]
    if before:
        return sorted(before, key=_item_date)[-1]
    return None


def find_reference_questions(client: AscClient, target: dict, d: date, kind: str,
                             lesson_no: int | None, args) -> tuple[dict | None, list[dict]]:
    """从「已经上过的同课程班级」里找对应的班测/作业，复制其题目。"""
    score = int(args.score)
    if kind == "test" and args.ref_work_id:
        raise CliError("--kind test 时不能传 --ref-work-id；请用 --ref-test-id")
    if kind == "work" and args.ref_test_id:
        raise CliError("--kind work 时不能传 --ref-test-id；请用 --ref-work-id")
    if args.ref_test_id or args.ref_work_id:
        rid = int(args.ref_test_id or args.ref_work_id)
        qs = read_questions_from_existing(client, kind, rid, score)
        if not qs:
            raise CliError(f"参考 {'班测' if kind == 'test' else '作业'} id={rid} 里没有读到题目")
        ref = {"kind": kind, "id": rid, "reason": "用户指定 --ref-test-id/--ref-work-id"}
        return ref, qs

    if args.ref_class_id:
        candidates = [_get_class_by_id(client, int(args.ref_class_id))]
    else:
        candidates = []
        terms = []
        for t in (sch.course_key(sch.class_name(target)), sch.class_name(target)):
            if t and t not in terms:
                terms.append(t)
        for term in terms:
            recs = client.all_classes(search=term)
            candidates = [r for r in recs
                          if sch.same_course(r, target)
                          and str(r.get("id")) != str(target.get("id"))
                          and not _is_delete(r)]
            if candidates:
                break
        if not candidates:
            recs = client.all_classes()
            candidates = [r for r in recs
                          if sch.same_course(r, target)
                          and str(r.get("id")) != str(target.get("id"))
                          and not _is_delete(r)]

    tno = lesson_no
    ranked = []
    for c in candidates:
        sess = sch.nth_session_date(c, tno) if tno else None
        if sess is None:
            prior = [x for x in sch.session_dates(c, until=d) if x < d]
            sess = prior[-1] if prior else None
        if sess is None or sess >= d:
            continue  # 还没上到这一课
        try:
            items = (client.all_tests(c["id"]) if kind == "test"
                     else client.all_works(c["id"]))
        except AscError:
            continue
        pick = _pick_reference_item(items, sess, tno, d)
        if not pick:
            continue
        ranked.append(((d - sess).days, c, sess, pick))

    ranked.sort(key=lambda x: (x[0], str(x[1].get("id"))))
    for days, c, sess, pick in ranked:
        rid = pick.get("testid") or pick.get("workid") or pick.get("id")
        if rid in (None, ""):
            continue
        qs = read_questions_from_existing(client, kind, int(rid), score)
        if not qs:
            continue
        what = "班测" if kind == "test" else "作业"
        if tno:
            reason = f"同课程 {sch.class_name(c)} 的第 {tno} 次课在 {sess.isoformat()} 已上过，取其{what}《{_item_name(pick)}》"
        else:
            reason = f"同课程 {sch.class_name(c)} 最近一次（{sess.isoformat()}）{what}《{_item_name(pick)}》"
        ref = {
            "kind": kind,
            "classId": c.get("id"),
            "className": sch.class_name(c),
            "sessionDate": sess.isoformat(),
            "id": int(rid),
            "name": _item_name(pick),
            "reason": reason,
        }
        return ref, qs

    raise CliError(
        "没有用 --questions 指定题目，也没找到可参考的同课程班级（已上过同一课次且其班测/作业有题目）。"
        "请用 --questions 指定题号，或显式传 --ref-class-id / --ref-test-id（--ref-work-id）。"
    )


# ---------- plan ----------

def _resolve_target_class(client: AscClient, args, d: date) -> tuple[dict, list[str]]:
    warnings: list[str] = []
    if args.class_id:
        rec = _get_class_by_id(client, int(args.class_id))
    else:
        spec = sch.parse_time_spec(args.time) if args.time else None
        recs = _load_classes(client, args.keyword or "")
        matches = sch.match_classes(recs, d, spec, args.keyword or "")
        if len(matches) == 1:
            rec = matches[0]
        elif not matches:
            cands = [class_brief(r, d) for r in recs
                     if sch.match_class(r, d, None, args.keyword or "")[0]][:12]
            raise CliError(
                f"{d.isoformat()}（{sch.weekday_cn(d)}）{' ' + args.time if args.time else ''} 没有匹配到班级；"
                "请用 find-class 查看候选，或用 --class-id 指定" +
                ("（同日候选见 candidates）" if cands else ""),
                candidates=cands)
        else:
            raise CliError(
                f"有 {len(matches)} 个候选班级，请用 --class-id 指定一个",
                candidates=[class_brief(r, d) for r in matches])

    # 日期与课表的软校验（不阻断，只提醒）
    wd = sch.parse_weekdays(rec.get("weeks"))
    if wd and d.weekday() not in wd:
        warnings.append(f"注意：{d.isoformat()} 是{sch.weekday_cn(d)}，不在该班上课星期（{sch.weeks_text(rec)}）内")
    start = sch.parse_date_loose(rec.get("startTime"))
    if start and d < start:
        warnings.append(f"注意：{d.isoformat()} 早于开班日期 {start.isoformat()}")
    end = sch.parse_date_loose(rec.get("endTime"))
    if end and d > end:
        warnings.append(f"注意：{d.isoformat()} 晚于结班日期 {end.isoformat()}")
    return rec, warnings


def _choose_segment(rec: dict, d: date, time_arg: str | None) -> tuple[int, int]:
    segs = sch.parse_time_segments(rec.get("haveTime"))
    spec = sch.parse_time_spec(time_arg) if time_arg else None
    if spec and segs:
        for s, e in segs:
            if sch.time_matches([(s, e)], spec):
                return s, e
        raise CliError(
            f"--time {time_arg} 与班级上课时间（{sch.schedule_text(rec)}）对不上，请核对")
    if segs:
        return segs[0]
    if spec and spec["segments"]:
        s, e = spec["segments"][0]
        if e is not None:
            return s, e
    raise CliError("这个班没有填上课时间段（haveTime），请用 --time 指定，如 --time 13:30-16:30")


def build_plan(client: AscClient, args) -> dict:
    kind = norm_kind(args.kind)
    d = sch.parse_user_date(args.date) if args.date else date.today()
    rec, warnings = _resolve_target_class(client, args, d)
    cid = int(rec.get("id"))
    cs, ce = _choose_segment(rec, d, args.time)
    class_start = sch.dt_str(d, cs)
    class_end = sch.dt_str(d, ce)
    lesson_no = sch.lesson_number(rec, d)

    # 名称 / 描述默认值（站点规则：测试名 3~20 字，作业名 1~20 字）
    if kind == "test":
        default_name = (f"第{lesson_no}次课 课堂练习" if lesson_no
                        else f"课堂练习{d:%m%d}")
    else:
        default_name = (f"第{lesson_no}次课 作业" if lesson_no
                        else f"作业{d:%m%d}")
    name = str(args.name or default_name).strip()
    lo, hi = (3, 20) if kind == "test" else (1, 20)
    if not (lo <= len(name) <= hi):
        raise CliError(f"名称长度 {len(name)} 不在站点要求的 {lo}~{hi} 字内：{name!r}；请用 --name 换一个")
    describe = args.describe if args.describe is not None else name

    # 时间窗默认值（全部可在命令行覆盖）
    if kind == "test":
        v_start = _parse_dt_arg(args.visible_start) if args.visible_start else class_start
        v_end = (_parse_dt_arg(args.visible_end) if args.visible_end
                 else sch.add_years_at(v_start, DEFAULT_VISIBLE_YEARS))
        a_start = _parse_dt_arg(args.answer_start) if args.answer_start else class_end
        a_end = (_parse_dt_arg(args.answer_end) if args.answer_end
                 else sch.add_years_at(a_start, DEFAULT_ANSWER_VISIBLE_YEARS))
        payload = {
            "testClassroom": cid, "id": 0, "testName": name,
            "testType": args.test_type,
            "testCreatetime": v_start, "testEndtime": v_end,
            "testAnswerStartShowtime": a_start, "testAnswerEndShowtime": a_end,
            "testDescribe": describe,
        }
        create_ep = "POST /teacher/addTest"
        add_ep = "POST /teacher/addClassTestList"
    else:
        v_start = _parse_dt_arg(args.visible_start) if args.visible_start else class_end
        v_end = (_parse_dt_arg(args.visible_end) if args.visible_end
                 else sch.add_years_at(v_start, DEFAULT_VISIBLE_YEARS))
        a_start = _parse_dt_arg(args.answer_start) if args.answer_start else v_end
        a_end = (_parse_dt_arg(args.answer_end) if args.answer_end
                 else sch.add_years_at(a_start, DEFAULT_ANSWER_VISIBLE_YEARS))
        payload = {
            "workClassroom": cid, "id": 0, "workName": name,
            "workCreatetime": v_start, "workEndtime": v_end,
            "workAnswerStartShowtime": a_start, "workAnswerEndShowtime": a_end,
            "workDescribe": describe,
        }
        create_ep = "POST /workTeacher/updateWork"
        add_ep = "POST /workTeacher/addTWorkTopic"

    for label, a, b in (("可见时间", v_start, v_end), ("答案可见时间", a_start, a_end)):
        if a >= b:
            raise CliError(f"{label}的起点不早于终点：{a} → {b}")

    # 题目
    tokens = _split_tokens(args.questions) if args.questions else []
    ref = None
    if tokens:
        questions = resolve_specified_questions(client, tokens, int(args.score), args.ques_type)
    else:
        ref, questions = find_reference_questions(client, rec, d, kind, lesson_no, args)

    add_tpl = []
    for q in questions:
        if kind == "test":
            add_tpl.append({"score": q["score"], "theListId": "<createdId>",
                            "questionId": q["questionId"], "quesTypeId": q["quesTypeId"]})
        else:
            add_tpl.append({"raceListId": "<createdId>", "topicListId": q["questionId"],
                            "score": q["score"], "quesTypeId": q["quesTypeId"]})

    return {
        "ok": True,
        "preview": True,
        "kind": kind,
        "kindLabel": "课堂练习（班测）" if kind == "test" else "家庭作业",
        "date": d.isoformat(),
        "weekday": sch.weekday_cn(d),
        "class": class_brief(rec, d),
        "name": name,
        "describe": describe,
        "schedule": {"start": class_start, "end": class_end},
        "visible": {"start": v_start, "end": v_end},
        "answerVisible": {"start": a_start, "end": a_end},
        "create": {"endpoint": create_ep, "payload": payload},
        "questions": questions,
        "add": {"endpoint": add_ep, "payloadTemplate": {"list": add_tpl}},
        "reference": ref,
        "warnings": warnings,
    }


def format_plan(plan: dict) -> list[str]:
    lines = [
        f"【方案】布置{plan['kindLabel']}（仅预览，未写站点）",
        f"班级：id={plan['class']['id']} {plan['class']['name']}",
        f"日期：{plan['date']}（{plan['weekday']}）"
        + (f" · 第{plan['class']['lessonNo']}次课" if plan['class'].get('lessonNo') else ""),
        f"名称：{plan['name']}",
        f"可见时间：{plan['visible']['start']} → {plan['visible']['end']}",
        f"答案可见：{plan['answerVisible']['start']} → {plan['answerVisible']['end']}",
        f"题目（{len(plan['questions'])} 道，每题 {plan['questions'][0]['score']} 分）："
        if plan['questions'] else "题目：0 道",
    ]
    for i, q in enumerate(plan["questions"], 1):
        lines.append(f"  {i}. {q.get('displayId') or '—'} {q.get('title') or ''}（题库 id={q['questionId']}）")
    if plan.get("reference"):
        lines.append(f"参考来源：{plan['reference'].get('reason')}")
    for w in plan.get("warnings") or []:
        lines.append(f"提醒：{w}")
    lines.append(f"落库接口：{plan['create']['endpoint']} → {plan['add']['endpoint']}")
    lines.append("确认无误后：同参数加 --apply 执行；改参数重新出方案。")
    return lines


# ---------- apply ----------

def _extract_id(data, keys: tuple[str, ...]):
    if isinstance(data, dict):
        for k in keys:
            v = data.get(k)
            if v not in (None, ""):
                try:
                    return int(v)
                except (TypeError, ValueError):
                    return v
    if isinstance(data, (int, float)):
        return int(data)
    if isinstance(data, str):
        s = data.strip()
        if s.isdigit():
            return int(s)
    return None


def _lookup_new_id(client: AscClient, kind: str, class_id: int, name: str) -> int | None:
    try:
        items = (client.all_tests(class_id) if kind == "test"
                 else client.all_works(class_id))
    except AscError:
        return None
    hits = []
    for it in items:
        nm = it.get("testName") if kind == "test" else it.get("workName")
        rid = it.get("testid") if kind == "test" else it.get("workid")
        if str(nm or "").strip() == name and rid is not None:
            hits.append(int(rid))
    return max(hits) if hits else None


def execute_plan(client: AscClient, plan: dict) -> dict:
    kind = plan["kind"]
    payload = dict(plan["create"]["payload"])
    try:
        if kind == "test":
            data = client.add_test(payload)
            new_id = _extract_id(data, ("testId", "id"))
        else:
            data = client.update_work(payload)
            new_id = _extract_id(data, ("workId", "id"))
    except AscError as e:
        raise CliError(f"创建{'班测' if kind == 'test' else '作业'}失败：{e}",
                       stage="create", payload=payload)

    if not new_id:
        new_id = _lookup_new_id(client, kind, int(plan["class"]["id"]), plan["name"])
    if not new_id:
        raise CliError("创建接口已返回成功，但响应里没有 id，列表中也找不到；请到站点核对后再决定是否重试",
                       stage="create", response=str(data)[:300])

    qs = plan["questions"]
    try:
        if kind == "test":
            items = [{"score": q["score"], "theListId": int(new_id),
                      "questionId": q["questionId"], "quesTypeId": q["quesTypeId"]}
                     for q in qs]
            client.add_class_test_list(items)
        else:
            items = [{"raceListId": int(new_id), "topicListId": q["questionId"],
                      "score": q["score"], "quesTypeId": q["quesTypeId"]}
                     for q in qs]
            client.add_work_topics(items)
    except AscError as e:
        resume_cmds = " ".join((q.get("displayId") or f"id:{q['questionId']}") for q in qs)
        raise CliError(
            f"已创建（id={new_id}），但挂题失败：{e}。不要重复创建；"
            f"可用 add-questions 续跑：add-questions --kind {kind} --id {new_id} --questions \"{resume_cmds}\" --apply",
            stage="add_questions", createdId=int(new_id))

    # 回读核验
    readback = {"ok": False}
    try:
        if kind == "test":
            detail = client.get_test_detail_by_id(int(new_id)) or {}
            got = client.get_test_questions(int(new_id)) or []
        else:
            detail = client.get_work_detail(int(new_id)) or {}
            got = client.get_work_questions(int(new_id)) or []
        got_ids = [it.get("id") for it in got if isinstance(it, dict)]
        want_ids = [q["questionId"] for q in qs]
        missing = [x for x in want_ids if x not in got_ids]
        readback = {
            "ok": len(got) >= len(qs) and not missing,
            "detailFound": bool(detail),
            "name": detail.get("testName") if kind == "test" else detail.get("workName"),
            "questionCount": len(got),
            "expectedCount": len(qs),
            "missingQuestionIds": missing,
        }
    except AscError as e:
        readback = {"ok": False, "error": str(e)}

    return {
        "ok": True,
        "kind": kind,
        "created": {"id": int(new_id), "name": plan["name"],
                    "kindLabel": plan["kindLabel"]},
        "questionsAdded": len(qs),
        "readback": readback,
        "reference": plan.get("reference"),
        "warnings": plan.get("warnings") or [],
    }


def format_apply_result(res: dict) -> list[str]:
    label = res["created"]["kindLabel"]
    lines = [f"已创建{label} #{res['created']['id']}：{res['created']['name']}",
             f"已挂题 {res['questionsAdded']} 道"]
    rb = res.get("readback") or {}
    if rb.get("ok"):
        lines.append(f"回读：{rb.get('questionCount')} 道（与预期一致）")
    elif rb.get("error"):
        lines.append(f"回读失败（不影响已创建）：{rb['error']}")
    else:
        lines.append(f"回读：{rb.get('questionCount')}/{rb.get('expectedCount')} 道，"
                     f"缺 {rb.get('missingQuestionIds')}")
    for w in res.get("warnings") or []:
        lines.append(f"提醒：{w}")
    return lines


# ---------- add-questions / list ----------

def cmd_add_questions(args) -> int:
    kind = norm_kind(args.kind)
    client = AscClient()
    tokens = _split_tokens(args.questions)
    qs = resolve_specified_questions(client, tokens, int(args.score), args.ques_type)
    # 查重：已有题目不重复挂
    try:
        existing = (client.get_test_questions(int(args.id)) if kind == "test"
                    else client.get_work_questions(int(args.id)))
    except AscError:
        existing = []
    have = {int(it.get("id")) for it in existing or [] if isinstance(it, dict) and it.get("id") is not None}
    todo = [q for q in qs if q["questionId"] not in have]
    skipped = [q for q in qs if q["questionId"] in have]
    if kind == "test":
        items = [{"score": q["score"], "theListId": int(args.id),
                  "questionId": q["questionId"], "quesTypeId": q["quesTypeId"]} for q in todo]
    else:
        items = [{"raceListId": int(args.id), "topicListId": q["questionId"],
                  "score": q["score"], "quesTypeId": q["quesTypeId"]} for q in todo]

    if not args.apply:
        obj = {"ok": True, "preview": True, "kind": kind, "id": int(args.id),
               "questions": todo, "skippedExisting": skipped,
               "add": {"payload": {"list": items}}}
        lines = [f"【方案】给{'班测' if kind == 'test' else '作业'} #{args.id} 加 {len(todo)} 道题（仅预览）"]
        for q in todo:
            lines.append(f"- {q.get('displayId')} {q.get('title')}（id={q['questionId']}）")
        if skipped:
            lines.append(f"已存在、跳过：{', '.join(q.get('displayId') or str(q['questionId']) for q in skipped)}")
        lines.append("确认后：同参数加 --apply 执行")
        emit(obj, args.json, lines)
        return 0
    if not todo:
        emit({"ok": True, "kind": kind, "id": int(args.id), "questionsAdded": 0,
              "skippedExisting": skipped, "note": "这些题已经在该班测/作业里，无需重复添加"},
             args.json, ["这些题已经在该班测/作业里，无需重复添加"])
        return 0
    try:
        if kind == "test":
            client.add_class_test_list(items)
        else:
            client.add_work_topics(items)
    except AscError as e:
        raise CliError(f"挂题失败：{e}", stage="add_questions")
    try:
        got = (client.get_test_questions(int(args.id)) if kind == "test"
               else client.get_work_questions(int(args.id))) or []
        count = len(got)
    except AscError as e:
        count = None
    obj = {"ok": True, "kind": kind, "id": int(args.id), "questionsAdded": len(todo),
           "skippedExisting": skipped, "readbackCount": count}
    lines = [f"已给{'班测' if kind == 'test' else '作业'} #{args.id} 加题 {len(todo)} 道"
             + (f"；回读共 {count} 道" if count is not None else "")]
    if skipped:
        lines.append(f"已存在、跳过：{', '.join(q.get('displayId') or str(q['questionId']) for q in skipped)}")
    emit(obj, args.json, lines)
    return 0


def cmd_list(args) -> int:
    kind = norm_kind(args.kind)
    client = AscClient()
    if kind == "test":
        items = client.all_tests(int(args.class_id))
        rows = [{"id": it.get("testid"), "name": it.get("testName"),
                 "createTime": it.get("createTime"), "endTime": it.get("endTime"),
                 "sum": it.get("sum")} for it in items]
    else:
        items = client.all_works(int(args.class_id))
        rows = [{"id": it.get("workid"), "name": it.get("workName"),
                 "createTime": it.get("createTime"), "endTime": it.get("endTime"),
                 "sum": it.get("sum")} for it in items]
    obj = {"ok": True, "kind": kind, "classId": int(args.class_id),
           "count": len(rows), "items": rows}
    label = "班测（课堂练习与测试）" if kind == "test" else "家庭作业"
    lines = [f"班级 {args.class_id} 的{label}：{len(rows)} 个"]
    for it in rows:
        lines.append(f"- id={it['id']} | {it['name']} | 创建 {it['createTime'] or '—'} | "
                     f"截止 {it['endTime'] or '—'} | 题目 {it['sum']}")
    emit(obj, args.json, lines)
    return 0


# ---------- argparse ----------

def add_kind(p):
    p.add_argument("--kind", required=True,
                   help="test/班测/课堂练习/测试 或 work/作业/家庭作业")


def add_assign_args(p):
    add_kind(p)
    p.add_argument("--class-id", type=int, default=None)
    p.add_argument("--date", default=None, help="YYYY-MM-DD / 今天 / 明天 / 后天 / 12月27日")
    p.add_argument("--time", default=None, help="上课时间段，如 13:30-16:30 或只写 13:30")
    p.add_argument("--keyword", default=None, help="班名关键词（匹配班级名）")
    p.add_argument("--name", default=None, help="班测/作业名称")
    p.add_argument("--describe", default=None, help="题单描述（默认同名称）")
    p.add_argument("--questions", default=None,
                   help="指定题目：题号/题名/ id:题库内部id，逗号分隔；不给则自动参考同课程已上过的班")
    p.add_argument("--auto-ref", action="store_true",
                   help="未指定题目时自动参考同课程已上过的班（默认行为）")
    p.add_argument("--ref-class-id", type=int, default=None)
    p.add_argument("--ref-test-id", type=int, default=None)
    p.add_argument("--ref-work-id", type=int, default=None)
    p.add_argument("--score", type=int, default=100)
    p.add_argument("--ques-type", default=QUES_TYPE_PROGRAMMING,
                   help="指定题目的题型 id（默认 5=编程题；1=单选 2=判断 6=试卷 7=课后练习）")
    p.add_argument("--test-type", default="OI", choices=["OI", "ACM", "IOI"],
                   help="班测类型（默认 OI；仅在 --kind test 时用）")
    p.add_argument("--visible-start", default=None, help="可见开始，YYYY-MM-DD HH:MM[:SS]")
    p.add_argument("--visible-end", default=None)
    p.add_argument("--answer-start", default=None)
    p.add_argument("--answer-end", default=None)
    p.add_argument("--json", action="store_true")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="爱思创 · 布置班级课堂练习 / 家庭作业")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("find-class", help="按日期+时间段找班级")
    p.add_argument("--date", required=True)
    p.add_argument("--time", default=None)
    p.add_argument("--keyword", default=None)
    p.add_argument("--limit", type=int, default=40)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_find_class)

    p = sub.add_parser("plan", help="只生成方案（不写站点）")
    add_assign_args(p)
    p.add_argument("--apply", action="store_true", help=argparse.SUPPRESS)
    p.set_defaults(func=cmd_plan_or_apply)

    p = sub.add_parser("apply", help="执行方案（写站点）")
    add_assign_args(p)
    p.add_argument("--apply", action="store_true", default=True, help=argparse.SUPPRESS)
    p.set_defaults(func=cmd_plan_or_apply)

    p = sub.add_parser("add-questions", help="给已有班测/作业补题")
    add_kind(p)
    p.add_argument("--id", type=int, required=True, help="班测 testid / 作业 workid")
    p.add_argument("--questions", required=True)
    p.add_argument("--score", type=int, default=100)
    p.add_argument("--ques-type", default=QUES_TYPE_PROGRAMMING)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_add_questions)

    p = sub.add_parser("list", help="看某班已有班测/作业")
    add_kind(p)
    p.add_argument("--class-id", type=int, required=True)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_list)
    return ap


def cmd_plan_or_apply(args) -> int:
    client = AscClient()
    plan = build_plan(client, args)
    if not args.apply:
        emit(plan, args.json, format_plan(plan))
        return 0
    result = execute_plan(client, plan)
    emit(result, args.json, format_apply_result(result))
    return 0


def maybe_first_use_login(args) -> None:
    """交互式终端首次调用：直接打开本机登录页，成功后继续原命令。"""
    if getattr(args, "json", False) or not needs_first_login():
        return
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return
    print("首次使用爱思创教师助手：正在打开本机登录页，请输入手机号和密码。",
          file=sys.stderr, flush=True)
    result = interactive_login(timeout=300)
    if not result.get("ok"):
        print(result.get("error") or "登录未完成。", file=sys.stderr)
        raise SystemExit(1)
    print(f"登录成功（role={result.get('role')}, id={result.get('id')}）。"
          "继续执行原命令。", file=sys.stderr, flush=True)


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if not getattr(args, "func", None):
        build_parser().print_help()
        return 2
    as_json = bool(getattr(args, "json", False))
    maybe_first_use_login(args)
    try:
        return args.func(args)
    except AscAuthError as e:
        hint = "运行 python scripts/asc_api.py login 打开本机登录页，登录成功后重试。"
        emit({"ok": False, "code": "AUTH_REQUIRED",
              "error": f"登录失效或尚未登录：{e}", "hint": hint},
             as_json, [f"[AUTH_REQUIRED] 登录失效或尚未登录：{e}", hint])
        return 1
    except (CliError, AscError, ValueError) as e:
        payload = getattr(e, "payload", {"ok": False, "error": str(e)})
        lines = [f"失败：{e}"]
        for c in payload.get("candidates") or []:
            lines.append(f"- id={c.get('id')} | {c.get('name')} | "
                         f"{c.get('weeks', '')} {c.get('haveTime', '')}"
                         if c.get("name") else
                         f"- id={c.get('id')} | {c.get('displayId', '')} {c.get('title', '')}")
        emit(payload, as_json, lines)
        return 1


if __name__ == "__main__":
    sys.exit(main())
