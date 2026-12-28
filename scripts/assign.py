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
import copy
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
    "both": "both", "全部": "both", "两个": "both",
    "review": "review", "复习": "review", "复习题单": "review", "题单": "review",
}
QUES_TYPE_PROGRAMMING = "5"   # 5=编程题 1=单选 2=判断 6=试卷 7=课后练习
DEFAULT_VISIBLE_YEARS = 2
DEFAULT_ANSWER_VISIBLE_YEARS = 2


class CliError(RuntimeError):
    def __init__(self, message: str, **extra):
        super().__init__(message)
        self.payload = {"ok": False, "error": message, **extra}


# ---------- 小工具 ----------

def norm_kind(value: str, allow_both: bool = False, allow_review: bool = False) -> str:
    k = KIND_ALIASES.get(str(value or "").strip().lower())
    if k is None:
        k = KIND_ALIASES.get(str(value or "").strip())
    if k == "both" and not allow_both:
        raise CliError(f"这里不支持 --kind both：{value}")
    if k == "review" and not allow_review:
        raise CliError(f"这里不支持 --kind review：{value}；复习题单请用 plan/apply --kind review")
    if k is None:
        raise CliError(
            f"未知类型：{value}（可用：test/班测/课堂练习、work/作业、plan/apply 的 review/复习题单、both）")
    return k


def _api_kind(kind: str) -> str:
    """站点接口口径：review（复习题单）落成 work（家庭作业）对象。"""
    return "test" if kind == "test" else "work"


def _kind_label(kind: str) -> str:
    if kind == "test":
        return "课堂练习（班测）"
    if kind == "review":
        return "复习题单"
    return "家庭作业"


def _kind_word(kind: str) -> str:
    return "班测" if kind == "test" else ("复习题单" if kind == "review" else "作业")


def emit(obj: dict, as_json: bool, lines: list[str] | None = None) -> None:
    if as_json:
        print(json.dumps(obj, ensure_ascii=False, indent=2))
    else:
        for ln in (lines if lines is not None else []):
            print(ln)


def _is_delete(rec: dict) -> bool:
    return rec.get("isDelete") in (1, True, "1")


def class_brief(rec: dict, d: date | None = None, progress: dict | None = None) -> dict:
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
        p = progress or sch.estimate_progress(rec, d)
        out["lessonNo"] = p.get("lessonNo")
        out["progress"] = p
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


# ---------- 课次进度与历史风格 ----------

def _class_progress(client: AscClient, rec: dict, d: date,
                    force_evidence: bool = False) -> tuple[dict, dict | None]:
    """返回 (进度, 历史记录)。仅溢出候选项或出方案时才读班测/作业。"""
    nominal = sch.lesson_number(rec, d)
    total = sch.lesson_total(rec)
    overrun = bool(total and nominal and nominal > total)
    if not force_evidence and not overrun:
        return sch.estimate_progress(rec, d), None
    # 目标日已远晚于“按总课次顺推的结课日”时，历史节假日不可能再把它拉回开课期；
    # 对历史久远的班直接归为已结课，避免广泛关键词搜索时逐班翻历史导致非常慢。
    if not force_evidence and overrun and total:
        nominal_end = sch.nth_session_date(rec, total)
        if nominal_end and (d - nominal_end).days > 70:
            return {
                "lessonNo": nominal,
                "source": "completed",
                "nominalLessonNo": nominal,
                "declaredTotal": total,
                "observedMaxLessonNo": None,
                "evidenceDate": None,
                "anchorDate": None,
                "needsReview": False,
                "prunedByCalendar": True,
            }, None
    try:
        tests = client.all_tests(int(rec["id"]))
        works = client.all_works(int(rec["id"]))
    except AscAuthError:
        raise
    except AscError as e:
        p = sch.estimate_progress(rec, d)
        p.update({"lessonNo": None, "source": "unresolved", "needsReview": True,
                  "error": str(e)})
        return p, {"tests": [], "works": [], "error": str(e)}
    history = {"tests": tests or [], "works": works or []}
    return sch.estimate_progress(rec, d, history["tests"], history["works"]), history


def _progress_warnings(progress: dict) -> list[str]:
    source = progress.get("source")
    nominal = progress.get("nominalLessonNo")
    total = progress.get("declaredTotal")
    lesson_no = progress.get("lessonNo")
    obs = progress.get("observedMaxLessonNo")
    out: list[str] = []
    if source == "records" and nominal != lesson_no:
        out.append(
            f"课次校正：按自然周顺推为第{nominal}次课；依据现有班测/作业记录"
            f"（最高第{obs}讲），目标日应为第{lesson_no}次课，班级共{total}次。")
    elif source == "unresolved":
        if progress.get("error"):
            out.append(
                f"课次待核对：读取历史班测/作业失败（{progress['error']}），无法确认目标日课次。")
        else:
            out.append(
                f"课次待核对：按自然周顺推为第{nominal}次课，超过班级总课次"
                f"{total}，且现有班测/作业记录不足以确认进度。")
    elif source == "completed":
        if progress.get("prunedByCalendar"):
            out.append(
                f"按课表推算目标日已远超班级总课次{total}"
                f"（推定第{lesson_no}次课），班级应已结束。")
        else:
            out.append(
                f"按历史记录推算目标日已超过班级总课次{total}"
                f"（推定第{lesson_no}次课），班级应已结束。")
    return out


def _item_id(kind: str, it: dict):
    return it.get("testid") if kind == "test" else it.get("workid")


def _history_item_name(kind: str, it: dict) -> str:
    return str(it.get("testName" if kind == "test" else "workName") or "").strip()


def _same_name_rows(kind: str, items: list, name: str) -> list[dict]:
    out = []
    for it in items or []:
        if not isinstance(it, dict) or _history_item_name(kind, it) != name:
            continue
        rid = _item_id(kind, it)
        out.append({"id": int(rid) if str(rid or "").isdigit() else rid,
                    "name": _history_item_name(kind, it), "createTime": it.get("createTime")})
    return out


def _recent_names(kind: str, items: list, limit: int = 3) -> list[str]:
    rows = [it for it in items or [] if isinstance(it, dict) and _history_item_name(kind, it)]
    rows.sort(key=lambda it: str(it.get("createTime") or ""), reverse=True)
    return [_history_item_name(kind, it) for it in rows[:limit]]


def _ref_style(client: AscClient, kind: str, ref_id: int,
               fallback_name: str = "") -> dict:
    """读取参考项的命名相关字段；不读取/返回时间、班级、凭据等。"""
    try:
        if kind == "test":
            detail = client.get_test_detail_by_id(int(ref_id)) or {}
        else:
            detail = client.get_work_detail(int(ref_id)) or {}
    except AscAuthError:
        raise
    except AscError:
        detail = {}
    name = (detail.get("testName") if kind == "test" else detail.get("workName")) or fallback_name
    describe = detail.get("testDescribe") if kind == "test" else detail.get("workDescribe")
    out = {"id": int(ref_id), "name": str(name or "").strip(),
           "describe": describe}
    if kind == "test":
        out["testType"] = str(detail.get("testType") or "").strip()
    return out


def _assess_calendar(client: AscClient, raw: list[dict], d: date,
                     force_evidence: bool = False) -> tuple[list[tuple[dict, dict, dict | None]],
                                                              list[tuple[dict, dict]],
                                                              list[tuple[dict, dict]]]:
    """把周历候选分成“确认仍在开课期”“需人工核对”“已结课”三组。"""
    active, review, completed = [], [], []
    for rec in raw:
        p, history = _class_progress(client, rec, d, force_evidence=force_evidence)
        if p.get("source") == "completed":
            completed.append((rec, p))
            continue
        if p.get("needsReview"):
            review.append((rec, p))
        else:
            active.append((rec, p, history))
    return active, review, completed


def _name_tokens_for_suggestion(keyword: str | None) -> list[str]:
    """把“算法六”这类口语关键词收窄成更宽的主题词“算法”，用于跨班名提示。"""
    kw = sch.norm(keyword)
    if not kw:
        return []
    base = re.sub(r"[0-9一二三四五六七八九十]+期?$", "", kw).strip()
    return [base] if base and base != kw else []


# ---------- find-class ----------

def cmd_find_class(args) -> int:
    try:
        d = sch.parse_user_date(args.date)
    except ValueError as e:
        raise CliError(str(e))
    date_notes = sch.date_ambiguity_notes(args.date, d)
    spec = sch.parse_time_spec(args.time) if args.time else None
    lesson_filter = getattr(args, "lesson", None)
    client = AscClient()
    recs = _load_classes(client, args.keyword or "")
    raw = sch.match_classes(recs, d, spec, args.keyword or "", allow_overrun=True)
    active, review, completed = _assess_calendar(client, raw, d)
    all_items = [class_brief(r, d, p) for r, p, _ in active]
    if lesson_filter:
        all_items = [it for it in all_items if it.get("lessonNo") == int(lesson_filter)]
    review_items = [class_brief(r, d, p) for r, p in review]
    completed_items = [class_brief(r, d, p) for r, p in completed]
    all_items.sort(key=lambda it: (it.get("startTime") or "", it.get("id") or 0), reverse=True)
    review_items.sort(key=lambda it: (it.get("startTime") or "", it.get("id") or 0), reverse=True)
    completed_items.sort(key=lambda it: (it.get("startTime") or "", it.get("id") or 0), reverse=True)
    limit = max(1, int(getattr(args, "limit", 40) or 40))
    items = all_items[:limit]
    extra = []
    if not all_items:
        # 同一天（星期）但时间段不符的候选，帮用户判断是不是没说对时间
        day_raw = sch.match_classes(recs, d, None, args.keyword or "", allow_overrun=True)
        day_active, _day_review, _day_completed = _assess_calendar(client, day_raw, d)
        extra = [class_brief(r, d, p) for r, p, _ in day_active]
        if lesson_filter:
            extra = [it for it in extra if it.get("lessonNo") == int(lesson_filter)]
        extra.sort(key=lambda it: (it.get("startTime") or "", it.get("id") or 0), reverse=True)

    suggestions: list[dict] = []
    if not items:
        seen: set = set()
        # 优先给出“邻近日期 / 相近课程”的可行动建议，例如“下周六上午算法六
        # 第14讲”实际对应前一个周六上午的算法七期第14讲。只提示，不自动改
        # 日期或班级；同一班级不再重复插入“已结课”建议。
        coarse = _name_tokens_for_suggestion(args.keyword)
        if args.keyword and coarse:
            # 关键词带班号/期数（如“算法六”）时同时搜更宽主题词（如“算法”），
            # 才能找到“算法七”这类相近课程候选；不重复搜，也不拉全量班级。
            by_id = {str(r.get("id")): r for r in recs}
            for r in client.all_classes(search=coarse[0]):
                by_id.setdefault(str(r.get("id")), r)
            all_recs = list(by_id.values())
        else:
            all_recs = recs
        hist_cache: dict = {}

        def cached_progress(rec: dict, cd: date):
            rid = rec.get("id")
            nominal = sch.lesson_number(rec, cd)
            total = sch.lesson_total(rec)
            overrun = bool(total and nominal and nominal > total)
            if not overrun:
                return sch.estimate_progress(rec, cd)
            if rid not in hist_cache:
                try:
                    hist_cache[rid] = (client.all_tests(int(rid)),
                                       client.all_works(int(rid)))
                except AscAuthError:
                    raise
                except AscError:
                    hist_cache[rid] = None
            if hist_cache[rid] is None:
                p = sch.estimate_progress(rec, cd)
                p.update({"lessonNo": None, "source": "unresolved",
                          "needsReview": True})
                return p
            tests, works = hist_cache[rid]
            return sch.estimate_progress(rec, cd, tests, works)

        for rec in all_recs:
            rid = rec.get("id")
            if rid in seen or _is_delete(rec):
                continue
            if args.keyword and not (
                    (sch.norm(args.keyword) in sch.class_name(rec))
                    or any(tok in sch.class_name(rec) for tok in coarse)):
                continue
            start = sch.parse_date_loose(rec.get("startTime"))
            if start and start > d:
                continue
            if start and (d - start).days > 240 and not (
                    args.keyword and sch.norm(args.keyword) in sch.class_name(rec)):
                continue
            wd = sch.parse_weekdays(rec.get("weeks"))
            if not wd:
                continue
            nominal = sch.lesson_number(rec, d)
            total = sch.lesson_total(rec)
            # 节假日校正最多让名义课次偏移几讲（真实案例 18→14）；
            # 差太多的是早先已结束的班，不做逐次历史读取，避免扫描过慢。
            if total and nominal and nominal > total + 8:
                continue
            cand_dates = sorted(
                [d + timedelta(days=off) for off in range(-7, 8)
                 if (d + timedelta(days=off)).weekday() in wd
                 and (not start or d + timedelta(days=off) >= start)],
                key=lambda x: (abs((x - d).days), x))
            for cd in cand_dates:
                if spec:
                    segs = sch.parse_time_segments(rec.get("haveTime"))
                    if not segs or not sch.time_matches(segs, spec):
                        continue
                p = cached_progress(rec, cd)
                if p.get("source") == "completed" or p.get("needsReview"):
                    continue
                if lesson_filter and p.get("lessonNo") != int(lesson_filter):
                    continue
                item = class_brief(rec, cd, p)
                if cd != d:
                    reason = (f"邻近日期 {cd.isoformat()}（{sch.weekday_cn(cd)}）"
                              f"{item.get('haveTime')} 是第{p.get('lessonNo')}次课，"
                              f"距目标日 {abs((cd - d).days)} 天")
                else:
                    reason = "同一日期、相同时间段，但班级名与关键词不同"
                item.update({"suggestDate": cd.isoformat(), "reason": reason})
                suggestions.append(item)
                seen.add(rid)
                break
        for it in extra[:10]:
            if it.get("id") in seen:
                continue
            item = dict(it)
            item.update({"suggestDate": d.isoformat(),
                         "reason": "同一天不同时间段（未按 --time 过滤）"})
            suggestions.append(item)
            seen.add(it.get("id"))
        for it in completed_items[:10]:
            if it.get("id") in seen:
                continue
            st = sch.parse_date_loose(it.get("startTime"))
            if st and (d - st).days > 240:
                continue  # 很久以前的已结课班不往建议里堆
            item = dict(it)
            prog = it.get("progress") or {}
            if prog.get("lessonNo"):
                reason = (f"按记录该班目标日推定第{prog['lessonNo']}次课，共"
                          f"{prog.get('declaredTotal') or '—'}次，已超过总课次（应已结课）")
            else:
                reason = "该班已结课"
            item.update({"suggestDate": d.isoformat(), "reason": reason})
            suggestions.append(item)
            seen.add(it.get("id"))

    obj = {
        "ok": True,
        "date": d.isoformat(),
        "weekday": sch.weekday_cn(d),
        "time": args.time or "",
        "lessonFilter": int(lesson_filter) if lesson_filter else None,
        "dateNotes": date_notes,
        "count": len(all_items),
        "truncated": len(all_items) > len(items),
        "matches": items,
        "needs_review": review_items[:20],
        "completed": completed_items[:20],
        "other_same_day": extra[:20] if not all_items else [],
        "suggestions": suggestions[:15],
        "ambiguity": [{"type": "date", "message": n} for n in date_notes],
    }
    lines = [f"日期 {d.isoformat()}（{sch.weekday_cn(d)}）"
             + (f"  时间 {args.time}" if args.time else "")
             + (f"  第{lesson_filter}讲" if lesson_filter else "")]
    for n in date_notes:
        lines.append(f"提醒：{n}")
    if items:
        lines.append(f"找到 {len(items)} 个候选班级：")
        for it in items:
            lesson = (f"第{it['lessonNo']}次课" if it.get("lessonNo")
                      else "课次待核对")
            if it.get("progress", {}).get("source") == "records" \
                    and it.get("progress", {}).get("nominalLessonNo") != it.get("lessonNo"):
                lesson += "（按历史记录校正）"
            lines.append(
                f"- id={it['id']} | {it['name']} | {it['weeks']} {it['haveTime']} | "
                f"开班 {it['startTime'] or '—'} | {lesson}")
    else:
        lines.append("没有匹配的班级（日期+时间段/关键词/课次）。")
        if review_items:
            lines.append("以下溢出候选缺少足够记录，不能确认是否仍开课，请人工核对：")
            for it in review_items[:12]:
                lines.append(
                    f"- id={it['id']} | {it['name']} | {it['weeks']} {it['haveTime']} | "
                    f"名义第{it.get('progress', {}).get('nominalLessonNo') or '—'}次课，"
                    f"共{it.get('progress', {}).get('declaredTotal') or '—'}次")
        if suggestions:
            lines.append("可能想找的班级（请确认）：")
            for it in suggestions[:12]:
                lines.append(
                    f"- id={it['id']} | {it['name']} | {it.get('haveTime')} | "
                    f"{it.get('suggestDate')} | 第{it.get('lessonNo') or '—'}次课 | {it.get('reason')}")
        if extra:
            lines.append("同一天（未按时间过滤）的班级：")
            for it in extra[:20]:
                lesson = f"第{it['lessonNo']}次课" if it.get("lessonNo") else "课次待核对"
                lines.append(f"- id={it['id']} | {it['name']} | {it['haveTime']} | {lesson}")
    if completed_items and (not items or lesson_filter):
        lines.append("已结课/已完成班级：")
        for it in completed_items[:12]:
            prog = it.get("progress") or {}
            lines.append(
                f"- id={it['id']} | {it['name']} | {it['haveTime']} | "
                f"推定第{prog.get('lessonNo') or '—'}次课 / 共{prog.get('declaredTotal') or '—'}次")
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


def _same_course_candidates(client: AscClient, target: dict,
                            ref_class_id=None) -> list[dict]:
    """同课程的其他班级（可用 --ref-class-id 显式指定）。"""
    if ref_class_id:
        return [_get_class_by_id(client, int(ref_class_id))]
    candidates: list[dict] = []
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
    return candidates


_REVIEW_STRONG_MARKERS = (
    "题单", "总复习", "期末复习", "期中复习", "国庆复习", "寒假复习",
    "暑假复习", "假期复习", "长假复习", "阶段复习", "巩固复习",
)


def _review_marker_priority(name: str) -> int | None:
    """识别“复习题单”类名称。普通第N讲作业如 `14_复习` 不算通用复习题单。"""
    t = sch.norm(name)
    if not t:
        return None
    if any(m in t for m in _REVIEW_STRONG_MARKERS):
        return 0
    if "复习" in t and sch.lesson_no_from_name(t) is None:
        return 1
    return None


def _is_template_question(q: dict) -> bool:
    """课堂练习里标题带“模板/模版”的模板题。"""
    title = sch.norm((q or {}).get("title") or "")
    return "模板" in title or "模版" in title


def find_review_reference_questions(client: AscClient, target: dict, d: date,
                                    args) -> tuple[dict | None, list[dict]]:
    """找同课程可复用的复习题单（优先名称含题单/总复习等，其次无讲次的复习题单）。"""
    score = int(args.score)
    if getattr(args, "ref_test_id", None) and getattr(args, "ref_work_id", None):
        raise CliError("复习题单参考只能二选一：--ref-work-id 或 --ref-test-id")
    if getattr(args, "ref_work_id", None) or getattr(args, "ref_test_id", None):
        ref_kind = "work" if args.ref_work_id else "test"
        rid = int(args.ref_work_id or args.ref_test_id)
        qs = read_questions_from_existing(client, ref_kind, rid, score)
        if not qs:
            raise CliError(
                f"参考{'作业' if ref_kind == 'work' else '班测'} id={rid} 里没有读到题目")
        ref = {
            "kind": ref_kind, "id": rid, "name": "",
            "reason": "用户指定 --ref-work-id/--ref-test-id 作为复习题单参考",
        }
        return ref, qs
    if getattr(args, "from_history", False):
        return None, []

    candidates = _same_course_candidates(client, target,
                                          getattr(args, "ref_class_id", None))
    target_segs = sch.parse_time_segments(target.get("haveTime"))
    ranked = []
    for c in candidates:
        for kind in ("work", "test"):
            try:
                items = (client.all_works(c["id"]) if kind == "work"
                         else client.all_tests(c["id"]))
            except AscError:
                continue
            for it in items or []:
                if not isinstance(it, dict):
                    continue
                name = _item_name(it)
                marker_priority = _review_marker_priority(name)
                if marker_priority is None:
                    continue
                rid = _item_id(kind, it)
                created = _item_date(it)
                if rid in (None, "") or not created:
                    continue
                if created > d.isoformat():
                    continue  # 只参考目标日（含当天）之前已有的复习题单
                sess = sch.parse_date_loose(created)
                if sess is None:
                    continue
                csegs = sch.parse_time_segments(c.get("haveTime"))
                same_slot = bool(target_segs and csegs and sch.time_matches(
                    csegs, {"segments": target_segs}))
                ranked.append((
                    marker_priority, 0 if same_slot else 1, (d - sess).days,
                    0 if kind == "work" else 1, str(c.get("id")),
                    c, sess, kind, it, same_slot,
                ))
    ranked.sort(key=lambda x: x[:5])
    considered = [
        {
            "classId": c.get("id"), "className": sch.class_name(c),
            "kind": kind, "itemId": _item_id(kind, it), "name": _item_name(it),
            "sessionDate": sess.isoformat(), "daysApart": (d - sess).days,
            "sameTimeSlot": same_slot,
            "reviewMarkerPriority": priority,
        }
        for priority, _slot, _days, _kp, _cid, c, sess, kind, it, same_slot
        in ranked[:10]
    ]
    for priority, _slot_penalty, _days, kind_priority, _cid, c, sess, kind, it, same_slot in ranked:
        rid = _item_id(kind, it)
        if rid in (None, ""):
            continue
        try:
            qs = read_questions_from_existing(client, kind, int(rid), score)
        except AscAuthError:
            raise
        except AscError:
            continue
        if not qs:
            continue
        what = "作业" if kind == "work" else "班测"
        reason = (
            f"同课程 {sch.class_name(c)} 已有复习题单《{_item_name(it)}》"
            f"（{what} id={rid}，创建 {sess.isoformat()}），直接复用其题目")
        if len(ranked) > 1:
            reason += ("（同时间段优先）" if same_slot else "（无同时间段候选，按日期最近选择）")
        ref = {
            "kind": kind,
            "classId": c.get("id"),
            "className": sch.class_name(c),
            "sessionDate": sess.isoformat(),
            "id": int(rid),
            "name": _item_name(it),
            "sameTimeSlot": bool(same_slot),
            "candidatesConsidered": considered,
            "reason": reason,
        }
        return ref, qs
    return None, []


def select_review_questions_from_history(client: AscClient, target: dict,
                                         history: dict | None, d: date,
                                         per_lesson: int, score: int,
                                         ques_type: str = QUES_TYPE_PROGRAMMING):
    """无同课程复习题单时，从本班历史班测/作业按讲次每讲抽 1~2 题。"""
    if per_lesson not in (1, 2):
        raise CliError("--per-lesson 只能是 1 或 2（每讲抽取 1~2 道题）")
    raw_by_lesson: dict[int, list[dict]] = {}
    for api_kind, key in (("work", "works"), ("test", "tests")):
        for it in (history or {}).get(key) or []:
            if not isinstance(it, dict):
                continue
            name = _item_name(it)
            n = sch.lesson_no_from_name(name)
            if not n:
                continue
            created = _item_date(it)
            if created and created > d.isoformat():
                continue
            rid = _item_id(api_kind, it)
            if rid in (None, ""):
                continue
            raw_by_lesson.setdefault(n, []).append({
                "kind": api_kind,
                "id": int(rid) if str(rid).isdigit() else rid,
                "name": name,
                "createTime": created or "",
            })
    lessons_sorted = sorted(raw_by_lesson)
    if not lessons_sorted:
        raise CliError(
            "没有找到同课程复习题单参考，且本班此前班测/作业名称里没有可解析的讲次编号，"
            "无法按讲次抽题；请用 --questions 指定题目，或先用 --ref-work-id/--ref-test-id 指定参考。")

    selected: list[dict] = []
    seen: set[int] = set()
    lesson_rows: list[dict] = []
    warnings: list[str] = []
    for n in lessons_sorted:
        raw_items = raw_by_lesson[n]
        # 同一讲兜底顺序：最近的家庭作业优先，不足再从最近课堂练习（班测）补。
        fallback_items = sorted(raw_items, key=lambda x: x["createTime"], reverse=True)
        fallback_items.sort(key=lambda x: 0 if x["kind"] == "work" else 1)
        # 第一优先级：课堂练习（test）里的模板题；按最近练习倒序、题目原序扫。
        test_items = sorted([x for x in raw_items if x["kind"] == "test"],
                            key=lambda x: x["createTime"], reverse=True)
        qs_cache: dict[tuple, list[dict]] = {}

        def load_qs(src: dict) -> list[dict]:
            key = (src["kind"], src["id"])
            if key not in qs_cache:
                try:
                    qs_cache[key] = read_questions_from_existing(
                        client, src["kind"], int(src["id"]), score)
                except AscAuthError:
                    raise
                except (AscError, ValueError, TypeError):
                    qs_cache[key] = []
            return qs_cache[key]

        picked: list[dict] = []
        used_sources: list[dict] = []

        def take_from(src: dict, qs: list[dict], only_template: bool) -> bool:
            added_source = False
            for q in qs:
                if len(picked) >= per_lesson:
                    break
                is_template = _is_template_question(q)
                if only_template and not is_template:
                    continue
                qid = q["questionId"]
                if qid in seen:
                    continue
                seen.add(qid)
                qq = dict(q)
                qq.update({
                    "lessonNo": n,
                    "sourceKind": src["kind"],
                    "sourceId": src["id"],
                    "sourceName": src["name"],
                    "templateQuestion": bool(is_template),
                })
                picked.append(qq)
                selected.append(qq)
                added_source = True
            return added_source

        def add_used_source(src: dict) -> None:
            entry = {
                "kind": src["kind"], "id": src["id"],
                "name": src["name"], "createTime": src["createTime"],
            }
            if entry not in used_sources:
                used_sources.append(entry)

        for src in test_items:
            if len(picked) >= per_lesson:
                break
            if take_from(src, load_qs(src), only_template=True):
                add_used_source(src)
        for src in fallback_items:
            if len(picked) >= per_lesson:
                break
            if take_from(src, load_qs(src), only_template=False):
                add_used_source(src)
        if picked:
            lesson_rows.append({
                "lessonNo": n,
                "sources": used_sources,
                "picked": [{
                    "questionId": q["questionId"],
                    "displayId": q.get("displayId"),
                    "title": q.get("title"),
                    "sourceKind": q.get("sourceKind"),
                    "sourceId": q.get("sourceId"),
                    "sourceName": q.get("sourceName"),
                    "templateQuestion": bool(q.get("templateQuestion")),
                } for q in picked],
            })
        if len(picked) < per_lesson:
            warnings.append(
                f"第{n}讲仅抽到 {len(picked)} 题（目标 {per_lesson} 题），"
                "历史班测/作业中可用题目不足。")

    if not selected:
        raise CliError(
            "没有找到同课程复习题单参考，且本班历史班测/作业中也没有读到可用题目；"
            "请用 --questions 指定题目，或显式指定 --ref-work-id/--ref-test-id。")
    ref = {
        "kind": "history",
        "classId": target.get("id"),
        "className": sch.class_name(target),
        "mode": "history",
        "perLesson": per_lesson,
        "lessonCount": len(lesson_rows),
        "availableLessons": lessons_sorted,
        "reason": (
            f"同课程没有可用的复习题单参考，按本班历史班测/作业每讲抽取题目"
            f"（每讲最多 {per_lesson} 题，共 {len(selected)} 题；优先课堂练习模板题）"),
    }
    selection = {
        "mode": "history",
        "perLesson": per_lesson,
        "templateFirst": True,
        "availableLessons": lessons_sorted,
        "lessonCount": len(lesson_rows),
        "lessons": lesson_rows,
    }
    return ref, selected, selection, warnings


def find_review_source(client: AscClient, target: dict, d: date,
                       history: dict | None, args) -> tuple[dict, list[dict], dict, list[str]]:
    """复习题单题目来源：先复用同课程复习题单，没有再按本班历史每讲抽题。"""
    score = int(args.score)
    per_lesson = int(getattr(args, "per_lesson", 2) or 2)
    ref, qs = find_review_reference_questions(client, target, d, args)
    if ref and qs:
        selection = {
            "mode": "reference",
            "kind": ref.get("kind"),
            "id": ref.get("id"),
            "name": ref.get("name"),
            "questionCount": len(qs),
        }
        return ref, qs, selection, []
    ref, qs, selection, warnings = select_review_questions_from_history(
        client, target, history, d, per_lesson, score)
    return ref, qs, selection, warnings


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


def _pick_named_reference(items: list[dict], tno: int | None,
                          target: date) -> dict | None:
    """优先选名称中明确写着同一课次、且创建早于目标日的记录。"""
    if not tno:
        return None
    hits = [it for it in items or []
            if isinstance(it, dict)
            and sch.lesson_no_from_name(_item_name(it)) == tno
            and _item_date(it) and _item_date(it) < target.isoformat()]
    if not hits:
        return None
    return sorted(hits, key=lambda it: _item_date(it))[-1]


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

    if not lesson_no:
        raise CliError(
            "目标班课次尚待核对，不能自动选择同讲参考；请用 --questions 指定题目，"
            "或显式传 --ref-test-id/--ref-work-id。")

    candidates = _same_course_candidates(client, target,
                                          getattr(args, "ref_class_id", None))

    tno = lesson_no
    target_segs = sch.parse_time_segments(target.get("haveTime"))
    ranked = []
    for c in candidates:
        try:
            items = (client.all_tests(c["id"]) if kind == "test"
                     else client.all_works(c["id"]))
        except AscError:
            continue
        pick = _pick_named_reference(items, tno, d)
        sess = sch.parse_date_loose(_item_date(pick)) if pick else None
        if pick and sess is None:
            pick = None
        named_evidence = pick is not None
        if pick is None:
            total = sch.lesson_total(c)
            if total and tno > total:
                continue
            sess = sch.nth_session_date(c, tno)
            if sess is None:
                prior = [x for x in sch.session_dates(c, until=d) if x < d]
                sess = prior[-1] if prior else None
            if sess is None or sess >= d:
                continue  # 还没上到这一课
            pick = _pick_reference_item(items, sess, tno, d)
        if not pick:
            continue
        csegs = sch.parse_time_segments(c.get("haveTime"))
        same_slot = bool(target_segs and csegs and sch.time_matches(csegs, {"segments": target_segs}))
        ranked.append((0 if named_evidence else 1, 0 if same_slot else 1,
                       (d - sess).days, c, sess, pick, same_slot))

    ranked.sort(key=lambda x: (x[0], x[1], x[2], str(x[3].get("id"))))
    considered = [
        {
            "classId": c.get("id"), "className": sch.class_name(c),
            "itemId": (pick.get("testid") or pick.get("workid") or pick.get("id")),
            "name": _item_name(pick), "sessionDate": sess.isoformat(),
            "daysApart": (d - sess).days, "sameTimeSlot": same_slot,
            "namedEvidence": bool(priority == 0),
        }
        for priority, _slot, _days, c, sess, pick, same_slot in ranked[:10]
    ]
    for priority, slot_pen, _days, c, sess, pick, same_slot in ranked:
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
        if len(ranked) > 1:
            reason += ("（与目标班同一时间段，优先参考）" if same_slot
                       else "（无同时间段候选，按日期最近选择）")
        ref = {
            "kind": kind,
            "classId": c.get("id"),
            "className": sch.class_name(c),
            "sessionDate": sess.isoformat(),
            "id": int(rid),
            "name": _item_name(pick),
            "sameTimeSlot": bool(same_slot),
            "candidatesConsidered": considered,
            "reason": reason,
        }
        return ref, qs

    raise CliError(
        "没有用 --questions 指定题目，也没找到可参考的同课程班级（已上过同一课次且其班测/作业有题目）。"
        "请用 --questions 指定题号，或显式传 --ref-class-id / --ref-test-id（--ref-work-id）。"
    )


# ---------- plan ----------

def _resolve_target_class(client: AscClient, args, d: date) -> tuple[dict, list[str], dict, dict]:
    warnings: list[str] = []
    if args.class_id:
        rec = _get_class_by_id(client, int(args.class_id))
        progress, history = _class_progress(client, rec, d, force_evidence=True)
    else:
        spec = sch.parse_time_spec(args.time) if args.time else None
        recs = _load_classes(client, args.keyword or "")
        raw = sch.match_classes(recs, d, spec, args.keyword or "", allow_overrun=True)
        active, review, _completed = _assess_calendar(client, raw, d, force_evidence=True)
        if len(active) == 1:
            rec, progress, history = active[0]
        elif len(active) > 1:
            raise CliError(
                f"有 {len(active)} 个候选班级，请用 --class-id 指定一个",
                candidates=[class_brief(r, d, p) for r, p, _ in active])
        elif review:
            raise CliError(
                f"{d.isoformat()}（{sch.weekday_cn(d)}）{' ' + args.time if args.time else ''} "
                "只找到课次待核对的候选，现有记录不足以确认是否开课；"
                "请核对班级并显式用 --class-id、--name/--questions 或参考项出方案",
                candidates=[class_brief(r, d, p) for r, p in review[:12]])
        else:
            raise CliError(
                f"{d.isoformat()}（{sch.weekday_cn(d)}）{' ' + args.time if args.time else ''} "
                "没有匹配到仍在开课的班级；请用 find-class 查看候选，或用 --class-id 指定。")

    if args.class_id and getattr(args, "keyword", None):
        kw = sch.norm(args.keyword)
        if kw and kw not in sch.class_name(rec) and kw != str(rec.get("id")):
            warnings.append(
                f"班名冲突提示：你给的 --keyword“{args.keyword}”与所选班级“{sch.class_name(rec)}”不一致，已按 --class-id 继续。")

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
    warnings.extend(_progress_warnings(progress))
    return rec, warnings, progress, history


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


def _prepare_context(client: AscClient, args) -> dict:
    d = sch.parse_user_date(args.date) if args.date else date.today()
    date_notes = sch.date_ambiguity_notes(args.date, d) if args.date else []
    rec, warnings, progress, history = _resolve_target_class(client, args, d)
    warnings = list(date_notes) + list(warnings)
    ambiguity = [{"type": "date", "message": n} for n in date_notes]
    expected = getattr(args, "lesson", None)
    if expected is not None:
        actual = progress.get("lessonNo")
        if actual != int(expected):
            msg = (f"课次冲突：你指定第{int(expected)}讲，但按现有记录/周历目标日"
                   f"应为第{actual if actual is not None else '?'}讲，请核对日期或班级。")
            warnings.append(msg)
            ambiguity.append({
                "type": "lesson_mismatch", "expected": int(expected),
                "actual": actual, "message": msg,
            })
    if args.class_id and getattr(args, "keyword", None):
        kw = sch.norm(args.keyword)
        if kw and kw not in sch.class_name(rec) and kw != str(rec.get("id")):
            msg = (f"班名冲突提示：你给的 --keyword“{args.keyword}”与所选班级"
                   f"“{sch.class_name(rec)}”不一致，已按 --class-id 继续。")
            ambiguity.append({
                "type": "class_name_mismatch", "keyword": args.keyword,
                "className": sch.class_name(rec), "message": msg,
            })
    cs, ce = _choose_segment(rec, d, args.time)
    return {
        "d": d, "rec": rec, "progress": progress, "history": history,
        "warnings": warnings, "ambiguity": ambiguity,
        "dateNotes": date_notes, "cs": cs, "ce": ce,
    }


def build_plan(client: AscClient, args, kind: str | None = None,
               ctx: dict | None = None) -> dict:
    kind = norm_kind(kind or args.kind, allow_review=True)
    api_kind = _api_kind(kind)
    kind_word = _kind_word(kind)
    try:
        orig_kind = norm_kind(args.kind, allow_both=True, allow_review=True)
    except CliError:
        orig_kind = kind
    if orig_kind == "both":
        args = copy.copy(args)
        if kind == "test":
            args.ref_work_id = None
        else:
            args.ref_test_id = None
    ctx = ctx or _prepare_context(client, args)
    d = ctx["d"]
    rec = ctx["rec"]
    warnings = list(ctx["warnings"])
    progress = ctx["progress"]
    history = ctx["history"]
    cid = int(rec.get("id"))
    cs, ce = ctx["cs"], ctx["ce"]
    class_start = sch.dt_str(d, cs)
    class_end = sch.dt_str(d, ce)
    lesson_no = progress.get("lessonNo")

    # 名称兜底默认值（站点规则：测试名 3~20 字，作业名 1~20 字）
    if kind == "test":
        default_name = (f"第{lesson_no}次课 课堂练习" if lesson_no
                        else f"课堂练习{d:%m%d}")
    elif kind == "review":
        default_name = f"复习题单{d:%m%d}"
    else:
        default_name = (f"第{lesson_no}次课 作业" if lesson_no
                        else f"作业{d:%m%d}")

    # 时间窗默认值（全部可在命令行覆盖）
    if kind == "test":
        v_start = _parse_dt_arg(args.visible_start) if args.visible_start else class_start
        v_end = (_parse_dt_arg(args.visible_end) if args.visible_end
                 else sch.add_years_at(v_start, DEFAULT_VISIBLE_YEARS))
        a_start = _parse_dt_arg(args.answer_start) if args.answer_start else class_end
        a_end = (_parse_dt_arg(args.answer_end) if args.answer_end
                 else sch.add_years_at(a_start, DEFAULT_ANSWER_VISIBLE_YEARS))
        create_ep = "POST /teacher/addTest"
        add_ep = "POST /teacher/addClassTestList"
    else:
        v_start = _parse_dt_arg(args.visible_start) if args.visible_start else class_end
        v_end = (_parse_dt_arg(args.visible_end) if args.visible_end
                 else sch.add_years_at(v_start, DEFAULT_VISIBLE_YEARS))
        a_start = _parse_dt_arg(args.answer_start) if args.answer_start else v_end
        a_end = (_parse_dt_arg(args.answer_end) if args.answer_end
                 else sch.add_years_at(a_start, DEFAULT_ANSWER_VISIBLE_YEARS))
        create_ep = "POST /workTeacher/updateWork"
        add_ep = "POST /workTeacher/addTWorkTopic"

    for label, a, b in (("可见时间", v_start, v_end), ("答案可见时间", a_start, a_end)):
        if a >= b:
            raise CliError(f"{label}的起点不早于终点：{a} → {b}")

    # 题目
    tokens = _split_tokens(args.questions) if args.questions else []
    ref = None
    review_selection = None
    if tokens:
        questions = resolve_specified_questions(client, tokens, int(args.score), args.ques_type)
        if kind == "review":
            review_selection = {"mode": "specified", "questionCount": len(questions)}
    elif kind == "review":
        ref, questions, review_selection, review_warnings = find_review_source(
            client, rec, d, history, args)
        warnings.extend(review_warnings)
        if ref and ref.get("kind") == "history":
            warnings.append(
                "同课程没有可用的复习题单参考，本题单题目由本班历史作业/课堂练习按讲次抽取（优先课堂练习模板题）。")
    else:
        ref, questions = find_reference_questions(client, rec, d, kind, lesson_no, args)

    follow_style = bool(getattr(args, "follow_ref_style", False))
    ref_style = None
    real_ref = bool(ref and ref.get("kind") in ("test", "work")
                    and ref.get("id") is not None)
    if real_ref:
        ref_style = _ref_style(client, ref["kind"], int(ref["id"]), str(ref.get("name") or ""))
        if ref_style.get("name"):
            ref["name"] = ref_style["name"]
    if follow_style and not real_ref:
        raise CliError("--follow-ref-style 需要选中参考项；请让系统自动参考，或显式给 --ref-test-id/--ref-work-id")
    if follow_style and not (ref_style and ref_style.get("name")):
        raise CliError("已选中参考项，但读不到它的名称，无法继承命名风格；请显式给 --name，或去掉 --follow-ref-style")

    # 名称 / 描述：显式参数 > 参考项风格（可选）> 原有默认。
    if args.name is not None:
        name = str(args.name).strip()
        name_source = "explicit"
    elif follow_style and ref_style and ref_style.get("name"):
        name = str(ref_style["name"]).strip()
        name_source = "reference"
    else:
        name = str(default_name).strip()
        name_source = "default"
    lo, hi = (3, 20) if kind == "test" else (1, 20)
    if not (lo <= len(name) <= hi):
        raise CliError(f"名称长度 {len(name)} 不在站点要求的 {lo}~{hi} 字内：{name!r}；请用 --name 换一个")

    if args.describe is not None:
        describe = args.describe
    elif follow_style and ref_style and ref_style.get("describe") not in (None, ""):
        describe = str(ref_style["describe"])
    else:
        describe = name

    test_type = None
    if kind == "test":
        if getattr(args, "test_type", None):
            test_type = args.test_type
        elif follow_style and ref_style and ref_style.get("testType") in ("OI", "ACM", "IOI"):
            test_type = ref_style["testType"]
        else:
            test_type = "OI"
        payload = {
            "testClassroom": cid, "id": 0, "testName": name,
            "testType": test_type,
            "testCreatetime": v_start, "testEndtime": v_end,
            "testAnswerStartShowtime": a_start, "testAnswerEndShowtime": a_end,
            "testDescribe": describe,
        }
    else:
        payload = {
            "workClassroom": cid, "id": 0, "workName": name,
            "workCreatetime": v_start, "workEndtime": v_end,
            "workAnswerStartShowtime": a_start, "workAnswerEndShowtime": a_end,
            "workDescribe": describe,
        }

    style_hint = None
    if real_ref:
        style_hint = {
            "reference": ref_style,
            "recentTarget": {
                "tests": _recent_names("test", (history or {}).get("tests") or []),
                "works": _recent_names("work", (history or {}).get("works") or []),
            },
        }

    history_items = ((history or {}).get("tests") if api_kind == "test"
                     else (history or {}).get("works")) or []
    existing_same_name = _same_name_rows(api_kind, history_items, name)
    allow_dup = bool(getattr(args, "allow_duplicate", False))
    if existing_same_name:
        ids = ", ".join(str(x.get("id")) for x in existing_same_name)
        warnings.append(
            f"同班已有同名{kind_word}（id={ids}）；"
            + ("已显式指定 --allow-duplicate。" if allow_dup
               else "apply 默认会阻止重复创建；确实需要请显式加 --allow-duplicate。"))

    add_tpl = []
    for q in questions:
        if api_kind == "test":
            add_tpl.append({"score": q["score"], "theListId": "<createdId>",
                            "questionId": q["questionId"], "quesTypeId": q["quesTypeId"]})
        else:
            add_tpl.append({"raceListId": "<createdId>", "topicListId": q["questionId"],
                            "score": q["score"], "quesTypeId": q["quesTypeId"]})

    plan = {
        "ok": True,
        "preview": True,
        "kind": kind,
        "kindLabel": _kind_label(kind),
        "date": d.isoformat(),
        "weekday": sch.weekday_cn(d),
        "class": class_brief(rec, d, progress),
        "progress": progress,
        "name": name,
        "nameSource": name_source,
        "describe": describe,
        "schedule": {"start": class_start, "end": class_end},
        "visible": {"start": v_start, "end": v_end},
        "answerVisible": {"start": a_start, "end": a_end},
        "create": {"endpoint": create_ep, "payload": payload},
        "questions": questions,
        "add": {"endpoint": add_ep, "payloadTemplate": {"list": add_tpl}},
        "reference": ref,
        "styleHint": style_hint,
        "existingSameName": existing_same_name,
        "allowDuplicate": allow_dup,
        "warnings": warnings,
        "ambiguity": list(ctx.get("ambiguity") or []),
    }
    if kind == "review":
        plan["reviewSelection"] = review_selection
    return plan


def _format_review_selection(plan: dict, summary: bool = False) -> list[str]:
    sel = plan.get("reviewSelection")
    if not sel:
        return []
    mode = sel.get("mode")
    if mode == "history":
        lines = [
            f"抽题模式：本班历史班测/作业按讲抽题（每讲最多 {sel.get('perLesson')} 题，"
            f"{sel.get('lessonCount')} 讲共 {len(plan.get('questions') or [])} 题）"
        ]
        if not summary:
            for row in sel.get("lessons") or []:
                picks = "、".join(
                    f"{p.get('displayId') or p.get('questionId')}"
                    f"（{p.get('sourceKind')}:{p.get('sourceName')}）"
                    for p in row.get("picked") or [])
                lines.append(f"  第{row['lessonNo']}讲：{picks}")
        return lines
    if mode == "reference":
        return [f"抽题模式：复用同课程复习题单（共 {sel.get('questionCount')} 题）"]
    if mode == "specified":
        return ["抽题模式：老师显式指定题目"]
    return []


def format_plan(plan: dict) -> list[str]:
    lines = [
        f"【方案】布置{plan['kindLabel']}（仅预览，未写站点）",
        f"班级：id={plan['class']['id']} {plan['class']['name']}",
        f"日期：{plan['date']}（{plan['weekday']}）"
        + (f" · 第{plan['class']['lessonNo']}次课" if plan['class'].get('lessonNo') else ""),
        f"名称：{plan['name']}（来源：{plan.get('nameSource', 'default')}）",
        f"可见时间：{plan['visible']['start']} → {plan['visible']['end']}",
        f"答案可见：{plan['answerVisible']['start']} → {plan['answerVisible']['end']}",
        f"题目（{len(plan['questions'])} 道，每题 {plan['questions'][0]['score']} 分）："
        if plan['questions'] else "题目：0 道",
    ]
    for i, q in enumerate(plan["questions"], 1):
        suffix = f"（题库 id={q['questionId']}）"
        if plan.get("kind") == "review":
            tags = []
            if q.get("lessonNo"):
                tags.append(f"第{q['lessonNo']}讲")
            if q.get("sourceKind"):
                tags.append(f"{q['sourceKind']}:{q.get('sourceName') or q.get('sourceId')}")
            if tags:
                suffix = f"（题库 id={q['questionId']}，{' · '.join(tags)}）"
        lines.append(f"  {i}. {q.get('displayId') or '—'} {q.get('title') or ''}{suffix}")
    if plan.get("reference"):
        lines.append(f"参考来源：{plan['reference'].get('reason')}")
    lines.extend(_format_review_selection(plan))
    hint = plan.get("styleHint") or {}
    ref_style = hint.get("reference") or {}
    if ref_style:
        extra = [f"名称《{ref_style.get('name') or '—'}》"]
        if ref_style.get("testType"):
            extra.append(f"类型 {ref_style['testType']}")
        if ref_style.get("describe") not in (None, ""):
            extra.append(f"描述“{ref_style['describe']}”")
        lines.append("同课程参考项风格：" + "，".join(extra)
                     + "；命名继承用 --follow-ref-style（显式参数优先）")
    for w in plan.get("warnings") or []:
        lines.append(f"提醒：{w}")
    for a in plan.get("ambiguity") or []:
        if a.get("message") and a["message"] not in (plan.get("warnings") or []):
            lines.append(f"需确认：{a['message']}")
    lines.append(f"落库接口：{plan['create']['endpoint']} → {plan['add']['endpoint']}")
    lines.append("确认无误后：同参数加 --apply 执行；改参数重新出方案。")
    return lines


def summarize_plan(plan: dict) -> dict:
    out = {
        "ok": plan.get("ok", True),
        "preview": plan.get("preview", True),
        "kind": plan["kind"],
        "kindLabel": plan["kindLabel"],
        "date": plan["date"],
        "weekday": plan["weekday"],
        "class": plan["class"],
        "progress": plan.get("progress"),
        "name": plan["name"],
        "nameSource": plan.get("nameSource"),
        "describe": plan.get("describe"),
        "schedule": plan["schedule"],
        "visible": plan["visible"],
        "answerVisible": plan["answerVisible"],
        "questionCount": len(plan.get("questions") or []),
        "questionList": [
            f"{q.get('displayId') or '?'} {q.get('title') or ''}".strip()
            for q in plan.get("questions") or []
        ],
        "reference": plan.get("reference"),
        "existingSameName": plan.get("existingSameName") or [],
        "allowDuplicate": plan.get("allowDuplicate", False),
        "warnings": plan.get("warnings") or [],
        "ambiguity": plan.get("ambiguity") or [],
    }
    if plan.get("reviewSelection") is not None:
        out["reviewSelection"] = plan["reviewSelection"]
    return out


def format_plan_summary(plan: dict) -> list[str]:
    first = plan.get("questions") or []
    score = first[0].get("score") if first else 0
    lines = [
        f"【方案摘要】{plan['kindLabel']}（仅预览，未写站点）",
        f"班级：id={plan['class']['id']} {plan['class']['name']}",
        f"日期：{plan['date']}（{plan['weekday']}）"
        + (f" · 第{plan['class']['lessonNo']}次课" if plan['class'].get('lessonNo') else ""),
        f"名称：{plan['name']}（来源：{plan.get('nameSource', 'default')}）；描述：{plan.get('describe') or '—'}",
        f"可见：{plan['visible']['start']} → {plan['visible']['end']}",
        f"答案可见：{plan['answerVisible']['start']} → {plan['answerVisible']['end']}",
    ]
    if plan.get("questions"):
        ids = "、".join((q.get("displayId") or f"id:{q.get('questionId')}")
                        for q in plan["questions"])
        lines.append(f"题目：{len(plan['questions'])} 道（每题 {score} 分）：{ids}")
    else:
        lines.append("题目：0 道")
    if plan.get("reference"):
        lines.append(f"参考来源：{plan['reference'].get('reason')}")
    lines.extend(_format_review_selection(plan, summary=True))
    if plan.get("existingSameName"):
        ids = ", ".join(str(x.get("id")) for x in plan["existingSameName"])
        lines.append(f"同名预检：已存在同名记录（id={ids}）")
    for w in plan.get("warnings") or []:
        lines.append(f"提醒：{w}")
    for a in plan.get("ambiguity") or []:
        if a.get("message") and a["message"] not in (plan.get("warnings") or []):
            lines.append(f"需确认：{a['message']}")
    lines.append("确认无误后：同参数加 --apply 执行；改参数重新出方案。")
    return lines


def build_plan_bundle(client: AscClient, args) -> dict:
    """生成课堂练习 + 家庭作业两份方案，共享班级/日期/课次/历史上下文。"""
    ctx = _prepare_context(client, args)
    plans = [build_plan(client, args, kind="test", ctx=ctx),
             build_plan(client, args, kind="work", ctx=ctx)]
    warnings: list[str] = []
    for p in plans:
        for w in p.get("warnings") or []:
            if w not in warnings:
                warnings.append(w)
    return {
        "ok": True,
        "preview": True,
        "kind": "both",
        "date": ctx["d"].isoformat(),
        "weekday": sch.weekday_cn(ctx["d"]),
        "class": plans[0]["class"],
        "progress": ctx["progress"],
        "plans": plans,
        "warnings": warnings,
        "ambiguity": list(ctx.get("ambiguity") or []),
    }


def summarize_plan_bundle(bundle: dict) -> dict:
    return {
        "ok": True, "preview": True, "kind": "both",
        "date": bundle["date"], "weekday": bundle["weekday"],
        "class": bundle["class"], "progress": bundle.get("progress"),
        "plans": [summarize_plan(p) for p in bundle["plans"]],
        "warnings": bundle.get("warnings") or [],
        "ambiguity": bundle.get("ambiguity") or [],
    }


def format_plan_bundle(bundle: dict, summary: bool = False) -> list[str]:
    if summary:
        lines = [f"【方案摘要】布置课堂练习 + 家庭作业（仅预览，未写站点）",
                 f"班级：id={bundle['class']['id']} {bundle['class']['name']}",
                 f"日期：{bundle['date']}（{bundle['weekday']}）"
                 + (f" · 第{bundle['class'].get('lessonNo')}次课"
                    if bundle["class"].get("lessonNo") else "")]
        for p in bundle["plans"]:
            first = p.get("questions") or []
            ids = "、".join((q.get("displayId") or f"id:{q.get('questionId')}")
                            for q in first)
            lines.append(
                f"- {p['kindLabel']}：{p['name']}（{len(first)} 道题）"
                f"｜可见 {p['visible']['start']} → {p['visible']['end']}"
                f"｜答案 {p['answerVisible']['start']} → {p['answerVisible']['end']}"
                + (f"｜{ids}" if ids else ""))
            if p.get("reference"):
                lines.append(f"  参考：{p['reference'].get('reason')}")
        for w in bundle.get("warnings") or []:
            lines.append(f"提醒：{w}")
        for a in bundle.get("ambiguity") or []:
            if a.get("message") and a["message"] not in (bundle.get("warnings") or []):
                lines.append(f"需确认：{a['message']}")
        lines.append("确认无误后：同参数加 --apply 执行；改参数重新出方案。")
        return lines
    lines = [
        "【方案】布置课堂练习 + 家庭作业（仅预览，未写站点）",
        f"班级：id={bundle['class']['id']} {bundle['class']['name']}",
        f"日期：{bundle['date']}（{bundle['weekday']}）"
        + (f" · 第{bundle['class'].get('lessonNo')}次课"
           if bundle["class"].get("lessonNo") else ""),
    ]
    for p in bundle["plans"]:
        lines.append("")
        lines.append(f"— {p['kindLabel']} —")
        lines.append(f"名称：{p['name']}（来源：{p.get('nameSource', 'default')}）")
        lines.append(f"可见时间：{p['visible']['start']} → {p['visible']['end']}")
        lines.append(f"答案可见：{p['answerVisible']['start']} → {p['answerVisible']['end']}")
        if p.get("questions"):
            lines.append(f"题目（{len(p['questions'])} 道，每题 {p['questions'][0]['score']} 分）：")
            for i, q in enumerate(p["questions"], 1):
                lines.append(f"  {i}. {q.get('displayId') or '—'} {q.get('title') or ''}"
                             f"（题库 id={q['questionId']}）")
        else:
            lines.append("题目：0 道")
        if p.get("reference"):
            lines.append(f"参考来源：{p['reference'].get('reason')}")
    for w in bundle.get("warnings") or []:
        lines.append(f"提醒：{w}")
    for a in bundle.get("ambiguity") or []:
        if a.get("message") and a["message"] not in (bundle.get("warnings") or []):
            lines.append(f"需确认：{a['message']}")
    lines.append("")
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
    api_kind = _api_kind(kind)
    kind_word = _kind_word(kind)
    payload = dict(plan["create"]["payload"])
    if not plan.get("allowDuplicate"):
        try:
            current = (client.all_tests(int(plan["class"]["id"])) if api_kind == "test"
                       else client.all_works(int(plan["class"]["id"])))
        except AscAuthError:
            raise
        except AscError as e:
            raise CliError(f"同名检查失败，未写入站点：{e}", stage="duplicate_check")
        hits = _same_name_rows(api_kind, current, plan["name"])
        if hits:
            ids = ", ".join(str(x.get("id")) for x in hits)
            raise CliError(
                f"同班已有同名{kind_word}（id={ids}），"
                "已停止，未写入站点。请先核对；确实需要重复创建时显式加 --allow-duplicate。",
                stage="duplicate_check", existing=hits)
    try:
        if api_kind == "test":
            data = client.add_test(payload)
            new_id = _extract_id(data, ("testId", "id"))
        else:
            data = client.update_work(payload)
            new_id = _extract_id(data, ("workId", "id"))
    except AscError as e:
        raise CliError(f"创建{kind_word}失败：{e}",
                       stage="create", payload=payload)

    if not new_id:
        new_id = _lookup_new_id(client, api_kind, int(plan["class"]["id"]), plan["name"])
    if not new_id:
        raise CliError("创建接口已返回成功，但响应里没有 id，列表中也找不到；请到站点核对后再决定是否重试",
                       stage="create", response=str(data)[:300])

    qs = plan["questions"]
    try:
        if api_kind == "test":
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
            f"可用 add-questions 续跑：add-questions --kind {api_kind} --id {new_id} --questions \"{resume_cmds}\" --apply",
            stage="add_questions", createdId=int(new_id))

    # 回读核验
    readback = {"ok": False}
    try:
        if api_kind == "test":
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
            "name": detail.get("testName") if api_kind == "test" else detail.get("workName"),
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


def _guard_apply_progress(plan: dict, args) -> None:
    # 复习题单本来就是“额外”布置（长假/学期结束），允许在课程最后一讲或之后创建；
    # 日期/时间是否合适由方案预览与老师确认把关。
    if plan.get("kind") == "review":
        return
    progress = plan.get("progress") or {}
    if progress.get("source") == "completed":
        raise CliError(
            "目标日已超过该班总课次，按历史记录推定课程已结束；未写入站点。请核对日期或班级。",
            stage="progress_review")
    if progress.get("needsReview"):
        explicit_ref = bool(args.ref_test_id or args.ref_work_id)
        explicit_questions = bool(str(args.questions or "").strip())
        if args.name is None or not (explicit_questions or explicit_ref):
            raise CliError(
                "目标班课次尚待核对，已停止写入。请先核对进度，"
                "并在同一条 apply 命令里显式给出 --name，以及 --questions 或 "
                "--ref-test-id/--ref-work-id；不要只依赖自动推算。",
                stage="progress_review")


def execute_plan_bundle(client: AscClient, plans: list[dict]) -> dict:
    results: dict[str, dict] = {}
    for plan in plans:
        kind = plan["kind"]
        label = "课堂练习" if kind == "test" else "家庭作业"
        try:
            results[kind] = execute_plan(client, plan)
        except CliError as e:
            msg = f"{label}（{plan.get('name') or ''}）阶段失败：{e}"
            extra = {k: v for k, v in e.payload.items() if k not in ("ok", "error")}
            extra.update({
                "failedKind": kind, "failedName": plan.get("name"),
                "results": results, "partial": bool(results),
            })
            raise CliError(msg, **extra)
    warnings: list[str] = []
    for res in results.values():
        for w in res.get("warnings") or []:
            if w not in warnings:
                warnings.append(w)
    return {"ok": True, "kind": "both", "results": results,
            "warnings": warnings}


def summarize_apply_result(res: dict) -> dict:
    return {
        "ok": res.get("ok", True),
        "kind": res.get("kind"),
        "created": res.get("created"),
        "questionsAdded": res.get("questionsAdded"),
        "readback": res.get("readback"),
        "warnings": res.get("warnings") or [],
    }


def format_apply_bundle(res: dict) -> list[str]:
    lines = ["已布置课堂练习 + 家庭作业"]
    for kind, label in (("test", "课堂练习"), ("work", "家庭作业")):
        sub = (res.get("results") or {}).get(kind)
        if not sub:
            continue
        lines.append(f"")
        lines.append(f"— {label} —")
        lines.extend(format_apply_result(sub))
    return lines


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

def add_kind(p, allow_both: bool = False, allow_review: bool = False):
    help_text = "test/班测/课堂练习/测试 或 work/作业/家庭作业"
    if allow_review:
        help_text += "；review/复习/复习题单=额外复习题单"
    if allow_both:
        help_text += "；both/全部=同时生成课堂练习与作业"
    p.add_argument("--kind", required=True, help=help_text)


def add_assign_args(p):
    add_kind(p, allow_both=True, allow_review=True)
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
    p.add_argument("--test-type", default=None, choices=["OI", "ACM", "IOI"],
                   help="班测类型（默认 OI；--follow-ref-style 可继承参考项；仅在 --kind test 时用）")
    p.add_argument("--follow-ref-style", action="store_true",
                   help="继承所选参考项的名称、描述（班测还含类型）；显式 --name/--describe/--test-type 优先")
    p.add_argument("--allow-duplicate", action="store_true",
                   help="允许同班同类型使用完全相同名称新建（默认阻止）")
    p.add_argument("--visible-start", default=None, help="可见开始，YYYY-MM-DD HH:MM[:SS]")
    p.add_argument("--visible-end", default=None)
    p.add_argument("--answer-start", default=None)
    p.add_argument("--answer-end", default=None)
    p.add_argument("--lesson", type=int, default=None,
                   help="老师口述的目标课次（如 14）；与推算课次不一致时给出冲突提示")
    p.add_argument("--per-lesson", type=int, default=2,
                   help="--kind review 无参考时每讲抽取题数 1~2（默认 2）")
    p.add_argument("--from-history", action="store_true",
                   help="--kind review 跳过同课程参考，直接从本班历史班测/作业每讲抽题")
    p.add_argument("--summary", action="store_true",
                   help="精简输出/JSON：省略落库 payload 模板和逐题完整结构")
    p.add_argument("--json", action="store_true")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="爱思创 · 布置班级课堂练习 / 家庭作业")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("find-class", help="按日期+时间段找班级")
    p.add_argument("--date", required=True)
    p.add_argument("--time", default=None, help="如 13:30-16:30、13:30、上午/下午/晚上/午班/晚班")
    p.add_argument("--keyword", default=None)
    p.add_argument("--lesson", type=int, default=None, help="只保留目标日上第 N 讲的班级")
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
    kind = norm_kind(args.kind, allow_both=True, allow_review=True)
    summary = bool(getattr(args, "summary", False))
    if kind == "both":
        bundle = build_plan_bundle(client, args)
        if not args.apply:
            if summary:
                emit(summarize_plan_bundle(bundle), args.json,
                     format_plan_bundle(bundle, summary=True))
            else:
                emit(bundle, args.json, format_plan_bundle(bundle))
            return 0
        for plan in bundle["plans"]:
            _guard_apply_progress(plan, args)
        result = execute_plan_bundle(client, bundle["plans"])
        if summary:
            compact = {"ok": True, "kind": "both",
                       "results": {k: summarize_apply_result(v)
                                   for k, v in result["results"].items()},
                       "warnings": result.get("warnings") or []}
            emit(compact, args.json, format_apply_bundle(result))
        else:
            emit(result, args.json, format_apply_bundle(result))
        return 0

    plan = build_plan(client, args, kind=kind)
    if not args.apply:
        if summary:
            emit(summarize_plan(plan), args.json,
                 format_plan_summary(plan) if not args.json else [])
        else:
            emit(plan, args.json, format_plan(plan) if not args.json else [])
        return 0
    _guard_apply_progress(plan, args)
    result = execute_plan(client, plan)
    if summary:
        emit(summarize_apply_result(result), args.json,
             format_apply_result(result) if not args.json else [])
    else:
        emit(result, args.json, format_apply_result(result) if not args.json else [])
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
