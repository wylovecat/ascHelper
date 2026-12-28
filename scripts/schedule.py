#!/usr/bin/env python3
"""班级时间匹配 / 课次推算（纯函数，不联网）。

站点班级记录相关字段（见 references/endpoints.md §5.1）：
  startTime  "YYYY-MM-DD"        开班日期（可能为空）
  endTime    "YYYY-MM-DD"        结班日期（经常为 null）
  weeks      '["星期六"]'        上课星期（JSON 字符串；全周 7 个）
  haveTime   "13:30-16:30"       上课时间段，可能是多段 "09:00-12:00|13:30-16:30"
  isDelete / isOver              删除 / 已结
"""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import date, datetime, timedelta

CN_WEEKDAYS = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
_WD_MAP = {
    "一": 0, "1": 0, "二": 1, "2": 1, "三": 2, "3": 2, "四": 3, "4": 3,
    "五": 4, "5": 4, "六": 5, "6": 5, "日": 6, "天": 6, "7": 6,
}


def norm(s) -> str:
    return unicodedata.normalize("NFKC", str(s or "")).strip()


# ---------- 星期 / 时间 ----------

def parse_weekdays(value) -> set[int]:
    """站点 weeks → 星期整数集合（0=周一 … 6=周日）。"""
    if value in (None, ""):
        return set()
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return set()
        try:
            arr = json.loads(text)
        except ValueError:
            arr = re.split(r"[,，、\s]+", text)
    elif isinstance(value, (list, tuple, set)):
        arr = list(value)
    else:
        return set()
    out: set[int] = set()
    for item in arr:
        s = norm(item).replace("星期", "").replace("周", "")
        if s in _WD_MAP:
            out.add(_WD_MAP[s])
    return out


def weekday_cn(d: date) -> str:
    return CN_WEEKDAYS[d.weekday()]


def fmt_clock(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def parse_clock(text: str) -> int | None:
    m = re.fullmatch(r"(\d{1,2})[:：](\d{2})", norm(text))
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 23 or mi > 59:
        return None
    return h * 60 + mi


def parse_time_segments(value) -> list[tuple[int, int]]:
    """haveTime / --time → [(start_min, end_min), ...]，去重保序。"""
    t = norm(value).replace("：", ":").replace("｜", "|")
    for ch in "—–~～":
        t = t.replace(ch, "-")
    t = re.sub(r"\s*-\s*", "-", t)
    out: list[tuple[int, int]] = []
    for part in re.split(r"[|;、,，\s]+", t):
        if not part:
            continue
        m = re.fullmatch(r"(\d{1,2}:\d{2})-(\d{1,2}:\d{2})", part)
        if not m:
            continue
        a, b = parse_clock(m.group(1)), parse_clock(m.group(2))
        if a is None or b is None or b <= a:
            continue
        if (a, b) not in out:
            out.append((a, b))
    return out


# 口语时间段按“班级上课开始时间”落在哪个窗口判断，而不是直接拿区间相交，
# 避免“下午”把 17:20 开始的晚班也算进去。
_NATURAL_TIME = {
    "上午班": (6 * 60, 12 * 60), "上午": (6 * 60, 12 * 60),
    "早上": (6 * 60, 12 * 60), "早晨": (6 * 60, 12 * 60),
    "下午班": (12 * 60, 17 * 60), "下午": (12 * 60, 17 * 60),
    "午后": (12 * 60, 17 * 60), "午班": (12 * 60, 17 * 60),
    "中午": (11 * 60, 14 * 60),
    "晚班": (17 * 60, 24 * 60), "晚上": (17 * 60, 24 * 60),
    "晚间": (17 * 60, 24 * 60), "傍晚": (17 * 60, 24 * 60),
    "白天": (6 * 60, 17 * 60),
}


def parse_time_spec(value) -> dict | None:
    """--time 的解析：接受 "13:30"、"13:30-16:30"、多段，以及“上午/下午/晚上/午班/晚班”。"""
    if not value:
        return None
    text = norm(value).replace("：", ":").replace("｜", "|")
    for ch in "—–~～":
        text = text.replace(ch, "-")
    text = re.sub(r"\s*-\s*", "-", text)
    specs = []
    windows = []
    for part in re.split(r"[|;、,，\s]+", text):
        if not part:
            continue
        m = re.fullmatch(r"(\d{1,2}:\d{2})-(\d{1,2}:\d{2})", part)
        if m:
            a, b = parse_clock(m.group(1)), parse_clock(m.group(2))
            if a is not None and b is not None and b > a:
                specs.append((a, b))
            continue
        a = parse_clock(part)
        if a is not None:
            specs.append((a, None))  # 只给开始时间
            continue
        # 支持“上午”“下午班”等口语词；复合词优先（先匹配更长的词）。
        for label in sorted(_NATURAL_TIME, key=len, reverse=True):
            if part == label:
                windows.append(_NATURAL_TIME[label])
                break
    out = {"segments": specs, "start_windows": windows}
    return out if specs or windows else None


def time_matches(rec_segments: list[tuple[int, int]], spec: dict) -> bool:
    """班级 haveTime 与 --time 的匹配：区间重叠（或开始时间相同）或落在口语时间窗内。"""
    for s, e in spec.get("segments") or []:
        for rs, re_ in rec_segments:
            if e is None:
                if rs == s:
                    return True
            else:
                if rs < e and s < re_:
                    return True
    for a, b in spec.get("start_windows") or []:
        for rs, _re in rec_segments:
            if a <= rs < b:
                return True
    return False


# ---------- 日期 ----------

def parse_date_loose(value) -> date | None:
    t = norm(value)
    if not t:
        return None
    m = re.match(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})", t)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    return None


_REL_WEEKDAY = re.compile(
    r"^(下下|下|本|这)?(?:周|星期)([一二三四五六日天])$")


def _resolve_weekday(text: str, today: date) -> tuple[date | None, str | None, int | None]:
    """解析“周六 / 本周六 / 下周三”：周一为一周起点。返回 (日期, 前缀, 星期)。"""
    m = _REL_WEEKDAY.fullmatch(norm(text))
    if not m:
        return None, None, None
    prefix, day_char = m.group(1), m.group(2)
    wd = _WD_MAP.get(day_char)
    if wd is None:
        return None, None, None
    if prefix is None:
        delta = (wd - today.weekday()) % 7
        return today + timedelta(days=delta), None, wd
    monday = today - timedelta(days=today.weekday())
    if prefix == "下":
        offset = 7
    elif prefix == "下下":
        offset = 14
    else:
        offset = 0
    return monday + timedelta(days=offset + wd), prefix, wd


def date_ambiguity_notes(text: str, resolved: date | None = None,
                         today: date | None = None) -> list[str]:
    """对“周六/下周六/本周六”等口述日期给出歧义或跨年提示（只提示，不改日期）。"""
    t = norm(text)
    today = today or date.today()
    resolved = resolved or parse_user_date(t, today)
    m = _REL_WEEKDAY.fullmatch(t)
    if not m:
        return []
    prefix, day_char = m.group(1), m.group(2)
    wd = _WD_MAP.get(day_char)
    if wd is None or resolved is None:
        return []
    notes: list[str] = []
    wd_cn = CN_WEEKDAYS[wd]
    if prefix is None:
        notes.append(
            f"日期“{t}”未说明本周/下周，按最近即将到来的{wd_cn}解析为 {resolved.isoformat()}；请确认。")
    else:
        nearest = today + timedelta(days=(wd - today.weekday()) % 7)
        if nearest != resolved:
            notes.append(
                f"“{t}”按周一为一周起点解析为 {resolved.isoformat()}；"
                f"最近即将到来的{wd_cn}是 {nearest.isoformat()}，请确认指哪一天。")
    if resolved.year != today.year:
        notes.append(
            f"日期跨年：解析为 {resolved.isoformat()}（今天 {today.isoformat()}），请确认。")
    if prefix in ("本", "这") and resolved < today:
        notes.append(f"“{t}”解析为 {resolved.isoformat()}，已经早于今天 {today.isoformat()}。")
    return notes


def parse_user_date(text: str, today: date | None = None) -> date:
    """--date 的宽松解析：ISO / 2026年12月27日 / 12月27日 / 今天明天后天昨天 / 本周六/下周六。"""
    t = norm(text)
    today = today or date.today()
    rel = {"今天": 0, "明日": 1, "明天": 1, "后天": 2, "昨天": -1}
    if t in rel:
        return today + timedelta(days=rel[t])
    wd_date, _prefix, _wd = _resolve_weekday(t, today)
    if wd_date is not None:
        return wd_date
    d = parse_date_loose(t)
    if d:
        return d
    m = re.fullmatch(r"(\d{1,2})月(\d{1,2})[日号]?", t) or re.fullmatch(r"(\d{1,2})[-/](\d{1,2})", t)
    if m:
        mo, da = int(m.group(1)), int(m.group(2))
        y = today.year
        try:
            cand = date(y, mo, da)
        except ValueError:
            raise ValueError(f"日期不合法：{text}") from None
        # 已经过去很久（> 60 天）就当作明年
        if (today - cand).days > 60:
            cand = date(y + 1, mo, da)
        return cand
    raise ValueError(f"无法解析日期：{text}（请用 YYYY-MM-DD）")


def parse_datetime_arg(text: str) -> datetime:
    t = norm(text)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S",
                "%Y-%m-%dT%H:%M"):
        try:
            return datetime.strptime(t, fmt)
        except ValueError:
            continue
    raise ValueError(f"无法解析时间：{text}（请用 YYYY-MM-DD HH:MM[:SS]）")


def dt_str(d: date, minutes: int) -> str:
    return f"{d.isoformat()} {minutes // 60:02d}:{minutes % 60:02d}:00"


def add_days_at(dt_s: str, days: int, clock: str = "23:59:59") -> str:
    """在某个 'YYYY-MM-DD HH:MM:SS' 上加 N 天，并落到当天 clock。"""
    d = parse_date_loose(dt_s)
    if d is None:
        raise ValueError(f"无法解析时间：{dt_s}")
    d2 = d + timedelta(days=days)
    hh, mm, ss = (int(x) for x in clock.split(":"))
    return f"{d2.isoformat()} {hh:02d}:{mm:02d}:{ss:02d}"


def add_years_at(dt_s: str, years: int) -> str:
    """按自然年顺延，保留月日与时分秒；2 月 29 日遇平年落到 2 月 28 日。"""
    dt = parse_datetime_arg(dt_s)
    try:
        return dt.replace(year=dt.year + int(years)).strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        if dt.month == 2 and dt.day == 29:
            return dt.replace(year=dt.year + int(years), day=28).strftime("%Y-%m-%d %H:%M:%S")
        raise


# ---------- 课表推算 ----------

def session_dates(rec: dict, until: date | None = None, limit_days: int = 400) -> list[date]:
    """按 startTime + weeks 推算出所有上课日期（截止 until，不做节假日排除）。"""
    start = parse_date_loose(rec.get("startTime"))
    wd = parse_weekdays(rec.get("weeks"))
    if not start or not wd:
        return []
    stop = until or (start + timedelta(days=limit_days))
    if stop < start:
        return []
    out: list[date] = []
    for i in range((stop - start).days + 1):
        d = start + timedelta(days=i)
        if d.weekday() in wd:
            out.append(d)
    return out


def lesson_number(rec: dict, d: date) -> int | None:
    """d 是（按课表推算的）第几次课；不在课表范围返回 None。"""
    start = parse_date_loose(rec.get("startTime"))
    if not start or d < start:
        return None
    dates = session_dates(rec, until=d)
    return len(dates) or None


def nth_session_date(rec: dict, n: int) -> date | None:
    if not n or n < 1:
        return None
    start = parse_date_loose(rec.get("startTime"))
    wd = parse_weekdays(rec.get("weeks"))
    if not start or not wd:
        return None
    got = 0
    for i in range(0, 800):
        d = start + timedelta(days=i)
        if d.weekday() in wd:
            got += 1
            if got == n:
                return d
    return None


def next_session_after(rec: dict, d: date) -> date | None:
    start = parse_date_loose(rec.get("startTime"))
    wd = parse_weekdays(rec.get("weeks"))
    if not start or not wd:
        return None
    base = max(start, d + timedelta(days=1))
    for i in range(0, 400):
        x = base + timedelta(days=i)
        if x.weekday() in wd:
            return x
    return None


def nearest_session_date(rec: dict, d: date, max_days: int = 7) -> date | None:
    """离 d 最近的上课日（±max_days）；等距时取之后的一天。"""
    start = parse_date_loose(rec.get("startTime"))
    end = parse_date_loose(rec.get("endTime"))
    wd = parse_weekdays(rec.get("weeks"))
    if not start or not wd:
        return None
    cands: list[date] = []
    for offset in range(-max_days, max_days + 1):
        x = d + timedelta(days=offset)
        if x < start or (end and x > end):
            continue
        if x.weekday() in wd:
            cands.append(x)
    if not cands:
        return None
    return min(cands, key=lambda x: (abs((x - d).days), 0 if x >= d else 1, x))


def estimate_progress(rec: dict, d: date, tests: list | None = None,
                      works: list | None = None) -> dict:
    """估算目标日实际课次。

    自然周历只作名义值。教师通常会在上课日前后建班测/作业，名称里的
    ``NN_主题`` 可以证明实际已上到的课次：取最大已见编号及其最晚记录日期，
    吸附到最近上课日作为锚点，再按上课星期计算到目标日新增的课次。

    没有证据且名义课次超过 classroomNum 上限时返回 needsReview=True，
    不把课程直接判为已结束，也不猜成最后一讲。
    """
    nominal = lesson_number(rec, d)
    total = lesson_total(rec)
    observed: list[tuple[int, date | None]] = []
    sources = ((tests, "testName"), (works, "workName"))
    for items, name_key in sources:
        for it in items or []:
            if not isinstance(it, dict):
                continue
            n = lesson_no_from_name(it.get(name_key))
            if not n or (total and n > total):
                continue
            created = parse_date_loose(it.get("createTime"))
            if created and created > d:
                continue  # 回看较早日期时，不采用之后才创建的记录
            observed.append((n, created))

    base = {
        "lessonNo": None,
        "source": "unresolved",
        "nominalLessonNo": nominal,
        "declaredTotal": total,
        "observedMaxLessonNo": None,
        "evidenceDate": None,
        "anchorDate": None,
        "needsReview": False,
    }
    if observed:
        max_n = max(n for n, _ in observed)
        dates = [dt for n, dt in observed if n == max_n and dt is not None]
        max_date = max(dates) if dates else None
        anchor = nearest_session_date(rec, max_date) if max_date else None
        base.update({
            "observedMaxLessonNo": max_n,
            "evidenceDate": max_date.isoformat() if max_date else None,
            "anchorDate": anchor.isoformat() if anchor else None,
        })
        if anchor and d >= anchor:
            delta = sum(1 for x in session_dates(rec, until=d) if x > anchor)
            est = max_n + delta
            base["lessonNo"] = est
            base["source"] = "completed" if total and est > total else "records"
            return base
        # 历史记录日期无法可靠定位时不把旧的周历值冒充校正结果。
        base["needsReview"] = True
        return base

    if nominal is not None and not (total and nominal > total):
        base.update({"lessonNo": nominal, "source": "calendar"})
        return base
    if nominal is not None:
        base["needsReview"] = True
    return base


# ---------- 班级匹配 ----------

def _is_truthy(v) -> bool:
    return v in (1, True, "1", "true", "True")


def class_name(rec: dict) -> str:
    return norm(rec.get("classroomName") or rec.get("className") or "")


def class_has_schedule(rec: dict) -> bool:
    return bool(parse_weekdays(rec.get("weeks")) and parse_time_segments(rec.get("haveTime")))


def lesson_total(rec: dict) -> int | None:
    """班级总课次：classroomNum 实测是 [1..N] 的列表（也可能是 JSON 串/整数）。"""
    v = rec.get("classroomNum")
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            nums = [int(x) for x in re.findall(r"\d+", v)]
            return max(nums) if nums else None
    if isinstance(v, (list, tuple)):
        nums = []
        for x in v:
            try:
                nums.append(int(x))
            except (TypeError, ValueError):
                pass
        return max(nums) if nums else None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return int(v)
    return None


def match_class(rec: dict, d: date, time_spec: dict | None = None,
                keyword: str = "", allow_overrun: bool = False) -> tuple[bool, str]:
    """按日期(+可选时间段+关键词)匹配班级。返回 (是否命中, 原因)。"""
    if _is_truthy(rec.get("isDelete")):
        return False, "已删除"
    name = class_name(rec)
    kw = norm(keyword)
    if kw and kw not in name and kw != str(rec.get("id")):
        return False, "关键词不匹配"
    start = parse_date_loose(rec.get("startTime"))
    end = parse_date_loose(rec.get("endTime"))
    if start and d < start:
        return False, f"未开班（{start} 开班）"
    if end and d > end:
        return False, f"已结班（{end}）"
    wd = parse_weekdays(rec.get("weeks"))
    if wd and d.weekday() not in wd:
        return False, "星期不匹配"
    if wd and start:
        n = lesson_number(rec, d)
        total = lesson_total(rec)
        if total and n and n > total and not allow_overrun:
            return False, f"课程已结束（共 {total} 次课）"
    if time_spec:
        segs = parse_time_segments(rec.get("haveTime"))
        if not segs:
            return False, "未填上课时间"
        if not time_matches(segs, time_spec):
            return False, "时间段不匹配"
    return True, "命中"


def match_classes(records: list[dict], d: date, time_spec: dict | None = None,
                  keyword: str = "", allow_overrun: bool = False) -> list[dict]:
    out = []
    for rec in records:
        ok, reason = match_class(rec, d, time_spec, keyword, allow_overrun=allow_overrun)
        if ok:
            item = dict(rec)
            n = lesson_number(rec, d)
            total = lesson_total(rec)
            item["_lesson_no"] = n
            item["_overrun"] = bool(total and n and n > total)
            item["_weekday"] = weekday_cn(d)
            out.append(item)
    return out


def schedule_text(rec: dict) -> str:
    segs = parse_time_segments(rec.get("haveTime"))
    return "、".join(f"{fmt_clock(a)}-{fmt_clock(b)}" for a, b in segs) or "—"


def weeks_text(rec: dict) -> str:
    wd = sorted(parse_weekdays(rec.get("weeks")))
    return "、".join(CN_WEEKDAYS[x].replace("星期", "周") for x in wd) or "—"


_SLOT_SUFFIX = re.compile(
    r"[（(]?\s*(?:周[一二三四五六日天]|星期[一二三四五六日天])\s*[)）]?\s*班?\s*$")
_NUM_CLASS_SUFFIX = re.compile(
    r"[（(]?\s*(?:[0-9]{1,2}|[一二三四五六七八九十]{1,2})\s*[)）]?\s*班\s*$")


def course_key(name) -> str:
    """同课程比较键：去掉末尾的 周X班 / N班 等排班槽位，去掉空白。"""
    s = norm(name)
    s2 = _SLOT_SUFFIX.sub("", s).strip()
    if not s2:  # 整个名字就是个“周六班”，别清空
        s2 = s
    s3 = _NUM_CLASS_SUFFIX.sub("", s2).strip()
    if not s3:
        s3 = s2
    return re.sub(r"\s+", "", s3)


def same_course(a: dict, b: dict) -> bool:
    """同课程判定：班级全名相同，或去掉 周X班/N班 排班后缀后相同。"""
    na, nb = class_name(a), class_name(b)
    if not na or not nb:
        return False
    return na == nb or course_key(na) == course_key(nb)


# ---------- 名称里的课次编号（精简自 teacherHelper/app/lesson_match.py） ----------

_CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _cn_num(text: str) -> int | None:
    if text.isdigit():
        return int(text)
    if "十" not in text:
        return _CN_DIGITS.get(text) if len(text) == 1 else None
    head, _, tail = text.partition("十")
    if "十" in tail:
        return None
    tens = _CN_DIGITS.get(head) if head else 1
    ones = _CN_DIGITS.get(tail) if tail else 0
    if tens is None or ones is None:
        return None
    return tens * 10 + ones


_NUM = r"([0-9]{1,3}|[零〇一二两三四五六七八九十]{1,3})"
_LESSON_PATTERNS = [
    re.compile(r"^第\s*" + _NUM + r"\s*(?:次课|课时|课|讲|节|章|周|次)"),
    re.compile(r"^(?:课后|作业|练习|测验|测试|课堂|复习|巩固|拓展|"
               r"课堂练习|课堂小测|课堂测试|课后作业|课后练习|家庭作业|家庭练习|"
               r"随堂练习|课后习题|Lesson|Unit|Chapter|Ch|Day|Week|No)\s*[.、:_\-—]?\s*" + _NUM, re.I),
    re.compile(r"^[A-Za-z]{1,3}[-_ ]?(?:课后|作业|练习|测验|测试)\s*[.、:_\-—]?\s*" + _NUM),
    re.compile(r"^L\s*([0-9]{1,3})(?=\D|$)", re.I),
    re.compile(r"^([0-9]{1,3})\s*(?:课后|作业|练习|测验|测试)"),
    re.compile(r"^([0-9]{1,3})\s*课(?!程)"),
    re.compile(r"^([0-9]{1,3})\s*(?=[.、:_\-—(\[【]|$)"),
]
_TAIL_KEYWORD = re.compile(r"(?<!真题)(?:练习|作业|测试|测验)\s*([0-9]{1,3})\s*$")
_TAIL_UNDERSCORE = re.compile(r"_([0-9]{1,2})\s*$")


def lesson_no_from_name(name: str) -> int | None:
    """从班测/作业名称里认课次编号（只做参考匹配用，不可靠时返回 None）。"""
    text = norm(name)
    if not text:
        return None
    for i, rx in enumerate(_LESSON_PATTERNS):
        m = rx.match(text)
        if m:
            n = _cn_num(m.group(1))
            if n and 1 <= n <= 200:
                return n
    m = _TAIL_KEYWORD.search(text) or _TAIL_UNDERSCORE.search(text)
    if m:
        n = int(m.group(1))
        return n if 1 <= n <= 200 else None
    return None
