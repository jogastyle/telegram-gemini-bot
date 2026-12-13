# ============================================================
# DTR MAINPURI BOT — src_api_webhook.py
# Part 1/10: Imports, Config, IST Helpers, Migration, Helpers
# ============================================================

import os, re, time, json, telebot, urllib.parse, calendar, random
from datetime import datetime, timedelta, timezone
from groq import Groq
from pymongo import MongoClient
from flask import Flask, request
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

# ==================== ENV & CONSTANTS ====================

BOT_TOKEN = os.environ.get("BOT_TOKEN")
GROQ_KEY = os.environ.get("GROQ_KEY")
MONGO_URL = os.environ.get("MONGO_URL")

BOT_USERNAME = "@DTR_Mainpuri_Bot"
IST = 5 * 3600 + 30 * 60
IST_TZ = timezone(timedelta(hours=5, minutes=30))

ADMIN_USERNAMES = ["AkashV47"]
ADMIN_USER_IDS = [6426621377]  # Apna Telegram user ID yahan daal sakte ho (optional, reliability ke liye)

PERMS = {
    "graphs": (True, True), "projections": (True, True), "performance": (True, True),
    "weekly_summary": (True, True), "compare": (True, False), "custom_report": (True, True),
    "menu": (True, True), "target_set": (True, False),
    "working_hours": (True, False), "stock_threshold": (True, False),
    "stock_check": (True, True), "target_status": (True, False),
    "peak_hours": (True, False), "distributors": (True, True),
}

MOTIVATION_THEMES = [
    "teamwork aur ekta", "mehnat aur lagan", "kabhi haar nahi maanna",
    "safalta aur tarakki", "consistency aur sabr", "himmat aur sahas",
    "galtiyon se seekhna", "chhote kadam bade sapne", "positive soch",
    "ek dusre ki madad", "focus aur anushasan", "samay ka sahi upyog",
    "netritva aur zimmedari", "vishwas aur imaandari", "naye din ki shuruat",
    "khushi aur safalta", "doston ka saath", "mann lagakar kaam",
    "himmat se aage badhna", "sapne dekhna aur pura karna"
]

# ==================== DEFAULT VALUES ====================

DEFAULT_SR_GROUPS = ["-5276657355", "-5578221329", "-5474470195", "-5327059513"]
DEFAULT_REPORT_GROUPS = ["-1004368616206"]
DEFAULT_MAIN_GROUP = "-1004368616206"
DEFAULT_NEW_GROUP = "-1005853741810"  # inactive, ready

DEFAULT_MSISDN_MAP = {
    "9997389467": "Uday Comm Agr",
    "7895110381": "Maa Vaishno Telecom"
}

CHART_COLORS = ["#2196F3", "#F44336", "#4CAF50", "#FF9800", "#9C27B0", "#00BCD4"]
CHART_EMOJIS = ["🔵", "🔴", "🟢", "🟠", "🟣", "🔷"]

DIST_PRIORITY = {
    "uday comm agr": (0, "🔵"),
    "maa vaishno telecom": (1, "🔴"),
}

# ==================== TELEGRAM / GROQ / MONGO ====================

bot = telebot.TeleBot(BOT_TOKEN, threaded=False)
client = Groq(api_key=GROQ_KEY)
_db = None

def get_db():
    global _db
    if _db is None:
        _db = MongoClient(MONGO_URL, serverSelectionTimeoutMS=5000)
    return _db["telegram_bot"]["reports"]

app = Flask(__name__)

# ==================== IST TIME HELPERS (VERCEL SAFE) ====================

def now_ist():
    return datetime.now(IST_TZ)

def today_ist():
    return now_ist().date()

def ts_to_ist(ts):
    return datetime.fromtimestamp(ts, tz=IST_TZ)

def day_start_ts(d):
    return datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=IST_TZ).timestamp()

def day_end_ts(d):
    return datetime(d.year, d.month, d.day, 23, 59, 59, 999999, tzinfo=IST_TZ).timestamp()

def ts_str(ts):
    return ts_to_ist(ts).strftime("%Y-%m-%d %H:%M")

def today_str():
    return now_ist().strftime("%Y-%m-%d")

def yest_str():
    return (now_ist() - timedelta(days=1)).strftime("%Y-%m-%d")

# ==================== SETTINGS HELPERS ====================

def get_settings():
    return get_db().find_one({"_id": "settings"}) or {}

def upd_setting(k, v):
    get_db().update_one({"_id": "settings"}, {"$set": {k: v}}, upsert=True)

def get_sr_groups():
    s = get_settings()
    groups = s.get("sr_groups")
    if groups is None:
        upd_setting("sr_groups", DEFAULT_SR_GROUPS)
        return list(DEFAULT_SR_GROUPS)
    return groups

def add_sr_group(gid):
    groups = get_sr_groups()
    if gid not in groups:
        groups.append(gid)
        upd_setting("sr_groups", groups)
        return True
    return False

def remove_sr_group(gid):
    groups = get_sr_groups()
    if gid in groups:
        groups.remove(gid)
        upd_setting("sr_groups", groups)
        return True
    return False

def sr_ai_enabled():
    return get_settings().get("sr_ai_enabled", False)

def set_sr_ai(state):
    upd_setting("sr_ai_enabled", state)

def send_to_sr_groups(msg):
    for gid in get_sr_groups():
        try:
            bot.send_message(gid, msg)
        except Exception as e:
            print(f"SR send error to {gid}: {e}")

def get_wh():
    s = get_settings()
    return s.get("wh_start", 7.0), s.get("wh_end", 19.0)

def set_wh(a, b):
    get_db().update_one({"_id": "settings"}, {"$set": {"wh_start": a, "wh_end": b}}, upsert=True)

def is_admin(uid, uname):
    if uid in ADMIN_USER_IDS:
        return True
    if uname and uname.lstrip("@").lower() in [a.lower().lstrip("@") for a in ADMIN_USERNAMES]:
        return True
    return False

def is_known_user(uid):
    return get_db().find_one({"_id": f"user_{uid}"}) is not None

def add_known_user(uid, uname, fname):
    get_db().update_one(
        {"_id": f"user_{uid}"},
        {"$set": {"uid": uid, "username": uname, "fname": fname, "added": time.time()}},
        upsert=True
    )

def check_perm(key, adm):
    if key not in PERMS:
        return True
    return PERMS[key][0] if adm else PERMS[key][1]

# ==================== GROUP HELPERS ====================

def get_report_groups():
    s = get_settings()
    g = s.get("report_groups")
    if g is None:
        return list(DEFAULT_REPORT_GROUPS)
    return g

def add_report_group(gid):
    gid = str(gid).strip()
    if not gid.startswith("-"):
        return False
    groups = get_report_groups()
    if gid in groups:
        return False
    groups.append(gid)
    upd_setting("report_groups", groups)
    return True

def remove_report_group(gid):
    gid = str(gid).strip()
    groups = get_report_groups()
    if gid not in groups:
        return False
    groups.remove(gid)
    upd_setting("report_groups", groups)
    return True

def is_report_group(chat_id):
    return str(chat_id) in get_report_groups()

def get_main_group_id():
    s = get_settings()
    return s.get("main_group_id") or DEFAULT_MAIN_GROUP

def set_main_group(gid):
    upd_setting("main_group_id", str(gid).strip())

def get_new_group_id():
    s = get_settings()
    return s.get("new_group_id") or DEFAULT_NEW_GROUP

# ==================== MSISDN HELPERS ====================

def get_msisdn_map():
    s = get_settings()
    m = s.get("msisdn_map")
    if m is None:
        return dict(DEFAULT_MSISDN_MAP)
    return m

def set_msisdn(msisdn, dist_name):
    msisdn = str(msisdn).strip()
    m = get_msisdn_map()
    m[msisdn] = dist_name
    upd_setting("msisdn_map", m)

def unset_msisdn(msisdn):
    msisdn = str(msisdn).strip()
    m = get_msisdn_map()
    if msisdn in m:
        del m[msisdn]
        upd_setting("msisdn_map", m)
        return True
    return False

# ==================== DISTRIBUTOR NAME HELPERS ====================

def normalize_name(n):
    if not n:
        return ""
    n = n.strip().lower()
    n = re.sub(r'\s+', ' ', n)
    n = re.sub(r'[.]+\s*$', '', n)
    return n.strip()

def short_name(full_name):
    if not full_name:
        return ""
    words = re.split(r'\s+', full_name.strip())
    words = [w for w in words if w]
    if not words:
        return ""
    if len(words) == 1:
        w = re.sub(r'[^A-Za-z0-9]', '', words[0])
        return w[:2].lower() if w else ""
    first = re.sub(r'[^A-Za-z0-9]', '', words[0])
    last = re.sub(r'[^A-Za-z0-9]', '', words[-1])
    s = (first[:1] + last[:1]).lower()
    return s if s else ""

def sanitize_key(name):
    n = normalize_name(name)
    n = re.sub(r'[^a-z0-9]+', '_', n)
    return n.strip('_')

_dist_pattern_cache = {"pattern": None, "names": None}

def invalidate_dist_cache():
    global _dist_pattern_cache
    _dist_pattern_cache["pattern"] = None
    _dist_pattern_cache["names"] = None

def _known_dist_names(days=90):
    db = get_db()
    cutoff = time.time() - (days * 86400)
    names = set()
    for r in db.find({"timestamp": {"$gte": cutoff}, "text": {"$regex": "FTA MNP|FTD"}}):
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if p:
            for n in p.get("distributors", {}).keys():
                names.add(n)
    return names

def sort_dists(names):
    def _key(n):
        norm = normalize_name(n)
        if norm in DIST_PRIORITY:
            return (DIST_PRIORITY[norm][0], norm)
        return (2, norm)
    return sorted(names, key=_key)

def get_dist_emoji(name):
    norm = normalize_name(name)
    if norm in DIST_PRIORITY:
        return DIST_PRIORITY[norm][1]
    names = _dist_pattern_cache.get("names")
    if names is None:
        names = _known_dist_names()
        _dist_pattern_cache["names"] = names
    others = sorted({normalize_name(n) for n in names if normalize_name(n) not in DIST_PRIORITY})
    extra_emojis = CHART_EMOJIS[2:]
    if norm in others:
        return extra_emojis[others.index(norm) % len(extra_emojis)]
    return "🔹"

def get_display_name(norm):
    norm_l = normalize_name(norm)
    names = _dist_pattern_cache.get("names")
    if names is None:
        names = _known_dist_names()
        _dist_pattern_cache["names"] = names
    for n in names:
        if normalize_name(n) == norm_l:
            return n
    return norm.title()

def get_dist_short_map():
    names = _known_dist_names()
    short_to_full = {}
    collisions = {}
    for name in sorted(names):
        sn = short_name(name)
        if not sn:
            continue
        if sn in short_to_full and short_to_full[sn] != name:
            collisions.setdefault(sn, [short_to_full[sn]]).append(name)
        else:
            short_to_full[sn] = name
    for sn, names_list in collisions.items():
        short_to_full.pop(sn, None)
        for i, nm in enumerate(names_list, 1):
            short_to_full[f"{sn}{i}"] = nm
    return short_to_full

def resolve_dist_name(text_token):
    if not text_token:
        return None, "❌ Naam khali hai."
    tok = normalize_name(text_token)
    if not tok:
        return None, "❌ Naam khali hai."
    if tok == "uday":
        return "Uday Comm Agr", None
    if tok == "mv":
        return "Maa Vaishno Telecom", None
    smap = get_dist_short_map()
    if tok in smap:
        return smap[tok], None
    known = _known_dist_names()
    for n in known:
        if normalize_name(n) == tok:
            return n, None
    matches = [n for n in known if normalize_name(n).startswith(tok)]
    if len(matches) == 1:
        return matches[0], None
    if len(matches) > 1:
        return None, "⚠️ Ye naam multiple distributors se match karta hai:\n" + \
                     "\n".join(f"• {m}" for m in matches[:5])
    return None, f"❌ '{text_token}' koi distributor se match nahi hua."

def get_dist_pattern():
    global _dist_pattern_cache
    if _dist_pattern_cache["pattern"] is not None:
        return _dist_pattern_cache["pattern"]
    names = _known_dist_names()
    names.add("Uday Comm Agr")
    names.add("Maa Vaishno Telecom")
    smap = get_dist_short_map()
    all_tokens = {normalize_name(n) for n in names} | {t.lower() for t in smap.keys()}
    all_tokens.add("uday")
    all_tokens.add("mv")
    tokens_sorted = sorted([t for t in all_tokens if t], key=len, reverse=True)
    escaped = [re.escape(t) for t in tokens_sorted]
    # Non-capturing group taaki parent regex ke group(2) shift na ho
    pattern = r'\b(?:' + '|'.join(escaped) + r')\b'
    _dist_pattern_cache["pattern"] = pattern
    _dist_pattern_cache["names"] = names
    return pattern

# ==================== NEW NAME DETECTION ====================

def _seen_names_set():
    db = get_db()
    seen = set()
    for r in db.find({"text": {"$regex": "FTA MNP|FTD"}}):
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if p:
            for n in p.get("distributors", {}).keys():
                seen.add(normalize_name(n))
    return seen

def detect_new_names(distributors_dict):
    if not distributors_dict:
        return []
    seen = _seen_names_set()
    return [n for n in distributors_dict.keys() if normalize_name(n) not in seen]

def notify_new_names(new_names):
    if not new_names:
        return
    targets = set(ADMIN_USER_IDS)
    if ADMIN_USERNAMES:
        db = get_db()
        for un in ADMIN_USERNAMES:
            u = db.find_one({"username": un.lstrip("@")})
            if u and u.get("uid"):
                targets.add(u["uid"])
    for nid in targets:
        for nm in new_names:
            sn = short_name(nm)
            msg = (
                f"🆕 Naya naam detected: \"{nm}\"\n"
                f"📝 Short: `{sn}`\n"
                f"✅ Report save ho gayi.\n\n"
                f"Target set karne ke liye:\n"
                f"   `{sn} tgt 100`"
            )
            try:
                bot.send_message(nid, msg, parse_mode="Markdown")
            except Exception as e:
                print(f"[NEWNAME DM FAIL] {nid}: {e}")

# ==================== MIGRATION ====================

def _migrate_settings():
    db = get_db()
    s = db.find_one({"_id": "settings"}) or {}
    upd = {}
    if "report_groups" not in s:
        upd["report_groups"] = DEFAULT_REPORT_GROUPS
    if "main_group_id" not in s:
        upd["main_group_id"] = DEFAULT_MAIN_GROUP
    if "new_group_id" not in s:
        upd["new_group_id"] = DEFAULT_NEW_GROUP
    if "msisdn_map" not in s:
        upd["msisdn_map"] = dict(DEFAULT_MSISDN_MAP)
    _tm = [
        ("target_day_uday", "target_day_uday_comm_agr"),
        ("target_week_uday", "target_week_uday_comm_agr"),
        ("target_month_uday", "target_month_uday_comm_agr"),
    ]
    for old_k, new_k in _tm:
        v = s.get(old_k)
        if v and not s.get(new_k):
            upd[new_k] = v
    if upd:
        db.update_one({"_id": "settings"}, {"$set": upd}, upsert=True)
        print(f"[MIGRATION] Applied {len(upd)} setting(s): {list(upd.keys())}")

try:
    _migrate_settings()
except Exception as _me:
    print(f"[MIGRATION ERROR] {_me}")

# ==================== UPDATED save_mnp ====================

def save_mnp(t, ts):
    p = parse_mnp(t)
    if not p:
        return
    # Insert se PEHLE naye naam check karo warna DB me already mil jayenge
    try:
        new_names = detect_new_names(p.get("distributors", {}))
    except Exception as e:
        print(f"[NEWNAME DETECT ERR] {e}")
        new_names = []
    get_db().insert_one({"text": t, "timestamp": ts, "date_str": ts_str(ts), "parsed": p})
    if new_names:
        invalidate_dist_cache()
        try:
            notify_new_names(new_names)
        except Exception as e:
            print(f"[NEWNAME NOTIFY ERR] {e}")

# ==================== PART 1 END ====================
# ============================================================
# Part 2/10: Parsing Functions + cmp_text + daily_data
# ============================================================

# ==================== PARSING ====================

DIST_P = re.compile(r'Dist\s+([\w\s&.\-\'()/@]+?)\s*-\s*\((\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)\s*/\s*\((\d+)\)')
TOT_P = re.compile(r'^Total\s*-\s*\((\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)\s*/\s*\((\d+)\)', re.M)
TIME_P = re.compile(r'till\s+(\d{1,2})[:\.](\d{2})')
BAL_P = re.compile(r'(\d{10})\s*/\s*(\d+)\s*/\s*(\d+)\s*/\s*([\d\.]+)')

MON = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
       "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}

def parse_mnp(t):
    if not t or ("FTA MNP" not in t and "FTD" not in t):
        return None
    dists = {}
    for m in DIST_P.finditer(t):
        name = m.group(1).strip()
        dists[name] = {
            "jio": int(m.group(2)),
            "vi": int(m.group(3)),
            "other": int(m.group(4)),
            "total": int(m.group(5))
        }
    total = None
    tm = TOT_P.search(t)
    if tm:
        total = {
            "jio": int(tm.group(1)),
            "vi": int(tm.group(2)),
            "other": int(tm.group(3)),
            "total": int(tm.group(4))
        }
    if not dists and not total:
        return None
    rtm = TIME_P.search(t)
    rtime = f"{int(rtm.group(1)):02d}:{rtm.group(2)}" if rtm else None
    return {"distributors": dists, "total": total, "report_time": rtime}

def is_balance_report(t):
    if not t:
        return False
    tl = t.lower()
    if "distributor balance report" in tl:
        return True
    if "balance report" in tl and "msisdn" in tl:
        return True
    if "distributor balance" in tl and "stock days" in tl:
        return True
    return False

def parse_bal(t):
    if not t or not is_balance_report(t):
        return None
    items = [{"msisdn": m.group(1), "balance": int(m.group(2)),
              "sale_lakh": int(m.group(3)), "stock_days": float(m.group(4))}
             for m in BAL_P.finditer(t)]
    return {"items": items} if items else None

def save_bal(t, ts):
    p = parse_bal(t)
    if not p:
        return None
    get_db().insert_one({"text": t, "timestamp": ts, "date_str": ts_str(ts),
                         "type": "balance", "parsed": p})
    return p

# ==================== COMPARISON ====================

def cmp_text(r1, r2, l1="Pehle", l2="Ab"):
    p1 = r1.get("parsed") or parse_mnp(r1.get("text", ""))
    p2 = r2.get("parsed") or parse_mnp(r2.get("text", ""))
    if not p1 or not p2:
        return "Reports parse nahi ho paayi."
    all_names = sort_dists(set(p1["distributors"].keys()) | set(p2["distributors"].keys()))
    a_tot = (p1["total"] or {}).get("total", 0)
    b_tot = (p2["total"] or {}).get("total", 0)
    tot_diff = b_tot - a_tot

    lines = [
        "📊 MNP Comparison",
        "",
        f"{l1}: {r1.get('date_str','')} (till {p1.get('report_time','?')})",
        f"{l2}: {r2.get('date_str','')} (till {p2.get('report_time','?')})",
        "",
        "⚖️ Comparison:",
    ]
    for d in all_names:
        a = p1["distributors"].get(d, {}).get("total", 0)
        b = p2["distributors"].get(d, {}).get("total", 0)
        diff = b - a
        lines.append(f"{get_dist_emoji(d)} {d}: {a} → {b} ({'+' if diff >= 0 else ''}{diff})")
    lines.append(f"🎯 Total: {a_tot} → {b_tot} ({'+' if tot_diff >= 0 else ''}{tot_diff})")
    return "\n".join(lines)

# ==================== DAILY DATA (DYNAMIC NAMES) ====================

def daily_data(days=7, mtd=False):
    today = today_ist()
    if mtd:
        start_d = today.replace(day=1)
        days_count = today.day
    else:
        start_d = today - timedelta(days=days - 1)
        days_count = days
    utc0 = day_start_ts(start_d)
    reps = list(get_db().find({"timestamp": {"$gte": utc0}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))

    last = {}
    for r in reps:
        d = ts_to_ist(r["timestamp"]).strftime("%Y-%m-%d")
        last[d] = r

    labels = []
    dates = []
    for i in range(days_count - 1, -1, -1):
        d = today - timedelta(days=i)
        labels.append(d.strftime("%d %b"))
        dates.append(d.strftime("%Y-%m-%d"))

    name_map = {}
    for k in dates:
        r = last.get(k)
        if not r:
            continue
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if p:
            for n in p.get("distributors", {}).keys():
                norm = normalize_name(n)
                name_map[norm] = n.strip()

    per_name = {norm: [] for norm in name_map}
    total_series = []
    dist_totals = {}

    for k in dates:
        r = last.get(k)
        if not r:
            for norm in name_map:
                per_name[norm].append(0)
            total_series.append(0)
            continue
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if not p:
            for norm in name_map:
                per_name[norm].append(0)
            total_series.append(0)
            continue

        day_data = {}
        for n, v in p.get("distributors", {}).items():
            norm = normalize_name(n)
            day_data[norm] = day_data.get(norm, 0) + v.get("total", 0)

        for norm in name_map:
            v = day_data.get(norm, 0)
            per_name[norm].append(v)
            if v:
                dist_totals[norm] = dist_totals.get(norm, 0) + v

        total_series.append((p.get("total") or {}).get("total", 0))

    return {
        "labels": labels,
        "dates": dates,
        "per_name": per_name,
        "total": total_series,
        "dist_totals": dist_totals,
        "names": sort_dists(name_map.keys()),
        "display_names": name_map
    }

# ==================== PART 2 END ====================
# ============================================================
# Part 3/10: MOM + Growth + Custom Range (Clean Format)
# ============================================================

def mom_compare():
    today = today_ist()
    cur_start = today.replace(day=1)
    cur_end = today
    if today.month == 1:
        lmy, lmm = today.year - 1, 12
    else:
        lmy, lmm = today.year, today.month - 1
    last_month_days = calendar.monthrange(lmy, lmm)[1]
    last_day = min(today.day, last_month_days)
    last_start = datetime(lmy, lmm, 1).date()
    last_end = datetime(lmy, lmm, last_day).date()

    def get_period_data(sd, ed):
        us = day_start_ts(sd)
        ue = day_end_ts(ed)
        reps = list(get_db().find({"timestamp": {"$gte": us, "$lte": ue}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
        daily = {}
        for r in reps:
            daily[ts_to_ist(r["timestamp"]).strftime("%Y-%m-%d")] = r
        per_name = {}
        total = 0
        for r in daily.values():
            p = r.get("parsed") or parse_mnp(r.get("text", ""))
            if not p:
                continue
            for n, v in p.get("distributors", {}).items():
                per_name[n] = per_name.get(n, 0) + v.get("total", 0)
            total += (p.get("total") or {}).get("total", 0)
        return per_name, total

    cur_names, cur_total = get_period_data(cur_start, cur_end)
    last_names, last_total = get_period_data(last_start, last_end)

    lines = [f"📊 Month-over-Month ({today.day} din)", ""]
    lines.append(f"Is mahine ({cur_start.strftime('%d %b')} - {cur_end.strftime('%d %b')}):")
    if cur_names:
        for n in sort_dists(cur_names.keys()):
            lines.append(f"{get_dist_emoji(n)} {n}: {cur_names[n]}")
    else:
        lines.append("  (koi data nahi)")
    lines.append(f"🎯 Total: {cur_total}")
    lines.append("")
    lines.append(f"Pichhle mahine ({last_start.strftime('%d %b')} - {last_end.strftime('%d %b')}):")
    if last_names:
        for n in sort_dists(last_names.keys()):
            lines.append(f"{get_dist_emoji(n)} {n}: {last_names[n]}")
    else:
        lines.append("  (koi data nahi)")
    lines.append(f"🎯 Total: {last_total}")
    lines.append("")
    lines.append("📊 Growth:")
    all_names = sort_dists(set(cur_names.keys()) | set(last_names.keys()))
    matched_any = False
    for n in all_names:
        cv = cur_names.get(n, 0)
        lv = last_names.get(n, 0)
        if n in cur_names and n in last_names:
            matched_any = True
            diff = cv - lv
            pct = int(diff / lv * 100) if lv else 0
            arrow = "📈" if diff >= 0 else "📉"
            lines.append(f"{get_dist_emoji(n)} {n}: {'+' if pct >= 0 else ''}{pct}% ({'+' if diff >= 0 else ''}{diff}) {arrow}")
        elif n in cur_names:
            lines.append(f"{get_dist_emoji(n)} {n}: Naya (pichhle mahine data nahi)")
        else:
            lines.append(f"{get_dist_emoji(n)} {n}: Is mahine data nahi")

    if last_total > 0 and matched_any:
        tot_diff = cur_total - last_total
        g = int(tot_diff / last_total * 100)
        arrow = "📈" if tot_diff >= 0 else "📉"
        lines.append("")
        lines.append(f"{arrow} Total Growth: {'+' if g >= 0 else ''}{g}% ({'+' if tot_diff >= 0 else ''}{tot_diff})")
    elif last_total > 0:
        lines.append("")
        lines.append("⚠️ Total growth calculate nahi ho sakta (naam mismatch).")
    return "\n".join(lines)


def custom_range(sd, ed):
    try:
        s = day_start_ts(sd)
        e = day_end_ts(ed)
    except Exception:
        return "❌ Date galat hai."
    if ed < sd:
        return "❌ End date start se pehle hai."
    reps = list(get_db().find({"timestamp": {"$gte": s, "$lte": e}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
    if not reps:
        return f"❌ {sd.strftime('%d %b')} se {ed.strftime('%d %b')} tak koi report nahi."
    daily = {}
    for r in reps:
        daily[ts_to_ist(r["timestamp"]).strftime("%Y-%m-%d")] = r
    per_name = {}
    total = 0
    dd = 0
    for r in daily.values():
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if not p:
            continue
        dd += 1
        for n, v in p.get("distributors", {}).items():
            per_name[n] = per_name.get(n, 0) + v.get("total", 0)
        total += (p.get("total") or {}).get("total", 0)
    lines = [
        f"📅 Custom Report ({sd.strftime('%d %b')} - {ed.strftime('%d %b %Y')})",
        "",
        f"Abhi tak ({dd} din):",
    ]
    for n in sort_dists(per_name.keys()):
        lines.append(f"{get_dist_emoji(n)} {n}: {per_name[n]}")
    lines.append(f"🎯 Total: {total}")
    lines.append("")
    lines.append("📊 Daily Avg:")
    for n in sort_dists(per_name.keys()):
        avg = int(per_name[n] / dd) if dd else 0
        lines.append(f"{get_dist_emoji(n)} {n}: {avg}/din")
    lines.append(f"🎯 Total Avg: {int(total / dd) if dd else 0}/din")
    return "\n".join(lines)


def growth(period="week"):
    now = now_ist()
    today = now.date()

    def sp(a, b):
        reps = list(get_db().find({"timestamp": {"$gte": a, "$lte": b}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
        daily = {}
        for r in reps:
            daily[ts_to_ist(r["timestamp"]).strftime("%Y-%m-%d")] = r
        per_name = {}
        total = 0
        for r in daily.values():
            p = r.get("parsed") or parse_mnp(r.get("text", ""))
            if not p:
                continue
            for n, v in p.get("distributors", {}).items():
                per_name[n] = per_name.get(n, 0) + v.get("total", 0)
            total += (p.get("total") or {}).get("total", 0)
        return per_name, total

    if period == "week":
        dsm = today.weekday()
        tm = today - timedelta(days=dsm)
        lm = tm - timedelta(days=7)
        ts = day_start_ts(tm)
        ls = day_start_ts(lm)
        dd = dsm + 1
        lae = lm + timedelta(days=dd - 1)
        lae_ts = day_end_ts(lae)
        cur_names, cur_total = sp(ts, now.timestamp())
        last_names, last_total = sp(ls, lae_ts)
        label = "Week"
        cur_lbl = f"Is week ({dd} din)"
        last_lbl = f"Pichhle week (same {dd} din)"
    elif period == "month":
        tms = today.replace(day=1)
        lms = tms.replace(year=tms.year - 1, month=12) if tms.month == 1 else tms.replace(month=tms.month - 1)
        ts = day_start_ts(tms)
        ls = day_start_ts(lms)
        lmd = calendar.monthrange(lms.year, lms.month)[1]
        lae = lms + timedelta(days=min(today.day, lmd) - 1)
        lae_ts = day_end_ts(lae)
        cur_names, cur_total = sp(ts, now.timestamp())
        last_names, last_total = sp(ls, lae_ts)
        label = "Month"
        cur_lbl = f"Is mahine ({today.day} din)"
        last_lbl = f"Pichhle mahine (same {today.day} din)"
    else:
        return "❌ Period samjha nahi."

    lines = [f"📊 Growth Rate ({label})", "", f"{cur_lbl}:"]
    if cur_names:
        for n in sort_dists(cur_names.keys()):
            lines.append(f"{get_dist_emoji(n)} {n}: {cur_names[n]}")
    else:
        lines.append("  (koi data nahi)")
    lines.append(f"🎯 Total: {cur_total}")
    lines.append("")
    lines.append(f"{last_lbl}:")
    if last_names:
        for n in sort_dists(last_names.keys()):
            lines.append(f"{get_dist_emoji(n)} {n}: {last_names[n]}")
    else:
        lines.append("  (koi data nahi)")
    lines.append(f"🎯 Total: {last_total}")
    lines.append("")
    lines.append("📊 Growth:")
    all_names = sort_dists(set(cur_names.keys()) | set(last_names.keys()))
    matched = False
    for n in all_names:
        cv = cur_names.get(n, 0)
        lv = last_names.get(n, 0)
        if n in cur_names and n in last_names:
            matched = True
            diff = cv - lv
            g = int(diff / lv * 100) if lv else 0
            arrow = "📈" if diff >= 0 else "📉"
            lines.append(f"{get_dist_emoji(n)} {n}: {'+' if g >= 0 else ''}{g}% ({'+' if diff >= 0 else ''}{diff}) {arrow}")
        elif n in cur_names:
            lines.append(f"{get_dist_emoji(n)} {n}: Pichhle period ka data nahi")
        else:
            lines.append(f"{get_dist_emoji(n)} {n}: Is period ka data nahi")

    if last_total > 0 and matched:
        tot_diff = cur_total - last_total
        g = int(tot_diff / last_total * 100)
        arrow = "📈" if tot_diff >= 0 else "📉"
        lines.append("")
        lines.append(f"{arrow} Total Growth: {'+' if g >= 0 else ''}{g}% ({'+' if tot_diff >= 0 else ''}{tot_diff})")
    else:
        lines.append("")
        lines.append("⚠️ Total growth calculate nahi ho sakta (naam mismatch).")
    return "\n".join(lines)


def parse_range(lo):
    m = re.search(r'(\d{1,2})\s*([a-z]+)\s*(?:se|to|-)\s*(\d{1,2})\s*([a-z]+)', lo)
    if not m:
        return None, None
    d1, m1, d2, m2 = int(m.group(1)), m.group(2)[:3], int(m.group(3)), m.group(4)[:3]
    if m1 not in MON or m2 not in MON:
        return None, None
    today = today_ist()
    yr = today.year
    try:
        sd = datetime(yr, MON[m1], d1).date()
        ed = datetime(yr, MON[m2], d2).date()
        if ed > today:
            yr -= 1
            sd = datetime(yr, MON[m1], d1).date()
            ed = datetime(yr, MON[m2], d2).date()
        return sd, ed
    except Exception:
        return None, None

# ==================== PART 3 END ====================
# ============================================================
# Part 4/10: Weekly/Monthly Summary + Achievements (Clean Format)
# ============================================================

def weekly_sum():
    d = daily_data(7)
    dt = d["dist_totals"]
    dnames = d["display_names"]
    grand = sum(dt.values())
    dts = {d["labels"][i]: d["total"][i] for i in range(len(d["labels"]))}
    nz = {k: v for k, v in dts.items() if v > 0}
    dd = len(nz)

    lines = ["📊 Weekly MNP Summary (Last 7 days)", "", f"Abhi tak ({dd} din):"]
    if dt:
        for norm in sort_dists(dt.keys()):
            disp = dnames.get(norm, norm)
            lines.append(f"{get_dist_emoji(disp)} {disp}: {dt[norm]}")
    else:
        lines.append("  (koi data nahi)")
    lines.append(f"🎯 Total: {grand}")

    if dt and dd:
        lines.append("")
        lines.append("📊 Daily Avg:")
        for norm in sort_dists(dt.keys()):
            disp = dnames.get(norm, norm)
            lines.append(f"{get_dist_emoji(disp)} {disp}: {int(dt[norm] / dd)}/din")

    if nz:
        b = max(nz.items(), key=lambda x: x[1])
        w = min(nz.items(), key=lambda x: x[1])
        lines.append("")
        lines.append(f"🏆 Best day: {b[0]} ({b[1]})")
        lines.append(f"📉 Lowest: {w[0]} ({w[1]})")
    return "\n".join(lines)


def monthly_sum():
    today = today_ist()
    ms = today.replace(day=1)
    um = day_start_ts(ms)
    reps = list(get_db().find({"timestamp": {"$gte": um}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
    if not reps:
        return "❌ Is mahine koi report nahi aayi."
    daily = {}
    for r in reps:
        daily[ts_to_ist(r["timestamp"]).strftime("%Y-%m-%d")] = r
    per_name = {}
    total = 0
    dd = 0
    day_breakdown = {}
    for k, r in daily.items():
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if not p:
            continue
        dd += 1
        day_total = 0
        for n, v in p.get("distributors", {}).items():
            per_name[n] = per_name.get(n, 0) + v.get("total", 0)
            day_total += v.get("total", 0)
        total += (p.get("total") or {}).get("total", 0)
        day_breakdown[k] = day_total

    lines = [f"📅 Monthly Summary ({ms.strftime('%b %Y')})", "", f"Abhi tak ({dd} din):"]
    if per_name:
        for n in sort_dists(per_name.keys()):
            lines.append(f"{get_dist_emoji(n)} {n}: {per_name[n]}")
    else:
        lines.append("  (koi data nahi)")
    lines.append(f"🎯 Total: {total}")

    if per_name and dd:
        lines.append("")
        lines.append("📊 Daily Avg:")
        for n in sort_dists(per_name.keys()):
            lines.append(f"{get_dist_emoji(n)} {n}: {int(per_name[n] / dd)}/din")

    if day_breakdown:
        b = max(day_breakdown.items(), key=lambda x: x[1])
        w = min(day_breakdown.items(), key=lambda x: x[1])
        lines.append("")
        lines.append(f"🏆 Best day: {b[0]} ({b[1]})")
        lines.append(f"📉 Lowest: {w[0]} ({w[1]})")
    return "\n".join(lines)


def day_ach():
    today = today_ist()
    utc0 = day_start_ts(today)
    reps = list(get_db().find({"timestamp": {"$gte": utc0}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", -1).limit(1))
    if not reps:
        return "❌ Aaj koi report nahi aayi."
    p = reps[0].get("parsed") or parse_mnp(reps[0].get("text", ""))
    if not p:
        return "❌ Report parse nahi ho paayi."
    names = p.get("distributors", {})
    sorted_n = sort_dists(names.keys())
    rtime = p.get("report_time") or ts_to_ist(reps[0]["timestamp"]).strftime("%H:%M")

    lines = ["📊 FTD Achievement", "", f"Abhi tak ({rtime}):"]
    for n in sorted_n:
        lines.append(f"{get_dist_emoji(n)} {n}: {names[n].get('total', 0)}")
    lines.append(f"🎯 Total: {(p.get('total') or {}).get('total', 0)}")

    tgts = {n: get_target(n, "day") for n in sorted_n}
    if any(tgts.values()):
        lines.append("")
        lines.append("🎯 Day Target:")
        for n in sorted_n:
            if tgts[n]:
                lines.append(f"{get_dist_emoji(n)} {n}: {tgts[n]}")
        lines.append("")
        lines.append("⚖️ Target vs Achievement:")
        for n in sorted_n:
            v = names[n].get("total", 0)
            tgt = tgts[n]
            if tgt:
                pct = int(v / tgt * 100)
                diff = v - tgt
                mark = f"❌ gap {-diff}" if diff < 0 else f"✅ +{diff}"
                lines.append(f"{get_dist_emoji(n)} {n}: {v}/{tgt} ({pct}%) — {mark}")
    return "\n".join(lines)


def week_ach():
    today = today_ist()
    mon = today - timedelta(days=today.weekday())
    um = day_start_ts(mon)
    reps = list(get_db().find({"timestamp": {"$gte": um}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
    daily = {}
    for r in reps:
        daily[ts_to_ist(r["timestamp"]).strftime("%Y-%m-%d")] = r
    per_name = {}
    total = 0
    dd = 0
    for r in daily.values():
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if not p:
            continue
        dd += 1
        for n, v in p.get("distributors", {}).items():
            per_name[n] = per_name.get(n, 0) + v.get("total", 0)
        total += (p.get("total") or {}).get("total", 0)

    sorted_n = sort_dists(per_name.keys())
    lines = ["📊 Weekly Achievement", "", f"Abhi tak ({dd} din):"]
    for n in sorted_n:
        lines.append(f"{get_dist_emoji(n)} {n}: {per_name[n]}")
    lines.append(f"🎯 Total: {total}")

    if sorted_n:
        lines.append("")
        lines.append("📊 Daily Avg:")
        for n in sorted_n:
            avg = int(per_name[n] / dd) if dd else 0
            lines.append(f"{get_dist_emoji(n)} {n}: {avg}/din")

    tgts = {n: get_target(n, "week") for n in sorted_n}
    if any(tgts.values()):
        lines.append("")
        lines.append("🎯 Week Target:")
        for n in sorted_n:
            if tgts[n]:
                lines.append(f"{get_dist_emoji(n)} {n}: {tgts[n]}")
        lines.append("")
        lines.append("⚖️ Target vs Achievement:")
        for n in sorted_n:
            v = per_name[n]
            tgt = tgts[n]
            if tgt:
                pct = int(v / tgt * 100)
                diff = v - tgt
                mark = f"❌ gap {-diff}" if diff < 0 else f"✅ +{diff}"
                lines.append(f"{get_dist_emoji(n)} {n}: {v}/{tgt} ({pct}%) — {mark}")
    return "\n".join(lines)


def month_ach():
    today = today_ist()
    ms = today.replace(day=1)
    um = day_start_ts(ms)
    reps = list(get_db().find({"timestamp": {"$gte": um}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
    daily = {}
    for r in reps:
        daily[ts_to_ist(r["timestamp"]).strftime("%Y-%m-%d")] = r
    per_name = {}
    total = 0
    dd = 0
    for r in daily.values():
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if not p:
            continue
        dd += 1
        for n, v in p.get("distributors", {}).items():
            per_name[n] = per_name.get(n, 0) + v.get("total", 0)
        total += (p.get("total") or {}).get("total", 0)

    sorted_n = sort_dists(per_name.keys())
    lines = [f"📅 MTD Achievement ({ms.strftime('%b %Y')})", "", f"Abhi tak ({dd} din):"]
    for n in sorted_n:
        lines.append(f"{get_dist_emoji(n)} {n}: {per_name[n]}")
    lines.append(f"🎯 Total: {total}")

    if sorted_n:
        lines.append("")
        lines.append("📊 Daily Avg:")
        for n in sorted_n:
            avg = int(per_name[n] / dd) if dd else 0
            lines.append(f"{get_dist_emoji(n)} {n}: {avg}/din")

    tgts = {n: get_target(n, "month") for n in sorted_n}
    all_achieved = bool(sorted_n) and all(tgts[n] and per_name[n] >= tgts[n] for n in sorted_n)
    if any(tgts.values()):
        lines.append("")
        lines.append("🎯 Month Target:")
        for n in sorted_n:
            if tgts[n]:
                lines.append(f"{get_dist_emoji(n)} {n}: {tgts[n]}")
        lines.append("")
        lines.append("⚖️ Target vs Achievement:")
        for n in sorted_n:
            v = per_name[n]
            tgt = tgts[n]
            if tgt:
                pct = int(v / tgt * 100)
                diff = v - tgt
                mark = f"❌ gap {-diff}" if diff < 0 else f"✅ +{diff}"
                lines.append(f"{get_dist_emoji(n)} {n}: {v}/{tgt} ({pct}%) — {mark}")
            else:
                lines.append(f"{get_dist_emoji(n)} {n}: {v} (target not set)")

    if all_achieved:
        lines.append("")
        lines.append("🎉 Sab targets pura ho gaye — koi gap nahi!")
    if sorted_n:
        lines.append("")
        lines.append("⚠️ Ye ach 59109 k aadhar par hai — kripya ise final achievement na maane. Final achievement Akash Sir se lein!!")
    return "\n".join(lines)


def gap_daily_calc():
    today = today_ist()
    ms = today.replace(day=1)
    um = day_start_ts(ms)
    reps = list(get_db().find({"timestamp": {"$gte": um}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
    daily = {}
    for r in reps:
        daily[ts_to_ist(r["timestamp"]).strftime("%Y-%m-%d")] = r
    per_name = {}
    dd = 0
    for r in daily.values():
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if not p:
            continue
        dd += 1
        for n, v in p.get("distributors", {}).items():
            per_name[n] = per_name.get(n, 0) + v.get("total", 0)

    names_with_tgt = [(n, get_target(n, "month")) for n in sort_dists(per_name.keys())]
    names_with_tgt = [(n, t) for n, t in names_with_tgt if t]
    if not names_with_tgt:
        return "❌ Koi month target set nahi hai.\n\nSet karne ke liye:\n`se month tgt 1000`"

    next_month = (ms.replace(day=28) + timedelta(days=4)).replace(day=1)
    days_in_month = (next_month - ms).days
    remaining_days = days_in_month - today.day

    lines = [f"🎯 Daily Required as per Gap ({ms.strftime('%b %Y')})", ""]
    lines.append("⚖️ Target vs Achievement:")
    total_gap = 0
    for n, tgt in names_with_tgt:
        v = per_name.get(n, 0)
        gap = max(0, tgt - v)
        total_gap += gap
        pct = int(v / tgt * 100) if tgt else 0
        gap_mark = f"❌ gap {gap}" if gap > 0 else "✅ achieved"
        lines.append(f"{get_dist_emoji(n)} {n}: {v}/{tgt} ({pct}%) — {gap_mark}")

    if total_gap == 0:
        lines.append("")
        lines.append("🎉 Sab targets already achieved — koi gap nahi!")
        return "\n".join(lines)

    lines.append("")
    if remaining_days > 0:
        end_date = next_month - timedelta(days=1)
        start_remain = today + timedelta(days=1)
        lines.append(f"📅 Bache Hue Din: {remaining_days} ({start_remain.strftime('%d %b')} - {end_date.strftime('%d %b')})")
        lines.append("")
        lines.append("📈 Daily Required (gap pura karne ke liye):")
        total_req = 0
        for n, tgt in names_with_tgt:
            v = per_name.get(n, 0)
            gap = max(0, tgt - v)
            if gap <= 0:
                continue
            req = gap / remaining_days
            req_str = f"{req:.0f}" if req == int(req) else f"{req:.1f}"
            avg = int(v / dd) if dd else 0
            extra = req - avg
            lines.append("")
            lines.append(f"{get_dist_emoji(n)} {n}: ~{req_str}/din")
            lines.append(f"   Current: {avg}/din | Gap: {gap}")
            if extra > 0:
                extra_str = f"{extra:.0f}" if extra == int(extra) else f"{extra:.1f}"
                lines.append(f"   Extra push: +{extra_str}/din")
            total_req += req
        total_req_str = f"{total_req:.0f}" if total_req == int(total_req) else f"{total_req:.1f}"
        lines.append("")
        lines.append(f"🎯 Total Required: ~{total_req_str}/din")
    else:
        lines.append("📅 Aaj Month ka Last Day Hai")
        lines.append("")
        lines.append("🎯 Aaj Hi Gap Pura Karna Hai:")
        for n, tgt in names_with_tgt:
            v = per_name.get(n, 0)
            gap = max(0, tgt - v)
            if gap > 0:
                lines.append(f"{get_dist_emoji(n)} {n}: {gap} aur chahiye")
    return "\n".join(lines)

# ==================== PART 4 END ====================
# ============================================================
# Part 5/10: dist_cmp + cust_rep + bal_alert + stock_chk + perf_alert
# ============================================================

def _match_dist_in_daily(dist, d):
    dl = normalize_name(dist)
    for norm in d["names"]:
        if norm == dl or norm.startswith(dl):
            return norm
    resolved, err = resolve_dist_name(dist)
    if not err and resolved:
        cand = normalize_name(resolved)
        if cand in d["per_name"]:
            return cand
    return None


def cust_rep(dist, days=7):
    d = daily_data(days)
    matched = _match_dist_in_daily(dist, d)
    if not matched:
        return f"❌ Distributor '{dist}' nahi pehchana."
    disp = d["display_names"].get(matched, matched)
    vals = d["per_name"].get(matched, [0] * days)
    tot = sum(vals)
    dd = len([v for v in vals if v > 0])
    av = int(tot / dd) if dd else 0
    bi = vals.index(max(vals)) if vals else 0
    lines = [
        f"📊 {get_dist_emoji(disp)} {disp} (Last {days} Days)",
        "",
        f"🎯 Total: {tot}",
        f"📊 Daily Avg: {av}/din",
        f"🏆 Best day: {d['labels'][bi]} ({max(vals)})",
        "",
        "📅 Daily Breakdown:",
    ]
    for i, l in enumerate(d["labels"]):
        lines.append(f"• {l}: {vals[i]}")
    return "\n".join(lines)


def dist_cmp(days=7, today_only=False):
    if today_only:
        days = 1
    d = daily_data(days)
    if not d["names"]:
        return "❌ Koi data nahi."
    grand = sum(d["dist_totals"].values())
    if grand == 0:
        return "❌ Koi data nahi."
    dnames = d["display_names"]
    sorted_norms = sort_dists(d["dist_totals"].keys())
    hdr = "⚖️ Distributor Comparison (AAJ)" if today_only else f"⚖️ Distributor Comparison (Last {days} days)"
    lines = [hdr, "", "Total & Share:"]
    winner = None
    win_val = -1
    for norm in sorted_norms:
        disp = dnames.get(norm, norm)
        v = d["dist_totals"][norm]
        pct = int(v / grand * 100) if grand else 0
        lines.append(f"{get_dist_emoji(disp)} {disp}: {v} ({pct}%)")
        if v > win_val:
            win_val = v
            winner = disp
    lines.append(f"🎯 Total: {grand}")

    if not today_only:
        lines.append("")
        lines.append("📊 Daily Avg & Best:")
        for norm in sorted_norms:
            disp = dnames.get(norm, norm)
            v = d["dist_totals"][norm]
            vals = d["per_name"].get(norm, [0])
            av = int(v / days) if days else 0
            bi = vals.index(max(vals)) if vals else 0
            lines.append(f"{get_dist_emoji(disp)} {disp}: {av}/din | Best: {d['labels'][bi]} ({max(vals)})")

    lines.append("")
    lines.append(f"🏆 Winner: {winner}")
    return "\n".join(lines)


def bal_alert(p, th=3):
    if not p:
        return None
    msisdn_map = get_msisdn_map()
    low = []
    for it in p.get("items", []):
        n = msisdn_map.get(it["msisdn"])
        if not n:
            continue
        if it["stock_days"] < th:
            low.append({"name": n, "d": it["stock_days"], "b": it["balance"], "s": it["sale_lakh"]})
    if not low:
        return None
    lines = ["🚨 Low Balance Alert", ""]
    for it in low:
        lines.append(f"🔸 {it['name']}")
        lines.append(f"   Stock Days: {it['d']}")
        lines.append(f"   Balance: {it['b']:,}")
        lines.append(f"   Sale: {it['s']} Lakh")
        lines.append("")
    lines.append(f"⚠️ Aapka balance {th} din se kam hai - aaj hi billing karayen!")
    return "\n".join(lines)


def stock_chk(th=3):
    lt = list(get_db().find({"type": "balance"}).sort("timestamp", -1).limit(1))
    if not lt:
        return "❌ Koi balance report nahi mili."
    p = lt[0].get("parsed")
    if not p:
        return "❌ Balance report parse nahi ho paayi."
    al = bal_alert(p, th)
    if al:
        return al
    msisdn_map = get_msisdn_map()
    lines = ["✅ Sab distributors ka stock theek hai", ""]
    for it in p.get("items", []):
        n = msisdn_map.get(it["msisdn"], it["msisdn"])
        lines.append(f"{get_dist_emoji(n)} {n}: {it['stock_days']} din")
    return "\n".join(lines)


def find_rep(dt, h, mi):
    try:
        ut = datetime(dt.year, dt.month, dt.day, h, mi, tzinfo=IST_TZ).timestamp()
        s = day_start_ts(dt)
        e = s + 86400
        reps = list(get_db().find({"timestamp": {"$gte": s, "$lt": e}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
        return min(reps, key=lambda r: abs(r["timestamp"] - ut)) if reps else None
    except Exception:
        return None


def perf_alert(h=None, mi=None):
    today = today_ist()
    if h is not None:
        r = find_rep(today, h, mi or 0)
        if not r:
            return f"❌ Aaj {h:02d}:{(mi or 0):02d} ke aas-paas koi MNP report nahi mili."
        lbl = f"till {h:02d}:{(mi or 0):02d}"
    else:
        utc0 = day_start_ts(today)
        reps = list(get_db().find({"timestamp": {"$gte": utc0}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", -1).limit(1))
        if not reps:
            return "⚠️ Aaj koi MNP report nahi aayi."
        r = reps[0]
        lbl = (r.get("parsed") or {}).get("report_time") or ts_to_ist(r["timestamp"]).strftime("%H:%M")
    p = r.get("parsed") or parse_mnp(r.get("text", ""))
    if not p:
        return "❌ Report parse nahi ho paayi."
    names = p.get("distributors", {})
    if not names:
        return "❌ Koi distributor data nahi mila."

    sorted_n = sort_dists(names.keys())
    tds = today_str()
    yds = yest_str()
    alerts = []
    achieved = []
    extras = []

    for n in sorted_n:
        v = names[n].get("total", 0)
        tgt = get_target(n, "day")
        if not tgt:
            continue
        key = "last_fail_" + sanitize_key(n)
        pct = int(v / tgt * 100)
        if v < tgt:
            gap = tgt - v
            alerts.append(f"{get_dist_emoji(n)} {n}: {v}/{tgt} ({pct}%) — ❌ gap {gap}")
            if get_settings().get(key) == yds:
                extras.append(f"❗ {get_dist_emoji(n)} {n} — aap aaj bhi target pura nahi kar paye!")
            upd_setting(key, tds)
        else:
            achieved.append(f"{get_dist_emoji(n)} {n}: {v}/{tgt} ({pct}%) — ✅ +{v - tgt}")
            upd_setting(key, "")

    if alerts:
        lines = [f"⚠️ Low Performance Alert ({lbl})", ""]
        lines.extend(alerts)
        if achieved:
            lines.append("")
            lines.append("✅ Target Achieved:")
            lines.extend(achieved)
        if extras:
            lines.append("")
            lines.extend(extras)
        return "\n".join(lines)

    lines = [f"✅ Sab targets pura ho gaye ({lbl})", ""]
    lines.extend(achieved)
    return "\n".join(lines)

# ==================== PART 5 END ====================
# ============================================================
# Part 6/10: Projections + Charts (Clean Format)
# ============================================================

def projection(period="day"):
    ws, we = get_wh()
    today = today_ist()
    if period == "day":
        utc0 = day_start_ts(today)
        reps = list(get_db().find({"timestamp": {"$gte": utc0}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
        if not reps:
            return "⚠️ Aaj koi report nahi aayi."
        first = ts_to_ist(reps[0]["timestamp"])
        last = ts_to_ist(reps[-1]["timestamp"])
        p = reps[-1].get("parsed") or parse_mnp(reps[-1].get("text", ""))
        if not p:
            return "❌ Report parse nahi ho paayi."
        names = p.get("distributors", {})
        sorted_n = sort_dists(names.keys())
        ch = last.hour + last.minute / 60
        sh = max(first.hour + first.minute / 60, ws)
        el = max(0.5, ch - sh)
        rem = max(0, we - ch)
        tot_v = (p.get("total") or {}).get("total", 0)

        if rem <= 0:
            lines = ["📈 FTD Projection (Final - working hours khatam)", ""]
            for n in sorted_n:
                lines.append(f"{get_dist_emoji(n)} {n}: {names[n].get('total', 0)}")
            lines.append(f"🎯 Total: {tot_v}")
            return "\n".join(lines)

        lines = ["📈 FTD Projection", "", f"Abhi tak ({last.strftime('%H:%M')}):"]
        for n in sorted_n:
            lines.append(f"{get_dist_emoji(n)} {n}: {names[n].get('total', 0)}")
        lines.append(f"🎯 Total: {tot_v}")
        lines.append("")
        lines.append(f"Expected ({int(we)}:00 tak):")
        exp_total = 0
        for n in sorted_n:
            v = names[n].get("total", 0)
            exp = int(v / el * (el + rem))
            exp_total += exp
            lines.append(f"{get_dist_emoji(n)} {n}: ~{exp}")
        tot_exp = int(tot_v / el * (el + rem)) if tot_v else exp_total
        lines.append(f"🎯 Total: ~{tot_exp}")
        return "\n".join(lines)
    return "❌ Period samjha nahi."


def proj_week():
    today = today_ist()
    mon = today - timedelta(days=today.weekday())
    um = day_start_ts(mon)
    reps = list(get_db().find({"timestamp": {"$gte": um}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
    daily = {}
    for r in reps:
        daily[ts_to_ist(r["timestamp"]).strftime("%Y-%m-%d")] = r
    per_name = {}
    dd = 0
    for r in daily.values():
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if not p:
            continue
        dd += 1
        for n, v in p.get("distributors", {}).items():
            per_name[n] = per_name.get(n, 0) + v.get("total", 0)
    rd = 7 - today.weekday() - 1
    sorted_n = sort_dists(per_name.keys())

    lines = ["📊 Weekly Projection", "", f"Abhi tak ({dd} din):"]
    for n in sorted_n:
        lines.append(f"{get_dist_emoji(n)} {n}: {per_name[n]}")
    lines.append(f"🎯 Total: {sum(per_name.values())}")

    lines.append("")
    lines.append("📊 Daily Avg:")
    avgs = {}
    for n in sorted_n:
        avgs[n] = int(per_name[n] / dd) if dd else 0
        lines.append(f"{get_dist_emoji(n)} {n}: {avgs[n]}/din")

    lines.append("")
    lines.append(f"📈 Expected ({rd} din baaki):")
    exps = {}
    for n in sorted_n:
        exps[n] = int(per_name[n] + avgs[n] * rd)
        lines.append(f"{get_dist_emoji(n)} {n}: ~{exps[n]}")
    lines.append(f"🎯 Total: ~{sum(exps.values())}")

    tgts = {n: get_target(n, "week") for n in sorted_n}
    if any(tgts.values()):
        lines.append("")
        lines.append("🎯 Week Target:")
        for n in sorted_n:
            if tgts[n]:
                lines.append(f"{get_dist_emoji(n)} {n}: {tgts[n]}")
        lines.append("")
        lines.append("⚖️ Target vs Projection:")
        for n in sorted_n:
            tgt = tgts[n]
            if tgt:
                exp = exps[n]
                pct = int(exp / tgt * 100)
                diff = exp - tgt
                mark = f"❌ gap {-diff}" if diff < 0 else f"✅ +{diff}"
                lines.append(f"{get_dist_emoji(n)} {n}: {exp}/{tgt} ({pct}%) — {mark}")
    return "\n".join(lines)


def proj_month():
    today = today_ist()
    ms = today.replace(day=1)
    um = day_start_ts(ms)
    reps = list(get_db().find({"timestamp": {"$gte": um}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
    daily = {}
    for r in reps:
        daily[ts_to_ist(r["timestamp"]).strftime("%Y-%m-%d")] = r
    per_name = {}
    dd = 0
    for r in daily.values():
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if not p:
            continue
        dd += 1
        for n, v in p.get("distributors", {}).items():
            per_name[n] = per_name.get(n, 0) + v.get("total", 0)
    nm = today.replace(year=today.year + 1, month=1, day=1) if today.month == 12 else today.replace(month=today.month + 1, day=1)
    dim = (nm - ms).days
    rd = dim - today.day
    sorted_n = sort_dists(per_name.keys())

    lines = [f"📅 MTD Projection ({ms.strftime('%b %Y')})", "", f"Abhi tak ({dd} din):"]
    for n in sorted_n:
        lines.append(f"{get_dist_emoji(n)} {n}: {per_name[n]}")
    lines.append(f"🎯 Total: {sum(per_name.values())}")

    lines.append("")
    lines.append("📊 Daily Avg:")
    avgs = {}
    for n in sorted_n:
        avgs[n] = int(per_name[n] / dd) if dd else 0
        lines.append(f"{get_dist_emoji(n)} {n}: {avgs[n]}/din")

    lines.append("")
    lines.append(f"📈 Expected ({rd} din baaki):")
    exps = {}
    for n in sorted_n:
        exps[n] = int(per_name[n] + avgs[n] * rd)
        lines.append(f"{get_dist_emoji(n)} {n}: ~{exps[n]}")
    lines.append(f"🎯 Total: ~{sum(exps.values())}")

    tgts = {n: get_target(n, "month") for n in sorted_n}
    if any(tgts.values()):
        lines.append("")
        lines.append("🎯 Month Target:")
        for n in sorted_n:
            if tgts[n]:
                lines.append(f"{get_dist_emoji(n)} {n}: {tgts[n]}")
        lines.append("")
        lines.append("⚖️ Target vs Projection:")
        for n in sorted_n:
            tgt = tgts[n]
            if tgt:
                exp = exps[n]
                pct = int(exp / tgt * 100)
                diff = exp - tgt
                mark = f"❌ gap {-diff}" if diff < 0 else f"✅ +{diff}"
                lines.append(f"{get_dist_emoji(n)} {n}: {exp}/{tgt} ({pct}%) — {mark}")
    return "\n".join(lines)


def proj_till(dy, mon_num):
    today = today_ist()
    try:
        target_date = datetime(today.year, mon_num, dy).date()
    except Exception:
        return "❌ Galat date."
    if target_date < today:
        return f"❌ {dy} {target_date.strftime('%b')} ki date nikal gayi."
    days_until = (target_date - today).days
    ms = today.replace(day=1)
    um = day_start_ts(ms)
    reps = list(get_db().find({"timestamp": {"$gte": um}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
    daily = {}
    for r in reps:
        daily[ts_to_ist(r["timestamp"]).strftime("%Y-%m-%d")] = r
    per_name = {}
    dd = 0
    for r in daily.values():
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if not p:
            continue
        dd += 1
        for n, v in p.get("distributors", {}).items():
            per_name[n] = per_name.get(n, 0) + v.get("total", 0)
    if dd == 0:
        return "❌ Koi data nahi hai."

    sorted_n = sort_dists(per_name.keys())
    target_str = target_date.strftime("%d %b")
    lines = [f"📈 Projection till {target_str}", "", f"Abhi tak ({dd} din):"]
    for n in sorted_n:
        lines.append(f"{get_dist_emoji(n)} {n}: {per_name[n]}")
    lines.append(f"🎯 Total: {sum(per_name.values())}")

    lines.append("")
    lines.append("📊 Daily Avg:")
    avgs = {}
    for n in sorted_n:
        avgs[n] = int(per_name[n] / dd) if dd else 0
        lines.append(f"{get_dist_emoji(n)} {n}: {avgs[n]}/din")

    lines.append("")
    lines.append(f"📈 Expected till {target_str} ({days_until} din baaki):")
    exps = {}
    for n in sorted_n:
        exps[n] = int(per_name[n] + avgs[n] * days_until)
        lines.append(f"{get_dist_emoji(n)} {n}: ~{exps[n]}")
    lines.append(f"🎯 Total: ~{sum(exps.values())}")
    return "\n".join(lines)


# ==================== CHARTS ====================

def _dist_chart_color(norm, idx=0):
    if norm in DIST_PRIORITY:
        return CHART_COLORS[DIST_PRIORITY[norm][0]]
    extra = CHART_COLORS[2:]
    return extra[idx % len(extra)]


def qc(config, w=800, h=400):
    e = urllib.parse.quote(json.dumps(config))
    return f"https://quickchart.io/chart?c={e}&w={w}&h={h}&bkg=white&plugins=chartjs-plugin-datalabels"


def bar_chart(days=7, mtd=False):
    d = daily_data(days, mtd=mtd)
    dnames = d["display_names"]
    title_txt = "Daily MNP - MTD" if mtd else f"Daily MNP - Last {days} Days"
    datasets = []
    for i, norm in enumerate(d["names"]):
        disp = dnames.get(norm, norm)
        datasets.append({
            "label": disp[:20] + "..." if len(disp) > 20 else disp,
            "data": d["per_name"][norm],
            "backgroundColor": _dist_chart_color(norm, i)
        })
    datasets.append({
        "label": "Total",
        "data": d["total"],
        "backgroundColor": "#212121"
    })
    cfg = {"type": "bar", "data": {"labels": d["labels"], "datasets": datasets},
           "options": {"title": {"display": True, "text": title_txt, "fontSize": 16},
                       "legend": {"position": "bottom"},
                       "plugins": {"datalabels": {"display": True, "color": "white", "anchor": "center", "align": "center",
                                                  "font": {"size": 10, "weight": "bold"},
                                                  "formatter": "function(v){return v>0?v:'';}"}}}}
    return qc(cfg, h=450)


def line_chart(days=7, mtd=False):
    d = daily_data(days, mtd=mtd)
    dnames = d["display_names"]
    title_txt = "MNP Trend - MTD" if mtd else f"MNP Trend - Last {days} Days"
    datasets = []
    for i, norm in enumerate(d["names"]):
        disp = dnames.get(norm, norm)
        col = _dist_chart_color(norm, i)
        datasets.append({
            "label": disp[:20] + "..." if len(disp) > 20 else disp,
            "data": d["per_name"][norm],
            "borderColor": col,
            "fill": False, "tension": 0.3,
            "datalabels": {"display": True, "align": "top", "anchor": "end", "offset": 4,
                           "color": col,
                           "font": {"size": 9, "weight": "bold"},
                           "formatter": "function(v){return v>0?v:'';}"}
        })
    datasets.append({
        "label": "Total",
        "data": d["total"],
        "borderColor": "#212121", "fill": False, "tension": 0.3, "borderWidth": 3,
        "datalabels": {"display": True, "align": "top", "anchor": "end", "offset": 12,
                       "color": "#212121", "font": {"size": 10, "weight": "bold"},
                       "formatter": "function(v){return v>0?v:'';}"}
    })
    cfg = {"type": "line", "data": {"labels": d["labels"], "datasets": datasets},
           "options": {"title": {"display": True, "text": title_txt, "fontSize": 16},
                       "legend": {"position": "bottom"},
                       "layout": {"padding": {"top": 40}}}}
    return qc(cfg, h=450)


def dist_chart(dist, ctype="bar", days=7, mtd=False):
    d = daily_data(days, mtd=mtd)
    matched = _match_dist_in_daily(dist, d)
    if not matched:
        return None
    disp = d["display_names"].get(matched, matched)
    vals = d["per_name"][matched]
    color = _dist_chart_color(matched, d["names"].index(matched))
    title_txt = f"{disp} - MTD" if mtd else f"{disp} - Last {days} Days"
    if len(title_txt) > 60:
        title_txt = title_txt[:57] + "..."
    if ctype == "bar":
        cfg = {"type": "bar", "data": {"labels": d["labels"], "datasets": [
            {"label": disp[:20], "data": vals, "backgroundColor": color}]},
               "options": {"title": {"display": True, "text": title_txt, "fontSize": 16},
                           "legend": {"display": False},
                           "plugins": {"datalabels": {"display": True, "color": "white", "anchor": "center", "align": "center",
                                                      "font": {"size": 11, "weight": "bold"},
                                                      "formatter": "function(v){return v>0?v:'';}"}}}}
    elif ctype == "line":
        cfg = {"type": "line", "data": {"labels": d["labels"], "datasets": [
            {"label": disp[:20], "data": vals, "borderColor": color, "fill": False, "tension": 0.3, "borderWidth": 3,
             "datalabels": {"display": True, "align": "top", "anchor": "end", "offset": 6,
                            "color": color, "font": {"size": 11, "weight": "bold"},
                            "formatter": "function(v){return v>0?v:'';}"}}]},
               "options": {"title": {"display": True, "text": title_txt, "fontSize": 16},
                           "legend": {"display": False}, "layout": {"padding": {"top": 40}}}}
    else:
        return None
    return qc(cfg, h=400)

# ==================== PART 6 END ====================
# ============================================================
# Part 7/10: Scheduled Messages + Flask Endpoints
# ============================================================

def get_sch_state(uid):
    return get_db().find_one({"_id": f"sch_state_{uid}"})

def set_sch_state(uid, data):
    get_db().update_one({"_id": f"sch_state_{uid}"}, {"$set": data}, upsert=True)

def clear_sch_state(uid):
    get_db().delete_one({"_id": f"sch_state_{uid}"})

def _send_to_target(text, target):
    """Raise on error so scheduler can retry."""
    sent = 0
    if target in ("main", "all"):
        bot.send_message(get_main_group_id(), text)
        sent += 1
    if target in ("sr_all", "all"):
        for gid in get_sr_groups():
            bot.send_message(gid, text)
            sent += 1
    if target.startswith("sr:"):
        bot.send_message(target[3:], text)
        sent += 1
    if target.startswith("chat:"):
        gid = target[5:]
        bot.send_message(int(gid) if gid.lstrip("-").isdigit() else gid, text)
        sent += 1
    return sent

def _do_schedule_check():
    cur_ist = now_ist()
    today = cur_ist.strftime("%Y-%m-%d")
    cur_h, cur_m = cur_ist.hour, cur_ist.minute

    # ONCE
    for sch in get_db().find({
        "type": "scheduled_msg", "active": True,
        "repeat": "once", "sent": False,
        "date": {"$lte": today},
    }):
        if sch["date"] < today:
            get_db().update_one({"_id": sch["_id"]}, {"$set": {"sent": True, "missed": True}})
            continue
        due = (cur_h > sch["hour"]) or (cur_h == sch["hour"] and cur_m >= sch["minute"])
        if not due:
            continue
        claimed = get_db().find_one_and_update(
            {"_id": sch["_id"], "sent": False},
            {"$set": {"sent": True, "sent_at": time.time()}}
        )
        if claimed:
            try:
                _send_to_target(claimed["text"], claimed["target"])
            except Exception as e:
                print(f"[SCHED] send fail: {e}")
                retries = claimed.get("retries", 0) + 1
                upd = {"retries": retries, "error": str(e)[:300]}
                if retries < 3:
                    upd["sent"] = False
                else:
                    upd["failed"] = True
                get_db().update_one({"_id": claimed["_id"]}, {"$set": upd})

    # DAILY
    for sch in get_db().find({
        "type": "scheduled_msg", "active": True, "repeat": "daily",
        "$or": [{"last_sent_date": {"$ne": today}},
                {"last_sent_date": {"$exists": False}}],
    }):
        if sch.get("date", "1970-01-01") > today:
            continue
        due = (cur_h > sch["hour"]) or (cur_h == sch["hour"] and cur_m >= sch["minute"])
        if not due:
            continue
        claimed = get_db().find_one_and_update(
            {"_id": sch["_id"], "last_sent_date": {"$ne": today}},
            {"$set": {"last_sent_date": today, "last_sent_at": time.time()}}
        )
        if claimed:
            try:
                _send_to_target(claimed["text"], claimed["target"])
            except Exception as e:
                print(f"[SCHED daily] send fail: {e}")
                retries = claimed.get("retries", 0) + 1
                upd = {"retries": retries, "error": str(e)[:300]}
                if retries < 3:
                    upd["last_sent_date"] = None
                else:
                    upd["failed"] = True
                get_db().update_one({"_id": claimed["_id"]}, {"$set": upd})


# ==================== SR ENDPOINTS ====================

@app.route('/sr-10am', methods=['GET'])
def sr_10am():
    try:
        send_to_sr_groups("📋 Aaj ki open SR report download karli??\n\nKitni SR hai??\n\nNahi kari to abhi karo!!")
        return "Sent", 200
    except Exception as e:
        return "Error: " + str(e), 500

@app.route('/sr-2pm', methods=['GET'])
def sr_2pm():
    try:
        send_to_sr_groups("⏰ Aaj ki panding SR Close ho gi??\n\nAgar nahi to 5 bje se pahle close karo or final data bhejo!!")
        return "Sent", 200
    except Exception as e:
        return "Error: " + str(e), 500

@app.route('/sr-5pm', methods=['GET'])
def sr_5pm():
    try:
        send_to_sr_groups("🚨 Sari SR complete ho gi??\n\nKoi ZI to panding nhi hai?\n\nAgar nahi to remark bhejo!!")
        return "Sent", 200
    except Exception as e:
        return "Error: " + str(e), 500

# ==================== MNP ENDPOINTS ====================

@app.route('/check-performance', methods=['GET'])
def chk_perf():
    try:
        t = perf_alert()
        if t.startswith("❌") or t.startswith("⚠️"):
            bot.send_message(get_main_group_id(), t)
            return "No action", 200
        if "Sab targets pura" in t:
            return "All targets achieved", 200
        bot.send_message(get_main_group_id(), t)
        return "Alert sent", 200
    except Exception as e:
        return "Error: " + str(e), 500

@app.route('/daily-quote', methods=['GET'])
def daily_quote():
    try:
        bot.send_message(get_main_group_id(), "🌅 Good Morning Team")
        time.sleep(1)
        cur = now_ist()
        today = cur.strftime("%d %B %Y")
        day_name = cur.strftime("%A")
        theme = random.choice(MOTIVATION_THEMES)
        r = client.chat.completions.create(
            messages=[
                {"role": "system", "content": "You are a creative Hindi motivational writer. Write ONLY in Devanagari script. Write exactly 2-3 lines. NO greeting, NO author name, NO English words, NO theme mention. Every message must be UNIQUE and FRESH - never repeat previous lines. Be creative."},
                {"role": "user", "content": f"Aaj {day_name}, {today} hai. Theme: {theme}. Is theme par ek BILKUL NAYA 2-3 line ka motivational message likho jo pehle kabhi use na hua ho. Koi purani line repeat mat karna. Fresh and unique message do."}
            ], model="openai/gpt-oss-20b")
        bot.send_message(get_main_group_id(), "💪 " + r.choices[0].message.content.strip())
        return "Sent", 200
    except Exception as e:
        return "Error: " + str(e), 500

@app.route('/weekly-summary', methods=['GET'])
def weekly_ep():
    try:
        bot.send_message(get_main_group_id(), weekly_sum())
        return "Sent", 200
    except Exception as e:
        return "Error: " + str(e), 500

@app.route('/save-report', methods=['POST'])
def save_ep():
    try:
        data = request.get_json(force=True, silent=True) or request.form.to_dict()
        txt = data.get("text", "").strip()
        if not txt:
            return "No text", 400
        save_mnp(txt, time.time())
        return "Saved", 200
    except Exception as e:
        return "Error: " + str(e), 500

@app.route('/noon-check', methods=['GET'])
def noon_check():
    try:
        utc0 = day_start_ts(today_ist())
        reps = list(get_db().find({"timestamp": {"$gte": utc0}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", -1).limit(1))
        lines = ["☀️ 12 PM Reminder", "", "Abhi aadha din baaki hai — speed badaiye!!", "Aaj ka target miss nahi karna hai."]
        if reps:
            p = reps[0].get("parsed") or parse_mnp(reps[0].get("text", ""))
            if p:
                lines.append("")
                for n in sort_dists(p.get("distributors", {}).keys()):
                    v = p["distributors"][n].get("total", 0)
                    tgt = get_target(n, "day")
                    lines.append(f"{get_dist_emoji(n)} {n}: {v}/{tgt}" if tgt else f"{get_dist_emoji(n)} {n}: {v}")
                lines.append(f"🎯 Total: {(p.get('total') or {}).get('total', 0)}")
        bot.send_message(get_main_group_id(), "\n".join(lines))
        return "Sent", 200
    except Exception as e:
        return "Error: " + str(e), 500

@app.route('/peak-alert', methods=['GET'])
def peak_alert():
    try:
        utc0 = day_start_ts(today_ist())
        reps = list(get_db().find({"timestamp": {"$gte": utc0}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", -1).limit(1))
        lines = ["⚡ 4 PM Peak Hours Alert", "", "Puri speed up guys..."]
        if reps:
            p = reps[0].get("parsed") or parse_mnp(reps[0].get("text", ""))
            if p:
                lines.append("")
                for n in sort_dists(p.get("distributors", {}).keys()):
                    v = p["distributors"][n].get("total", 0)
                    tgt = get_target(n, "day")
                    lines.append(f"{get_dist_emoji(n)} {n}: {v}/{tgt}" if tgt else f"{get_dist_emoji(n)} {n}: {v}")
                lines.append(f"🎯 Total: {(p.get('total') or {}).get('total', 0)}")
        bot.send_message(get_main_group_id(), "\n".join(lines))
        return "Sent", 200
    except Exception as e:
        return "Error: " + str(e), 500

@app.route('/night-summary', methods=['GET'])
def night_summary():
    try:
        utc0 = day_start_ts(today_ist())
        reps = list(get_db().find({"timestamp": {"$gte": utc0}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", -1).limit(1))
        if not reps:
            bot.send_message(get_main_group_id(), "🌙 Aaj koi report nahi aayi.")
            return "No report", 200
        p = reps[0].get("parsed") or parse_mnp(reps[0].get("text", ""))
        dists = p.get("distributors", {})
        sorted_n = sort_dists(dists.keys())
        lines = ["🌙 Aaj ka Final Summary", ""]
        for n in sorted_n:
            v = dists[n].get("total", 0)
            tgt = get_target(n, "day")
            if tgt:
                pct = int(v / tgt * 100)
                mark = f"✅ +{v - tgt}" if v >= tgt else f"❌ gap {tgt - v}"
                lines.append(f"{get_dist_emoji(n)} {n}: {v}/{tgt} ({pct}%) — {mark}")
            else:
                lines.append(f"{get_dist_emoji(n)} {n}: {v}")
        lines.append(f"🎯 Total: {(p.get('total') or {}).get('total', 0)}")
        bot.send_message(get_main_group_id(), "\n".join(lines))
        return "Sent", 200
    except Exception as e:
        return "Error: " + str(e), 500

@app.route('/report-missing', methods=['GET'])
def report_missing():
    try:
        cur = now_ist()
        hr = cur.hour
        if hr < 7 or hr > 21:
            return "Outside working hours", 200
        cutoff = time.time() - 7200
        reps = list(get_db().find({"timestamp": {"$gte": cutoff}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", -1).limit(1))
        if reps:
            return "Reports on track", 200
        last = list(get_db().find({"text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", -1).limit(1))
        last_time = "Koi report nahi"
        if last:
            last_time = ts_to_ist(last[0]["timestamp"]).strftime("%H:%M")
        msg = "⚠️ Report Missing Alert\n\nPichhle 2 ghante se koi MNP report nahi aayi!\n\n"
        msg += f"Last report: {last_time}\nAbhi: {cur.strftime('%H:%M')}\n\n"
        msg += "Check karo - SMS system ya network issue?"
        bot.send_message(get_main_group_id(), msg)
        return "Alert sent", 200
    except Exception as e:
        return "Error: " + str(e), 500

@app.route('/debug-ftd', methods=['GET'])
def debug_ftd():
    try:
        utc0 = day_start_ts(today_ist())
        reps = list(get_db().find({"timestamp": {"$gte": utc0}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
        out = [f"Reports found: {len(reps)}", ""]
        for r in reps[-2:]:
            out.append(f"Time: {r.get('date_str', '?')}")
            out.append(f"Text: {r.get('text', '')[:300]}")
            parsed = r.get("parsed") or {}
            out.append(f"Distributors: {list(parsed.get('distributors', {}).keys())}")
            out.append(f"Total: {parsed.get('total')}")
            out.append("---")
        return "<pre>" + "\n".join(out) + "</pre>", 200
    except Exception as e:
        return "Error: " + str(e), 500

@app.route('/cleanup-bad', methods=['GET'])
def cleanup_bad():
    try:
        db = get_db()
        all_reps = list(db.find({}))
        deleted = 0
        for r in all_reps:
            text = r.get("text", "")
            if "FTD" in text and "FTA MNP" not in text:
                if not parse_mnp(text):
                    db.delete_one({"_id": r["_id"]})
                    deleted += 1
        return f"Deleted {deleted} bad entries", 200
    except Exception as e:
        return "Error: " + str(e), 500

@app.route('/run-scheduled', methods=['GET'])
def run_scheduled_ep():
    try:
        _do_schedule_check()
        return "OK", 200
    except Exception as e:
        return "Error: " + str(e), 500

# ==================== PART 7 END ====================
# ============================================================
# Part 8/10: handle() — Part 1 (SR Logic, Schedule, Group Commands)
# ============================================================

@bot.message_handler(func=lambda m: True)
def handle(message):
    try:
        text = message.text or ""
        msg_ts = message.date
        uid = message.from_user.id
        un = message.from_user.username
        fname = message.from_user.first_name or ""
        adm = is_admin(uid, un)
        chat_id_str = str(message.chat.id)
        is_priv = message.chat.type == "private"
        is_sr_group = chat_id_str in get_sr_groups()
        is_rep_group = is_report_group(chat_id_str)

        if not is_sr_group:
            try:
                add_known_user(uid, un, fname)
            except Exception:
                pass

        # ===== SR GROUPS LOGIC =====
        if is_sr_group:
            if adm and text:
                lo_sr = text.lower().strip()
                if lo_sr in ["sr ai on", "/sr ai on", "ai on"]:
                    set_sr_ai(True)
                    bot.reply_to(message, "✅ SR AI reply ON ho gaya\n\nAb SR groups me koi bhi user TAG karega ya bot ke message ko reply karega to AI reply karega.")
                    return
                if lo_sr in ["sr ai off", "/sr ai off", "ai off"]:
                    set_sr_ai(False)
                    bot.reply_to(message, "🔇 SR AI reply OFF ho gaya\n\nAb SR groups me koi reply nahi aayega.")
                    return

            if sr_ai_enabled() and text:
                is_tag = BOT_USERNAME.lower() in text.lower()
                is_reply_to_bot = False
                if message.reply_to_message and message.reply_to_message.from_user:
                    ru = message.reply_to_message.from_user
                    if ru.is_bot and ru.username == BOT_USERNAME.replace("@", ""):
                        is_reply_to_bot = True

                if is_tag or is_reply_to_bot:
                    try:
                        clean_text = re.sub(re.escape(BOT_USERNAME), "", text, flags=re.I).strip() or "Hi"
                        r = client.chat.completions.create(
                            messages=[
                                {"role": "system", "content": "You are a helpful Telegram assistant. Reply in same language (Hindi/Hinglish). 1-2 short lines."},
                                {"role": "user", "content": clean_text}
                            ], model="openai/gpt-oss-20b")
                        bot.reply_to(message, r.choices[0].message.content.strip())
                    except Exception:
                        pass
            return

        # ===== SAVE MNP REPORT (any report group) =====
        if is_rep_group and ("FTA MNP" in text or "FTD" in text):
            save_mnp(text, msg_ts)

        # ===== BALANCE REPORT (any report group) =====
        if is_rep_group and is_balance_report(text):
            p = save_bal(text, msg_ts)
            if p:
                th = get_settings().get("stock_threshold", 3)
                al = bal_alert(p, th)
                if al:
                    try:
                        bot.send_message(get_main_group_id(), al)
                    except Exception:
                        pass
            return

        is_tag = BOT_USERNAME.lower() in text.lower()
        is_rep_bot = False
        if message.reply_to_message and message.reply_to_message.from_user:
            u = message.reply_to_message.from_user
            if u.is_bot and u.username == BOT_USERNAME.replace("@", ""):
                is_rep_bot = True
        if not is_priv and not is_tag and not is_rep_bot:
            return

        if is_priv and not adm and not is_known_user(uid):
            bot.reply_to(message, "🙏 Ye bot sirf DTR Mainpuri group ke liye hai.\n\nAap is group ke member nahi hain. Kripya group me contact karein.")
            return

        ct = re.sub(re.escape(BOT_USERNAME), "", text, flags=re.I).strip() or "Hi"
        lo = ct.lower()

        # ===== SCHEDULE STATE MACHINE =====
        if is_priv and adm:
            st = get_sch_state(uid)
            if st and st.get("flow") == "schedule":
                step = st.get("step")
                data = st.get("data", {})

                if lo.strip() in ["cancel", "band", "stop", "/cancel", "/start", "/menu"]:
                    clear_sch_state(uid)
                    bot.reply_to(message, "❌ Schedule cancelled.")
                    return

                if step == "text":
                    data["text"] = text.strip()
                    set_sch_state(uid, {"flow": "schedule", "step": "target", "data": data})
                    bot.reply_to(message,
                        "✅ Message saved.\n\n"
                        "📬 Target?\n"
                        "• `main` — Main MNP group\n"
                        "• `sr_all` — saare SR groups\n"
                        "• `all` — main + saare SR\n"
                        "• `sr:<group_id>` — specific SR group\n"
                        "• `chat:<chat_id>` — custom group\n\n"
                        "(cancel likh ke cancel karo)",
                        parse_mode="Markdown")
                    return

                if step == "target":
                    t = lo.strip()
                    if t in ("main", "sr_all", "all"):
                        data["target"] = t
                    elif t.startswith("sr:"):
                        gid = t[3:].strip()
                        if gid in get_sr_groups():
                            data["target"] = "sr:" + gid
                        else:
                            bot.reply_to(message,
                                f"❌ Ye SR group nahi hai: `{gid}`\n\nValid SR groups:\n" +
                                "\n".join(f"• `sr:{g}`" for g in get_sr_groups()),
                                parse_mode="Markdown")
                            return
                    elif t.startswith("chat:"):
                        gid = t[5:].strip()
                        if gid.lstrip("-").isdigit():
                            data["target"] = "chat:" + gid
                        else:
                            bot.reply_to(message, "❌ Chat ID numeric honi chahiye.")
                            return
                    else:
                        bot.reply_to(message, "❌ Invalid target. main / sr_all / all / sr:<gid> / chat:<gid>")
                        return
                    set_sch_state(uid, {"flow": "schedule", "step": "time", "data": data})
                    bot.reply_to(message, "⏰ Time? (24hr IST format, jaise `14:30`)", parse_mode="Markdown")
                    return

                if step == "time":
                    m = re.match(r'^(\d{1,2})[:\.](\d{2})$', lo.strip())
                    if not m:
                        bot.reply_to(message, "❌ Format: HH:MM (jaise 14:30)")
                        return
                    h, mi = int(m.group(1)), int(m.group(2))
                    if not (0 <= h < 24 and 0 <= mi < 60):
                        bot.reply_to(message, "❌ Time galat hai.")
                        return
                    data["hour"], data["minute"] = h, mi
                    set_sch_state(uid, {"flow": "schedule", "step": "date", "data": data})
                    bot.reply_to(message, "📅 Date? (`today` / `tomorrow` / `YYYY-MM-DD`)", parse_mode="Markdown")
                    return

                if step == "date":
                    t = lo.strip()
                    today_d = today_ist()
                    if t in ("today", "aaj"):
                        d = today_d
                    elif t in ("tomorrow", "kal"):
                        d = today_d + timedelta(days=1)
                    else:
                        try:
                            d = datetime.strptime(t, "%Y-%m-%d").date()
                        except Exception:
                            bot.reply_to(message, "❌ Format: today / tomorrow / YYYY-MM-DD")
                            return
                        if d < today_d:
                            bot.reply_to(message, "❌ Past date allowed nahi.")
                            return
                    data["date"] = d.strftime("%Y-%m-%d")
                    set_sch_state(uid, {"flow": "schedule", "step": "repeat", "data": data})
                    bot.reply_to(message, "🔁 Repeat? (`once` / `daily`)", parse_mode="Markdown")
                    return

                if step == "repeat":
                    t = lo.strip()
                    if t not in ("once", "daily"):
                        bot.reply_to(message, "❌ `once` ya `daily` likho.", parse_mode="Markdown")
                        return
                    data["repeat"] = t

                    cur_ist = now_ist()
                    try:
                        sch_dt = datetime.strptime(data["date"], "%Y-%m-%d").replace(
                            hour=data["hour"], minute=data["minute"], tzinfo=IST_TZ)
                        if t == "once" and sch_dt < cur_ist - timedelta(minutes=1):
                            bot.reply_to(message,
                                f"❌ Ye time ({data['hour']:02d}:{data['minute']:02d} {data['date']}) nikal gaya hai. Naya time/date choose karo.")
                            set_sch_state(uid, {"flow": "schedule", "step": "time", "data": data})
                            return
                    except Exception:
                        pass

                    set_sch_state(uid, {"flow": "schedule", "step": "confirm", "data": data})
                    summary = (
                        "📋 *Schedule Summary*\n\n"
                        f"📝 *Message:* {data['text'][:150]}\n"
                        f"📬 *Target:* `{data['target']}`\n"
                        f"⏰ *Time:* {data['hour']:02d}:{data['minute']:02d} IST\n"
                        f"📅 *Date:* {data['date']}\n"
                        f"🔁 *Repeat:* {data['repeat']}\n\n"
                        "Confirm ke liye `yes` / cancel ke liye `cancel`."
                    )
                    bot.reply_to(message, summary, parse_mode="Markdown")
                    return

                if step == "confirm":
                    t = lo.strip()
                    if t in ("yes", "haan", "ha", "ok", "y"):
                        doc = {
                            "type": "scheduled_msg",
                            "text": data["text"],
                            "target": data["target"],
                            "hour": data["hour"],
                            "minute": data["minute"],
                            "date": data["date"],
                            "repeat": data["repeat"],
                            "created_by": uid,
                            "created_at": time.time(),
                            "sent": False,
                            "last_sent_date": None,
                            "active": True,
                            "retries": 0,
                        }
                        res = get_db().insert_one(doc)
                        sid = str(res.inserted_id)[-6:]
                        clear_sch_state(uid)
                        bot.reply_to(message,
                            f"✅ *Scheduled!*\nID: `{sid}`\n\n"
                            f"List dekhne ke liye: `sch list`\n"
                            f"Delete ke liye: `sch del {sid}`",
                            parse_mode="Markdown")
                        return
                    elif t in ("no", "nahi", "cancel", "n", "x"):
                        clear_sch_state(uid)
                        bot.reply_to(message, "❌ Schedule cancelled.")
                        return
                    else:
                        bot.reply_to(message, "❌ `yes` ya `cancel` bhejo.")
                        return

        # ===== SCHEDULE COMMANDS =====
        if lo.strip() in ("sch", "/sch", "schedule"):
            if not is_priv:
                bot.reply_to(message, "❌ Schedule sirf DM me set karo.")
                return
            if not adm:
                bot.reply_to(message, "❌ Sirf admin ke liye.")
                return
            if get_sch_state(uid):
                bot.reply_to(message, "⚠️ Ek flow pehle se chal raha hai. `cancel` likho ya complete karo.")
                return
            set_sch_state(uid, {"flow": "schedule", "step": "text", "data": {}})
            bot.reply_to(message, "📝 Message text bhejo jo bhejna hai.\n\n(cancel likh ke cancel karo)")
            return

        if lo.strip() in ("sch list", "/sch list", "schedule list"):
            if not adm:
                bot.reply_to(message, "❌ Sirf admin ke liye.")
                return
            schs = list(get_db().find({"type": "scheduled_msg", "active": True}).sort("created_at", -1))
            if not schs:
                bot.reply_to(message, "❌ Koi scheduled message nahi.")
                return
            lines = [f"📋 *Scheduled Messages* ({len(schs)})\n"]
            for s in schs:
                sid = str(s["_id"])[-6:]
                if s.get("repeat") == "once":
                    st_icon = "✅" if s.get("sent") else ("❗" if s.get("failed") else "⏳")
                else:
                    st_icon = "🔁"
                lines.append(f"{st_icon} `{sid}` — {s['hour']:02d}:{s['minute']:02d} {s.get('date','')} → `{s.get('target','main')}`")
                lines.append(f"   _{s['text'][:60]}_")
                if s.get("last_sent_date"):
                    lines.append(f"   Last sent: {s['last_sent_date']}")
                if s.get("failed"):
                    lines.append(f"   ❌ Failed: {s.get('error','')[:60]}")
                lines.append("")
            bot.reply_to(message, "\n".join(lines), parse_mode="Markdown")
            return

        if lo.strip().startswith(("sch del ", "/sch del ")):
            if not adm:
                bot.reply_to(message, "❌ Sirf admin ke liye.")
                return
            sid = lo.strip().split()[-1]
            found = None
            for s in get_db().find({"type": "scheduled_msg", "active": True}):
                if str(s["_id"]).endswith(sid):
                    found = s
                    break
            if not found:
                bot.reply_to(message, f"❌ ID `{sid}` nahi mila.", parse_mode="Markdown")
                return
            get_db().update_one({"_id": found["_id"]}, {"$set": {"active": False}})
            bot.reply_to(message, f"✅ Deleted schedule `{sid}`.", parse_mode="Markdown")
            return

        if lo.strip() in ("sch help", "/sch help", "schedule help"):
            bot.reply_to(message,
                "📅 *Schedule Help*\n\n"
                "`sch` — naya message schedule karo\n"
                "`sch list` — saare schedules dekho\n"
                "`sch del <id>` — schedule delete karo\n"
                "`cancel` — current flow cancel\n\n"
                "*Targets:* main / sr_all / all / sr:<gid> / chat:<gid>\n"
                "*Repeat:* once / daily",
                parse_mode="Markdown")
            return

        # ===== GROUP COMMANDS (ADMIN) =====
        if lo.startswith("group add "):
            if not adm:
                bot.reply_to(message, "❌ Sirf admin.")
                return
            gid = lo.replace("group add ", "").strip()
            if not gid.startswith("-"):
                bot.reply_to(message, "❌ Group ID `-` se shuru honi chahiye.")
                return
            if add_report_group(gid):
                bot.reply_to(message, f"✅ Report group added: `{gid}`\n\nTotal groups: {len(get_report_groups())}", parse_mode="Markdown")
            else:
                bot.reply_to(message, f"⚠️ Already exists: `{gid}`", parse_mode="Markdown")
            return

        if lo.startswith("group remove "):
            if not adm:
                bot.reply_to(message, "❌ Sirf admin.")
                return
            gid = lo.replace("group remove ", "").strip()
            if remove_report_group(gid):
                bot.reply_to(message, f"✅ Removed: `{gid}`\n\nBaaki: {len(get_report_groups())}", parse_mode="Markdown")
            else:
                bot.reply_to(message, f"⚠️ Nahi mila: `{gid}`", parse_mode="Markdown")
            return

        if lo.strip() in ("group list", "groups"):
            if not adm:
                bot.reply_to(message, "❌ Sirf admin.")
                return
            groups = get_report_groups()
            main = get_main_group_id()
            new_g = get_new_group_id()
            lines = [f"📋 Report Groups ({len(groups)})", ""]
            for i, g in enumerate(groups, 1):
                mark = " ⭐ MAIN" if g == main else ""
                lines.append(f"{i}. `{g}`{mark}")
            lines.append("")
            lines.append(f"Main group: `{main}`")
            lines.append(f"New group (inactive): `{new_g}`")
            lines.append("")
            lines.append("Commands: `group add -100...` / `group remove -100...` / `setmain -100...` / `testmain`")
            bot.reply_to(message, "\n".join(lines), parse_mode="Markdown")
            return

        if lo.startswith("setmain "):
            if not adm:
                bot.reply_to(message, "❌ Sirf admin.")
                return
            gid = lo.replace("setmain ", "").strip()
            if not gid.startswith("-"):
                bot.reply_to(message, "❌ Group ID `-` se shuru honi chahiye.")
                return
            set_main_group(gid)
            bot.reply_to(message, f"✅ Main group set: `{gid}`\n\nAb saare cron alerts yahan aayenge.", parse_mode="Markdown")
            return

        if lo.strip() in ("testmain", "test main"):
            if not adm:
                bot.reply_to(message, "❌ Sirf admin.")
                return
            try:
                bot.send_message(get_main_group_id(), "✅ Test: main group reachable hai.")
                bot.reply_to(message, f"✅ Success! Main group (`{get_main_group_id()}`) working hai.", parse_mode="Markdown")
            except Exception as e:
                bot.reply_to(message, f"❌ Fail: `{get_main_group_id()}`\nError: {str(e)[:200]}", parse_mode="Markdown")
            return

        if lo.strip() in ("mygroupid", "groupid", "id"):
            cid = message.chat.id
            is_rep = is_report_group(cid)
            is_main = str(cid) == get_main_group_id()
            info = f"🆔 Group ID: `{cid}`\n"
            info += f"📊 Report group: {'✅ Yes' if is_rep else '❌ No'}\n"
            info += f"⭐ Main group: {'✅ Yes' if is_main else '❌ No'}"
            bot.reply_to(message, info, parse_mode="Markdown")
            return

        # ===== MSISDN COMMANDS (ADMIN) =====
        mapm = re.match(r'^map\s+(\d{10,15})\s+(.+)$', lo)
        if mapm:
            if not adm:
                bot.reply_to(message, "❌ Sirf admin.")
                return
            msisdn = mapm.group(1)
            dist_token = mapm.group(2).strip()
            resolved, err = resolve_dist_name(dist_token)
            if err:
                bot.reply_to(message, err)
                return
            set_msisdn(msisdn, resolved)
            bot.reply_to(message, f"✅ Mapped: `{msisdn}` → `{resolved}`", parse_mode="Markdown")
            return

        if lo.strip() in ("maplist", "map list"):
            if not adm:
                bot.reply_to(message, "❌ Sirf admin.")
                return
            m = get_msisdn_map()
            if not m:
                bot.reply_to(message, "❌ Koi mapping nahi.")
                return
            lines = ["📱 MSISDN Mapping", ""]
            for ms, name in sorted(m.items()):
                lines.append(f"• `{ms}` → `{name}`")
            lines.append("")
            lines.append("Add: `map 9997389467 se`")
            lines.append("Remove: `unmap 9997389467`")
            bot.reply_to(message, "\n".join(lines), parse_mode="Markdown")
            return

        umm = re.match(r'^unmap\s+(\d{10,15})$', lo)
        if umm:
            if not adm:
                bot.reply_to(message, "❌ Sirf admin.")
                return
            if unset_msisdn(umm.group(1)):
                bot.reply_to(message, f"✅ Removed mapping: `{umm.group(1)}`", parse_mode="Markdown")
            else:
                bot.reply_to(message, f"⚠️ Nahi mila: `{umm.group(1)}`", parse_mode="Markdown")
            return

        # ===== IGNORE / UNIGNORE =====
        ignm = re.match(r'^ignore\s+(.+)$', lo)
        if ignm:
            if not adm:
                bot.reply_to(message, "❌ Sirf admin.")
                return
            resolved, err = resolve_dist_name(ignm.group(1).strip())
            if err:
                bot.reply_to(message, err)
                return
            igs = get_settings().get("ignored_names", [])
            if resolved not in igs:
                igs.append(resolved)
                upd_setting("ignored_names", igs)
            bot.reply_to(message, f"✅ Ignored: `{resolved}`\n\n⚠️ Historical data charts me nahi dikhega.", parse_mode="Markdown")
            return

        unigm = re.match(r'^unignore\s+(.+)$', lo)
        if unigm:
            if not adm:
                bot.reply_to(message, "❌ Sirf admin.")
                return
            resolved, err = resolve_dist_name(unigm.group(1).strip())
            if err:
                bot.reply_to(message, err)
                return
            igs = get_settings().get("ignored_names", [])
            if resolved in igs:
                igs.remove(resolved)
                upd_setting("ignored_names", igs)
                bot.reply_to(message, f"✅ Unignored: `{resolved}`", parse_mode="Markdown")
            else:
                bot.reply_to(message, f"⚠️ Nahi tha ignored: `{resolved}`", parse_mode="Markdown")
            return

        # ===== SAVE AS / DELETE / WHO AM I =====
        savem = re.search(r'save\s+as\s+(\d{1,2})\s*([a-z]+)\s*(\d{1,2})(?::(\d{2}))?', lo)
        if savem and message.reply_to_message and adm:
            try:
                dyy = int(savem.group(1))
                mstr = savem.group(2).lower()[:3]
                hr = int(savem.group(3))
                mi = int(savem.group(4)) if savem.group(4) else 0
                if mstr not in MON:
                    bot.reply_to(message, "❌ Month samjha nahi. Jaise: save as 1 oct 22 baje")
                    return
                yr = today_ist().year
                dt = datetime(yr, MON[mstr], dyy, hr, mi, tzinfo=IST_TZ)
                ts = dt.timestamp()
                orig = message.reply_to_message.text or ""
                p_mnp = parse_mnp(orig)
                p_bal = parse_bal(orig)
                if p_mnp:
                    get_db().insert_one({"text": orig, "timestamp": ts, "date_str": ts_str(ts), "parsed": p_mnp})
                    invalidate_dist_cache()
                    bot.reply_to(message, f"✅ MNP Report saved: {dt.strftime('%d %b %Y %H:%M')}")
                elif p_bal:
                    get_db().insert_one({"text": orig, "timestamp": ts, "date_str": ts_str(ts), "type": "balance", "parsed": p_bal})
                    bot.reply_to(message, f"✅ Balance Report saved: {dt.strftime('%d %b %Y %H:%M')}")
                else:
                    bot.reply_to(message, "❌ Ye MNP ya Balance report nahi hai.")
            except Exception as ee:
                bot.reply_to(message, f"❌ Error: {str(ee)}")
            return

        if lo.strip() in ["delete last", "last delete", "undo"]:
            if not adm:
                bot.reply_to(message, "❌ Sirf admin.")
                return
            last = list(get_db().find({"text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", -1).limit(1))
            if not last:
                bot.reply_to(message, "❌ Koi report nahi.")
                return
            doc = last[0]
            get_db().delete_one({"_id": doc["_id"]})
            bot.reply_to(message, f"✅ Deleted report: {doc.get('date_str', '')}")
            return

        if lo.strip() in ["who am i", "main kaun hu", "mera role"]:
            r = "👑 Owner/Admin" if adm else "👤 Normal User"
            bot.reply_to(message, f"{r}\n\nUsername: @{un or 'not set'}\nUser ID: {uid}\nName: {fname}")
            return

        # ===== MENU =====
        if lo.strip() in ["/start", "/menu", "menu", "start", "help", "commands"]:
            if not check_perm("menu", adm):
                bot.reply_to(message, "❌ Menu currently disabled hai.")
                return
            kb = build_main_menu_kb(adm)
            bot.reply_to(message, "🤖 DTR Mainpuri Bot Menu\n\nKya dekhna chahte ho?", reply_markup=kb)
            return

        # ===== PART 9 CONTINUES HERE =====
        _handle_part2(message, text, lo, ct, adm, uid, un, is_priv, is_tag, is_rep_bot)

    except Exception as e:
        try:
            bot.reply_to(message, "Error: " + str(e))
        except Exception:
            pass

# ==================== PART 8 END ====================
# ============================================================
# Part 9/10: _handle_part2() — Remaining Commands & Helpers
# ============================================================

def format_target_status():
    s = get_settings()
    known = _known_dist_names()
    lines = ["🎯 Current Targets", ""]
    for period, plabel in [("day", "📆 Daily"), ("week", "📊 Weekly"), ("month", "📅 Monthly")]:
        lines.append(plabel + ":")
        items = {}
        for k, v in s.items():
            prefix = f"target_{period}_"
            if k.startswith(prefix) and v:
                name_key = k[len(prefix):]
                display = None
                for n in known:
                    if sanitize_key(n) == name_key:
                        display = n
                        break
                if not display and name_key == "uday":
                    display = "Uday Comm Agr"
                if not display and name_key == "mv":
                    display = "Maa Vaishno Telecom"
                if display and normalize_name(display) not in items:
                    items[normalize_name(display)] = (display, v)
        if items:
            for norm in sort_dists(items.keys()):
                display, v = items[norm]
                lines.append(f"{get_dist_emoji(display)} {display}: {v}")
        else:
            lines.append("  (koi target set nahi)")
        lines.append("")
    return "\n".join(lines)


def _handle_part2(message, text, lo, ct, adm, uid, un, is_priv, is_tag, is_rep_bot):
    """handle() ka baaki hissa: graphs, reports, achievements, projections, etc."""
    try:
        # ===== DISTRIBUTOR-SPECIFIC CHARTS =====
        dist_pattern = get_dist_pattern()
        dcm = re.search(rf'({dist_pattern}).*\b(bar|line)\b', lo, re.I)
        if dcm and ("chart" in lo or "graph" in lo or lo.strip().startswith(dcm.group(1))):
            if not check_perm("graphs", adm):
                bot.reply_to(message, "❌ Currently disabled.")
                return
            dist = dcm.group(1)
            ctype = dcm.group(2)
            mtd = "mtd" in lo
            dy = 7
            d = re.search(r'(\d{1,2})\s*(?:din|days)', lo)
            if d:
                dy = int(d.group(1))
            bot.send_message(message.chat.id, "⏳ Chart ban raha hai...")
            try:
                url = dist_chart(dist, ctype, dy, mtd=mtd)
                if url:
                    bot.send_photo(message.chat.id, url)
                else:
                    bot.send_message(message.chat.id, f"❌ '{dist}' ka chart nahi ban paya.")
            except Exception as ge:
                bot.send_message(message.chat.id, f"Chart error: {str(ge)}")
            return

        # ===== CUSTOM RANGE REPORT =====
        if "report" in lo and (" se " in lo or " to " in lo):
            sd, ed = parse_range(lo)
            if sd and ed:
                bot.reply_to(message, custom_range(sd, ed))
                return

        # ===== MOM =====
        if ("month compare" in lo or "mtd vs last" in lo or "mom" in lo or
                ("month" in lo and "compare" in lo)):
            bot.reply_to(message, mom_compare())
            return

        # ===== BEST/WORST =====
        if "best day" in lo or "worst day" in lo or "best/worst" in lo:
            dy = 30
            d = re.search(r'(\d{1,2})\s*(?:din|days)', lo)
            if d:
                dy = int(d.group(1))
            bot.reply_to(message, best_worst(dy))
            return

        # ===== PEAK HOURS =====
        if any(w in lo for w in ["peak hour", "peak hours", "peak time", "kis time sabse zyada"]):
            if not check_perm("peak_hours", adm):
                bot.reply_to(message, "❌ Currently disabled.")
                return
            today = today_ist()
            day_found = None
            if "kal" in lo or "yesterday" in lo:
                day_found = today - timedelta(days=1)
            elif "aaj" in lo or "today" in lo:
                day_found = today
            elif "parso" in lo:
                day_found = today - timedelta(days=2)
            else:
                dm = re.search(r'(\d{1,2})\s*([a-z]{3,9})', lo)
                if dm:
                    try:
                        dyy = int(dm.group(1))
                        mstr = dm.group(2).lower()[:3]
                        if mstr in MON and 1 <= dyy <= 31:
                            yr = today.year
                            cand = datetime(yr, MON[mstr], dyy).date()
                            if cand > today:
                                cand = datetime(yr - 1, MON[mstr], dyy).date()
                            day_found = cand
                    except Exception:
                        pass
            if day_found:
                bot.reply_to(message, peak_hour_for_date(day_found))
                return
            dy = 7
            d = re.search(r'(\d{1,2})\s*(?:din|days)', lo)
            if d:
                dy = int(d.group(1))
            bot.reply_to(message, peak_hours(dy))
            return

        # ===== WORKING HOURS =====
        whm = re.search(r'working\s*hours?\s*(\d{1,2})(?::(\d{2}))?\s*(?:se|to|-)\s*(\d{1,2})(?::(\d{2}))?', lo)
        if whm and (is_tag or is_priv):
            if not check_perm("working_hours", adm):
                bot.reply_to(message, "❌ Sirf admins.")
                return
            a = int(whm.group(1)) + (int(whm.group(2)) / 60 if whm.group(2) else 0)
            b = int(whm.group(3)) + (int(whm.group(4)) / 60 if whm.group(4) else 0)
            set_wh(a, b)
            bot.reply_to(message, f"✅ Working hours set: {int(a)}:00 se {int(b)}:00")
            return

        if ("working hours" in lo or "working hrs" in lo) and any(w in lo for w in ["status", "kitna", "check", "dikhao"]):
            a, b = get_wh()
            bot.reply_to(message, f"⏰ Current working hours: {int(a)}:00 se {int(b)}:00")
            return

        # ===== TARGET SETTING (short name / full name, case-insensitive) =====
        # Weekly: "se week tgt 500" / "SE WEEK TGT 500"
        wtm = re.search(rf'^({dist_pattern})\s+week\s+(?:target|tgt)\s+(\d+)$', lo, re.I)
        if wtm and (is_tag or is_priv):
            if not check_perm("target_set", adm):
                bot.reply_to(message, "❌ Sirf admins.")
                return
            resolved, err = resolve_dist_name(wtm.group(1))
            if err:
                bot.reply_to(message, err)
                return
            v = int(wtm.group(2))
            set_target(resolved, v, "week")
            invalidate_dist_cache()
            bot.reply_to(message, f"✅ {resolved} Weekly Target set: {v}")
            return

        # Monthly: "se month tgt 2000"
        mtm = re.search(rf'^({dist_pattern})\s+month\s+(?:target|tgt)\s+(\d+)$', lo, re.I)
        if mtm and (is_tag or is_priv):
            if not check_perm("target_set", adm):
                bot.reply_to(message, "❌ Sirf admins.")
                return
            resolved, err = resolve_dist_name(mtm.group(1))
            if err:
                bot.reply_to(message, err)
                return
            v = int(mtm.group(2))
            set_target(resolved, v, "month")
            invalidate_dist_cache()
            bot.reply_to(message, f"✅ {resolved} Monthly Target set: {v}")
            return

        # Daily: "se tgt 100" / "se target 100"
        tg = re.search(rf'^({dist_pattern})\s+(?:target|tgt)\s+(\d+)$', lo, re.I)
        if tg and (is_tag or is_priv):
            if not check_perm("target_set", adm):
                bot.reply_to(message, "❌ Sirf admins.")
                return
            resolved, err = resolve_dist_name(tg.group(1))
            if err:
                bot.reply_to(message, err)
                return
            v = int(tg.group(2))
            set_target(resolved, v, "day")
            invalidate_dist_cache()
            bot.reply_to(message, f"✅ {resolved} Daily Target set: {v}")
            return

        # Reverse: "target set se 100" / "tgt se 100"
        tg2 = re.search(rf'^(?:target|tgt)\s+(?:set\s+)?({dist_pattern})\s+(\d+)$', lo, re.I)
        if tg2 and (is_tag or is_priv):
            if not check_perm("target_set", adm):
                bot.reply_to(message, "❌ Sirf admins.")
                return
            resolved, err = resolve_dist_name(tg2.group(1))
            if err:
                bot.reply_to(message, err)
                return
            v = int(tg2.group(2))
            set_target(resolved, v, "day")
            invalidate_dist_cache()
            bot.reply_to(message, f"✅ {resolved} Daily Target set: {v}")
            return

        # Target status
        if ("target" in lo or "tgt" in lo) and any(w in lo for w in ["status", "kitna", "check", "dikhao"]):
            bot.reply_to(message, format_target_status())
            return

        # ===== STOCK CHECK =====
        if any(w in lo for w in ["stock check", "stock alert", "balance check", "low stock", "stock status"]):
            if not check_perm("stock_check", adm):
                bot.reply_to(message, "❌ Currently disabled.")
                return
            th = get_settings().get("stock_threshold", 3)
            t2 = re.search(r'threshold\s*(\d+)', lo)
            if t2:
                th = int(t2.group(1))
            bot.reply_to(message, stock_chk(th))
            return

        stm = re.search(r'stock\s*threshold\s*(\d+)', lo)
        if stm and (is_tag or is_priv):
            if not check_perm("stock_threshold", adm):
                bot.reply_to(message, "❌ Sirf admins.")
                return
            upd_setting("stock_threshold", int(stm.group(1)))
            bot.reply_to(message, f"✅ Stock alert threshold set: {stm.group(1)} din")
            return

        # ===== GROWTH =====
        if any(w in lo for w in ["growth", "growth rate", "kitne percent badha", "kitna badha", "vikas"]):
            if not check_perm("performance", adm):
                bot.reply_to(message, "❌ Currently disabled.")
                return
            if any(w in lo for w in ["month", "mahine", "mahina"]):
                bot.reply_to(message, growth("month"))
            else:
                bot.reply_to(message, growth("week"))
            return

        # ===== MONTH ACHIEVEMENT =====
        if "month" in lo and any(w in lo for w in ["ach", "achievement"]):
            if not check_perm("performance", adm):
                bot.reply_to(message, "❌ Currently disabled.")
                return
            send_mtd_with_btn(message.chat.id, reply_to_msg=message)
            return

        if "mahine" in lo and any(w in lo for w in ["ach", "achievement", "performance"]):
            if not check_perm("performance", adm):
                bot.reply_to(message, "❌ Currently disabled.")
                return
            send_mtd_with_btn(message.chat.id, reply_to_msg=message)
            return

        # ===== WEEK ACHIEVEMENT =====
        if "week" in lo and any(w in lo for w in ["ach", "achievement"]):
            if not check_perm("performance", adm):
                bot.reply_to(message, "❌ Currently disabled.")
                return
            bot.reply_to(message, week_ach())
            return

        if "hafte" in lo and any(w in lo for w in ["ach", "achievement", "performance"]):
            if not check_perm("performance", adm):
                bot.reply_to(message, "❌ Currently disabled.")
                return
            bot.reply_to(message, week_ach())
            return

        # ===== CUSTOM REPORT (per distributor) =====
        cr = re.search(rf'^({dist_pattern})\s*(?:ka\s*)?report(?:\s+\d+\s*(?:din|days))?$', lo, re.I)
        if cr:
            if not check_perm("custom_report", adm):
                bot.reply_to(message, "❌ Currently disabled.")
                return
            dy = 7
            d = re.search(r'(\d{1,2})\s*(?:din|days)', lo)
            if d:
                dy = int(d.group(1))
            bot.reply_to(message, cust_rep(cr.group(1), dy))
            return

        # ===== PROJECTIONS =====
        if any(w in lo for w in ["projection", "prediction", "predict", "forecast", "anuman"]):
            if not check_perm("projections", adm):
                bot.reply_to(message, "❌ Currently disabled.")
                return
            dm = re.search(r'(\d{1,2})\s*([a-z]{3,9})', lo)
            if dm:
                try:
                    dyy = int(dm.group(1))
                    mstr = dm.group(2).lower()[:3]
                    if mstr in MON and 1 <= dyy <= 31:
                        bot.reply_to(message, proj_till(dyy, MON[mstr]))
                        return
                except Exception:
                    pass
            if any(w in lo for w in ["week", "hafte", "saaptah"]):
                bot.reply_to(message, proj_week())
            elif any(w in lo for w in ["month", "mahine", "mahina", "maasik", "mtd"]):
                bot.reply_to(message, proj_month())
            else:
                bot.reply_to(message, projection("day"))
            return

        # ===== FTD ACHIEVEMENT =====
        if any(w in lo for w in ["ftd", "aaj ka"]):
            if not check_perm("performance", adm):
                bot.reply_to(message, "❌ Currently disabled.")
                return
            bot.reply_to(message, day_ach())
            return

        # ===== ACHIEVEMENT (perf alert) =====
        if any(w in lo for w in ["ach", "achievement", "achiv", "achiev"]):
            if not check_perm("performance", adm):
                bot.reply_to(message, "❌ Currently disabled.")
                return
            t = ext_time(lo)
            bot.reply_to(message, perf_alert(t[0], t[1]) if t else perf_alert())
            return

        hp = any(w in lo for w in ["performance", "perfomance", "alert"])
        hc = any(w in lo for w in ["check", "karo", "do", "batao", "dikhao", "dekho"])
        if hp and hc:
            if not check_perm("performance", adm):
                bot.reply_to(message, "❌ Currently disabled.")
                return
            t = ext_time(lo)
            bot.reply_to(message, perf_alert(t[0], t[1]) if t else perf_alert())
            return

        if "till" in lo and any(w in lo for w in ["check", "performance", "alert"]):
            if not check_perm("performance", adm):
                bot.reply_to(message, "❌ Currently disabled.")
                return
            t = ext_time(lo)
            bot.reply_to(message, perf_alert(t[0], t[1]) if t else perf_alert())
            return

        # ===== GRAPHS (bar/line only, pie removed) =====
        if any(w in lo for w in ["graph", "chart"]):
            if not check_perm("graphs", adm):
                bot.reply_to(message, "❌ Currently disabled.")
                return
            dy = 7
            d = re.search(r'(\d{1,2})\s*(?:din|days)', lo)
            if d:
                dy = int(d.group(1))
            wb = "bar" in lo or "column" in lo
            wl = "line" in lo or "trend" in lo
            mtd = "mtd" in lo
            wa = any(w in lo for w in ["sabhi", "full", "teeno", "all", "sab", "sare"])
            bot.send_message(message.chat.id, "⏳ Graph ban raha hai...")
            if wa or (wb and wl):
                ts = ["bar", "line"]
            elif wl:
                ts = ["line"]
            else:
                ts = ["bar"]
            for t in ts:
                try:
                    u = bar_chart(dy, mtd=mtd) if t == "bar" else line_chart(dy, mtd=mtd)
                    bot.send_photo(message.chat.id, u)
                    time.sleep(1)
                except Exception as ge:
                    bot.send_message(message.chat.id, f"Graph error ({t}): {str(ge)}")
            return

        # ===== WEEKLY/MONTHLY SUMMARY =====
        if "weekly" in lo or "hafte ka summary" in lo or "hafte ki summary" in lo:
            if not check_perm("weekly_summary", adm):
                bot.reply_to(message, "❌ Currently disabled.")
                return
            bot.reply_to(message, weekly_sum())
            try:
                bot.send_photo(message.chat.id, line_chart(7))
            except Exception:
                pass
            return

        if "monthly" in lo or "mahine ka summary" in lo or "mahine ki summary" in lo:
            if not check_perm("weekly_summary", adm):
                bot.reply_to(message, "❌ Currently disabled.")
                return
            bot.reply_to(message, monthly_sum())
            try:
                bot.send_photo(message.chat.id, line_chart(mtd=True))
            except Exception:
                pass
            return

        # ===== COMPARE =====
        if any(w in lo for w in ["compare", "farq", "antar", "difference"]):
            if not check_perm("compare", adm):
                bot.reply_to(message, "❌ Currently disabled.")
                return
            parts = re.split(r'\baur\b|\bor\b|\bya\b|\band\b|\bvs\b|\bse\b', lo)
            an = []
            for p in parts:
                t = ext_time(p)
                d = ext_date(p)
                if t or d:
                    an.append((d, t))
            if len(an) >= 2:
                today = today_ist()
                a1, a2 = an[0], an[1]
                d1 = a1[0] or (today - timedelta(days=1))
                d2 = a2[0] or today
                t1 = a1[1] or (12, 0)
                t2 = a2[1] or (12, 0)
                r1 = find_rep(d1, t1[0], t1[1])
                r2 = find_rep(d2, t2[0], t2[1])
                if not r1:
                    bot.reply_to(message, f"❌ {d1.strftime('%d %b')} {t1[0]:02d}:{t1[1]:02d} ke aas-paas koi MNP report nahi mili.")
                    return
                if not r2:
                    bot.reply_to(message, f"❌ {d2.strftime('%d %b')} {t2[0]:02d}:{t2[1]:02d} ke aas-paas koi MNP report nahi mili.")
                    return
                l1 = f"{d1.strftime('%d %b')} {t1[0]:02d}:{t1[1]:02d}"
                l2 = f"{d2.strftime('%d %b')} {t2[0]:02d}:{t2[1]:02d}"
                bot.reply_to(message, cmp_text(r1, r2, l1, l2))
                return
            lt = list(get_db().find({"text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", -1).limit(2))
            if len(lt) >= 2:
                bot.reply_to(message, cmp_text(lt[1], lt[0]))
                return
            bot.reply_to(message, "❌ Database mein kam se kam 2 MNP reports chahiye.")
            return

        # ===== AI FALLBACK =====
        r = client.chat.completions.create(
            messages=[
                {"role": "system", "content": "You are a helpful Telegram assistant. Reply in same language. Answer in 1-3 lines."},
                {"role": "user", "content": ct}
            ], model="openai/gpt-oss-20b")
        bot.reply_to(message, r.choices[0].message.content)

    except Exception as e:
        try:
            bot.reply_to(message, "Error: " + str(e))
        except Exception:
            pass


# ==================== HELPER FUNCTIONS FOR PART 2 ====================

def ext_time(t):
    L = t.lower()
    m = re.search(r'(\d{1,2})[:\.](\d{2})', L)
    if m:
        return ampm(L, m.start(), int(m.group(1))), int(m.group(2))
    m = re.search(r'(\d{1,2})\s*(?:baje|bje|pm|am|bajkar)', L)
    if m:
        return ampm(L, m.start(), int(m.group(1))), 0
    return None


def ampm(t, i, h):
    if h >= 13:
        return h
    if h == 12:
        c = t[max(0, i - 20):i + 30]
        return 0 if re.search(r'raat|night', c) else 12
    c = t[max(0, i - 20):i + 30]
    if re.search(r'subah|subha|morning|\bam\b', c):
        return h
    if re.search(r'dophar|dopahar|afternoon', c):
        return h + 12 if h < 12 else h
    if re.search(r'shaam|sham|evening', c):
        return h + 12 if h < 12 else h
    if re.search(r'raat|night|\bpm\b', c):
        return h + 12 if h < 12 else h
    return h


def ext_date(t):
    L = t.lower()
    td = today_ist()
    if re.search(r'\bkal\b', L) or "yesterday" in L:
        return td - timedelta(days=1)
    if re.search(r'\baaj\b', L) or "today" in L or "abhi" in L:
        return td
    if re.search(r'\bparso\b', L):
        return td - timedelta(days=2)
    m = re.search(r'(\d{1,2})\s*(?:st|nd|rd|th)?\s*([a-z]+)', L)
    if m and m.group(2)[:3] in MON:
        try:
            mon_num = MON[m.group(2)[:3]]
            c = datetime(td.year, mon_num, int(m.group(1))).date()
            if c > td:
                c = datetime(td.year - 1, mon_num, int(m.group(1))).date()
            return c
        except Exception:
            pass
    return None


def best_worst(days=30):
    d = daily_data(days)
    labels = d["labels"]
    totals = d["total"]
    nz = [(labels[i], totals[i]) for i in range(len(totals)) if totals[i] > 0]
    if not nz:
        return "❌ Koi data nahi."
    best = max(nz, key=lambda x: x[1])
    worst = min(nz, key=lambda x: x[1])
    return "\n".join([
        f"🏆 Best/Worst Day (Last {days} Days)",
        "",
        f"🥇 Best day: {best[0]} — {best[1]} MNP",
        f"📉 Worst day: {worst[0]} — {worst[1]} MNP",
    ])


def peak_hour_for_date(target_date):
    ws_h, we_h = 7, 21
    s = day_start_ts(target_date)
    e = s + 86400
    reps = list(get_db().find({
        "timestamp": {"$gte": s, "$lt": e},
        "text": {"$regex": "FTA MNP|FTD"}
    }).sort("timestamp", 1))
    if len(reps) < 2:
        return f"❌ {target_date.strftime('%d %b')} ke liye kam se kam 2 reports chahiye."

    hr_total, partner_hr = {}, {}
    prev_data, prev_ts = {}, None
    for r in reps:
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if not p:
            continue
        ct = (p.get("total") or {}).get("total", 0)
        h = ts_to_ist(prev_ts).hour if prev_ts else 0

        if prev_data.get("total", 0) > 0 and prev_ts and ws_h <= h < we_h:
            diff = ct - prev_data["total"]
            if diff > 0:
                hr_total[h] = hr_total.get(h, 0) + diff

        for n, v_dict in p.get("distributors", {}).items():
            norm = normalize_name(n)
            curr = v_dict.get("total", 0)
            if prev_data.get(norm, 0) > 0 and prev_ts and ws_h <= h < we_h:
                diff = curr - prev_data[norm]
                if diff > 0:
                    partner_hr.setdefault(norm, {})
                    partner_hr[norm][h] = partner_hr[norm].get(h, 0) + diff

        prev_data["total"] = ct
        for n, v in p.get("distributors", {}).items():
            prev_data[normalize_name(n)] = v.get("total", 0)
        prev_ts = r["timestamp"]

    if not hr_total:
        return f"❌ {target_date.strftime('%d %b')} ko working hours (7 AM - 9 PM) me koi growth nahi mili."

    ranked = sorted(hr_total.items(), key=lambda x: -x[1])
    lines = [f"🕐 Peak Hours ({target_date.strftime('%d %b %Y')})", "⏰ 7:00 AM - 9:00 PM", "", "🌟 Overall (Total):"]
    for i, (h, val) in enumerate(ranked[:3], 1):
        medal = "🥇" if i == 1 else "🥈" if i == 2 else "🥉"
        lines.append(f"{medal} {h:02d}:00 - {h+1:02d}:00 → +{val} MNP")

    if partner_hr:
        lines.append("\n👥 Partner-wise:")
        for norm in sort_dists(partner_hr.keys()):
            hrs = partner_hr[norm]
            display = get_display_name(norm)
            p_ranked = sorted(hrs.items(), key=lambda x: -x[1])
            if p_ranked:
                lines.append(f"\n{get_dist_emoji(display)} {display}:")
                for i, (h, val) in enumerate(p_ranked[:2], 1):
                    lines.append(f"  {i}. {h:02d}:00 - {h+1:02d}:00 (+{val} MNP)")

    return "\n".join(lines)


def peak_hours(days=7):
    ws_h, we_h = 7, 21
    start_d = today_ist() - timedelta(days=days - 1)
    us = day_start_ts(start_d)
    reps = list(get_db().find({"timestamp": {"$gte": us}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
    if not reps:
        return "❌ Koi report nahi mili."

    bd = {}
    for r in reps:
        k = ts_to_ist(r["timestamp"]).strftime("%Y-%m-%d")
        bd.setdefault(k, []).append(r)

    hr_total, hr_days = {}, {}
    partner_hr, partner_hr_days = {}, {}

    for k, rr in bd.items():
        prev_data, prev_ts = {}, None
        day_hours, day_partner_hours = set(), {}

        for r in rr:
            p = r.get("parsed") or parse_mnp(r.get("text", ""))
            if not p:
                continue

            ct = (p.get("total") or {}).get("total", 0)
            h = ts_to_ist(prev_ts).hour if prev_ts else 0

            # Overall logic
            if prev_data.get("total", 0) > 0 and prev_ts and ws_h <= h < we_h:
                d = ct - prev_data["total"]
                if d > 0:
                    hr_total[h] = hr_total.get(h, 0) + d
                    day_hours.add(h)

            # Partner-wise logic
            for n, v_dict in p.get("distributors", {}).items():
                norm = normalize_name(n)
                curr = v_dict.get("total", 0)
                if prev_data.get(norm, 0) > 0 and prev_ts and ws_h <= h < we_h:
                    diff = curr - prev_data[norm]
                    if diff > 0:
                        partner_hr.setdefault(norm, {})
                        partner_hr[norm][h] = partner_hr[norm].get(h, 0) + diff
                        day_partner_hours.setdefault(norm, set()).add(h)

            prev_data["total"] = ct
            for n, v in p.get("distributors", {}).items():
                prev_data[normalize_name(n)] = v.get("total", 0)
            prev_ts = r["timestamp"]

        for h in day_hours:
            hr_days[h] = hr_days.get(h, 0) + 1
        for norm, hrs_set in day_partner_hours.items():
            partner_hr_days.setdefault(norm, {})
            for h in hrs_set:
                partner_hr_days[norm][h] = partner_hr_days[norm].get(h, 0) + 1

    if not hr_total:
        return "❌ Working hours (7 AM - 9 PM) me koi data nahi mila."

    # Overall Top 3
    combined = sorted([(h, int(tot / hr_days.get(h, 1))) for h, tot in hr_total.items()], key=lambda x: -x[1])
    lines = [f"🕐 Peak Hours (Last {days} Days)", "⏰ 7:00 AM - 9:00 PM", "", "🌟 Overall (Total):"]
    for i, (h, avg) in enumerate(combined[:3], 1):
        lines.append(f"{'🥇' if i==1 else '🥈' if i==2 else '🥉'} {h:02d}:00 - {h+1:02d}:00 → avg {avg} MNP")

    # Partner-wise Top 2
    lines.append("\n👥 Partner-wise:")
    for norm in sort_dists(partner_hr.keys()):
        hrs = partner_hr[norm]
        display = get_display_name(norm)
        p_days = partner_hr_days.get(norm, {})
        p_combined = sorted([(h, int(tot / p_days.get(h, 1))) for h, tot in hrs.items()], key=lambda x: -x[1])
        if p_combined:
            lines.append(f"\n{get_dist_emoji(display)} {display}:")
            for i, (h, avg) in enumerate(p_combined[:2], 1):
                lines.append(f"  {i}. {h:02d}:00 - {h+1:02d}:00 (avg {avg}/din)")

    return "\n".join(lines)


def send_mtd_with_btn(chat_id, reply_to_msg=None):
    text = month_ach()
    s = get_settings()
    has_tgt = any(k.startswith("target_month_") and v for k, v in s.items())
    if has_tgt:
        kb = InlineKeyboardMarkup(row_width=1)
        kb.add(InlineKeyboardButton("📊 Daily Required as per Gap", callback_data="gap_daily"))
        if reply_to_msg:
            bot.reply_to(reply_to_msg, text, reply_markup=kb)
        else:
            bot.send_message(chat_id, text, reply_markup=kb)
    else:
        if reply_to_msg:
            bot.reply_to(reply_to_msg, text)
        else:
            bot.send_message(chat_id, text)

# ==================== PART 9 END ====================
# ============================================================
# Part 10/10: Callback Handlers, Welcome, Targets, Webhook
# ============================================================

# ==================== CALLBACK HANDLERS ====================

@bot.callback_query_handler(func=lambda c: True)
def cb(call):
    try:
        bot.answer_callback_query(call.id)
        cid = call.message.chat.id
        mid = call.message.message_id
        d = call.data
        uid = call.from_user.id
        un = call.from_user.username
        adm = is_admin(uid, un)

        # ===== MAIN MENU =====
        if d == "menu_main":
            kb = build_main_menu_kb(adm)
            try:
                bot.edit_message_text("🤖 DTR Mainpuri Bot Menu\n\nKya dekhna chahte ho?", cid, mid, reply_markup=kb)
            except Exception:
                bot.send_message(cid, "🤖 DTR Mainpuri Bot Menu\n\nKya dekhna chahte ho?", reply_markup=kb)
            return

        # ===== GRAPHS MENU (Bar/Line only, no Pie) =====
        if d == "menu_graphs":
            kb = InlineKeyboardMarkup(row_width=2)
            kb.add(
                InlineKeyboardButton("📊 Bar", callback_data="graph_bar"),
                InlineKeyboardButton("📈 Line", callback_data="graph_line"),
            )
            kb.add(
                InlineKeyboardButton("📊 MTD Bar", callback_data="graph_bar_mtd"),
                InlineKeyboardButton("📈 MTD Line", callback_data="graph_line_mtd"),
            )
            kb.add(InlineKeyboardButton("🔙 Back to Menu", callback_data="menu_main"))
            try:
                bot.edit_message_text("📊 Graphs Menu\n\nKaunsa graph chahiye?", cid, mid, reply_markup=kb)
            except Exception:
                bot.send_message(cid, "📊 Graphs Menu\n\nKaunsa graph chahiye?", reply_markup=kb)
            return

        # ===== GRAPH CALLBACKS =====
        if d in ("graph_bar", "graph_line", "graph_bar_mtd", "graph_line_mtd"):
            if not check_perm("graphs", adm):
                bot.send_message(cid, "❌ Currently disabled hai.")
                return
            mtd = d.endswith("_mtd")
            if "bar" in d:
                try:
                    bot.send_photo(cid, bar_chart(7, mtd=mtd))
                except Exception as e:
                    bot.send_message(cid, f"Graph error: {str(e)}")
            else:
                try:
                    bot.send_photo(cid, line_chart(7, mtd=mtd))
                except Exception as e:
                    bot.send_message(cid, f"Graph error: {str(e)}")
            return

        # ===== PROJECTION MENU =====
        if d == "menu_proj":
            if not check_perm("projections", adm):
                bot.send_message(cid, "❌ Currently disabled hai.")
                return
            kb = InlineKeyboardMarkup(row_width=1)
            kb.add(
                InlineKeyboardButton("📊 FTD Projection (Aaj)", callback_data="proj_ftd"),
                InlineKeyboardButton("📅 Weekly Projection", callback_data="proj_week"),
                InlineKeyboardButton("📅 MTD Projection", callback_data="proj_month"),
                InlineKeyboardButton("🔙 Back to Menu", callback_data="menu_main"),
            )
            try:
                bot.edit_message_text("📈 Projection Menu\n\nKya dekhna chahte ho?", cid, mid, reply_markup=kb)
            except Exception:
                bot.send_message(cid, "📈 Projection Menu\n\nKya dekhna chahte ho?", reply_markup=kb)
            return

        if d == "proj_ftd":
            if not check_perm("projections", adm):
                bot.send_message(cid, "❌ Currently disabled hai.")
                return
            bot.send_message(cid, projection("day"))
            return

        if d == "proj_week":
            if not check_perm("projections", adm):
                bot.send_message(cid, "❌ Currently disabled hai.")
                return
            bot.send_message(cid, proj_week())
            return

        if d == "proj_month":
            if not check_perm("projections", adm):
                bot.send_message(cid, "❌ Currently disabled hai.")
                return
            bot.send_message(cid, proj_month())
            return

        # ===== PERFORMANCE MENU =====
        if d == "menu_perf":
            if not check_perm("performance", adm):
                bot.send_message(cid, "❌ Currently disabled hai.")
                return
            kb = InlineKeyboardMarkup(row_width=1)
            kb.add(
                InlineKeyboardButton("📊 FTD Achievement", callback_data="perf_ftd"),
                InlineKeyboardButton("📅 Weekly Achievement", callback_data="perf_week"),
                InlineKeyboardButton("📅 MTD Achievement", callback_data="perf_month"),
                InlineKeyboardButton("⚠️ Performance Check", callback_data="perf_check"),
                InlineKeyboardButton("🔙 Back to Menu", callback_data="menu_main"),
            )
            try:
                bot.edit_message_text("🎯 Performance Menu\n\nKya dekhna chahte ho?", cid, mid, reply_markup=kb)
            except Exception:
                bot.send_message(cid, "🎯 Performance Menu\n\nKya dekhna chahte ho?", reply_markup=kb)
            return

        if d == "perf_ftd":
            if not check_perm("performance", adm):
                bot.send_message(cid, "❌ Currently disabled hai.")
                return
            bot.send_message(cid, day_ach())
            return

        if d == "perf_week":
            if not check_perm("performance", adm):
                bot.send_message(cid, "❌ Currently disabled hai.")
                return
            bot.send_message(cid, week_ach())
            return

        if d == "perf_month":
            if not check_perm("performance", adm):
                bot.send_message(cid, "❌ Currently disabled hai.")
                return
            send_mtd_with_btn(cid)
            return

        if d == "perf_check":
            if not check_perm("performance", adm):
                bot.send_message(cid, "❌ Currently disabled hai.")
                return
            bot.send_message(cid, perf_alert())
            return

        # ===== GAP DAILY =====
        if d == "gap_daily":
            if not check_perm("performance", adm):
                bot.send_message(cid, "❌ Currently disabled hai.")
                return
            bot.send_message(cid, gap_daily_calc())
            return

        # ===== STOCK CHECK =====
        if d == "stock_check":
            if not check_perm("stock_check", adm):
                bot.send_message(cid, "❌ Currently disabled hai.")
                return
            th = get_settings().get("stock_threshold", 3)
            bot.send_message(cid, stock_chk(th))
            return

        # ===== DISTRIBUTORS COMPARISON =====
        if d == "dist_compare":
            if not check_perm("distributors", adm):
                bot.send_message(cid, "❌ Currently disabled hai.")
                return
            bot.send_message(cid, dist_cmp(7))
            return

        # ===== WEEKLY SUMMARY =====
        if d == "weekly_summary":
            if not check_perm("weekly_summary", adm):
                bot.send_message(cid, "❌ Currently disabled hai.")
                return
            bot.send_message(cid, weekly_sum())
            try:
                bot.send_photo(cid, line_chart(7))
            except Exception:
                pass
            return

        # ===== MOM COMPARE =====
        if d == "mom_compare":
            bot.send_message(cid, mom_compare())
            return

        # ===== BEST/WORST =====
        if d == "best_worst":
            bot.send_message(cid, best_worst(30))
            return

        # ===== DISTRIBUTOR CHARTS MENU =====
        if d == "menu_dist":
            if not check_perm("graphs", adm):
                bot.send_message(cid, "❌ Currently disabled hai.")
                return
            names = sort_dists(_known_dist_names())
            if not names:
                bot.send_message(cid, "❌ Koi distributor data nahi mila.")
                return
            kb = InlineKeyboardMarkup(row_width=2)
            for n in names[:8]:
                sn = short_name(n)
                label = n[:20] + "..." if len(n) > 20 else n
                kb.add(InlineKeyboardButton(f"{get_dist_emoji(n)} {label}", callback_data=f"dchart:{sn}:bar"))
            kb.add(InlineKeyboardButton("🔙 Back to Menu", callback_data="menu_main"))
            try:
                bot.edit_message_text("📊 Distributor Charts\n\nKaunsa distributor?", cid, mid, reply_markup=kb)
            except Exception:
                bot.send_message(cid, "📊 Distributor Charts\n\nKaunsa distributor?", reply_markup=kb)
            return

        # ===== DISTRIBUTOR CHART (per distributor) =====
        if d.startswith("dchart:"):
            parts = d.split(":")
            if len(parts) >= 3:
                token = parts[1]
                ctype = parts[2]
                try:
                    url = dist_chart(token, ctype, 7)
                    if url:
                        bot.send_photo(cid, url)
                    else:
                        bot.send_message(cid, f"❌ '{token}' ka chart nahi ban paya.")
                except Exception as e:
                    bot.send_message(cid, f"Chart error: {str(e)}")
            return

        # ===== PEAK HOURS =====
        if d == "peak_hours":
            if not check_perm("peak_hours", adm):
                bot.send_message(cid, "❌ Currently disabled hai.")
                return
            bot.send_message(cid, peak_hours(7))
            return

        # ===== TARGET STATUS =====
        if d == "tgt_status":
            if not check_perm("target_status", adm):
                bot.send_message(cid, "❌ Currently disabled hai.")
                return
            bot.send_message(cid, format_target_status())
            return

    except Exception as e:
        try:
            bot.send_message(cid, f"Error: {str(e)}")
        except Exception:
            pass


def build_main_menu_kb(adm):
    kb = InlineKeyboardMarkup(row_width=2)
    kb.add(
        InlineKeyboardButton("📊 Graphs", callback_data="menu_graphs"),
        InlineKeyboardButton("📈 Projection", callback_data="menu_proj"),
        InlineKeyboardButton("🎯 Performance", callback_data="menu_perf"),
        InlineKeyboardButton("🚨 Stock Check", callback_data="stock_check"),
        InlineKeyboardButton("⚖️ Distributors", callback_data="dist_compare"),
        InlineKeyboardButton("📋 Weekly Summary", callback_data="weekly_summary"),
    )
    if adm:
        kb.add(
            InlineKeyboardButton("📅 Month vs Month", callback_data="mom_compare"),
            InlineKeyboardButton("🏆 Best/Worst", callback_data="best_worst"),
            InlineKeyboardButton("📊 Distributor Charts", callback_data="menu_dist"),
            InlineKeyboardButton("🏆 Peak Hours", callback_data="peak_hours"),
            InlineKeyboardButton("🎯 Target Status", callback_data="tgt_status"),
        )
    return kb


# ==================== WELCOME MESSAGE ====================

@bot.message_handler(content_types=['new_chat_members'])
def welcome_new_member(message):
    try:
        if not is_report_group(message.chat.id):
            return
        for member in message.new_chat_members:
            if member.is_bot:
                continue
            name = member.first_name or member.username or "Member"
            welcome_text = (
                "🎉 Welcome to DTR Mainpuri Group!\n\n"
                f"👋 Hello {name} Sir!\n"
                "🤝 Aapka swagat hai!\n\n"
                "🤵 Mai hu Akash Sir ka Assistant Report's\n\n"
                "📊 Aapki kisi bhi madad ke liye main yahi hoon —\n"
                "mujhe bulane ke liye tag karke /menu bhejen"
            )
            bot.send_message(message.chat.id, welcome_text)
    except Exception as e:
        print("Welcome error:", str(e))


# ==================== TARGET HELPERS ====================

def get_target(name, period="day"):
    """
    Dual-lookup: naya key (sanitized name) pehle, phir purana (uday/mv) fallback.
    """
    s = get_settings()
    # 1. Naya key
    key = f"target_{period}_{sanitize_key(name)}"
    v = s.get(key)
    if v is not None:
        return v
    # 2. Purana key (backward compat: Uday/Maa Vaishno)
    n = normalize_name(name)
    if n == normalize_name("Uday Comm Agr") or n == "uday":
        old_key = f"target_{period}_uday"
        return s.get(old_key, 0)
    if n == normalize_name("Maa Vaishno Telecom") or n == "mv":
        old_key = f"target_{period}_mv"
        return s.get(old_key, 0)
    return 0


def set_target(name, v, period="day"):
    """Dono keys me save karo (naya + purana alias) taaki backward compat rahe."""
    key = f"target_{period}_{sanitize_key(name)}"
    upd_setting(key, v)
    # Backward compat alias
    n = normalize_name(name)
    if n == normalize_name("Uday Comm Agr"):
        upd_setting(f"target_{period}_uday", v)
    elif n == normalize_name("Maa Vaishno Telecom"):
        upd_setting(f"target_{period}_mv", v)


# ==================== WEBHOOK ROUTES (Vercel) ====================

@app.route('/webhook', methods=['POST'])
def webhook():
    """Telegram webhook handler."""
    try:
        update = telebot.types.Update.de_json(request.get_data().decode('utf-8'))
        bot.process_new_updates([update])
        return "OK", 200
    except Exception as e:
        print(f"Webhook error: {e}")
        return "Error", 500


@app.route('/set-webhook', methods=['GET'])
def set_webhook_route():
    """Ek baar call karo: https://<vercel-url>/set-webhook"""
    try:
        host = request.headers.get('Host', '')
        if not host:
            return "No host header", 400
        scheme = "https"
        webhook_url = f"{scheme}://{host}/webhook"
        bot.remove_webhook()
        time.sleep(1)
        bot.set_webhook(url=webhook_url, drop_pending_updates=False)
        return f"✅ Webhook set: {webhook_url}", 200
    except Exception as e:
        return f"❌ Error: {e}", 500


@app.route('/webhook-info', methods=['GET'])
def webhook_info():
    """Debug: current webhook status."""
    try:
        info = bot.get_webhook_info()
        return f"URL: {info.url}\nPending: {info.pending_update_count}\nLast error: {info.last_error_message or 'None'}", 200
    except Exception as e:
        return f"Error: {e}", 500


@app.route('/delete-webhook', methods=['GET'])
def delete_webhook_route():
    try:
        bot.remove_webhook()
        return "✅ Webhook removed", 200
    except Exception as e:
        return f"❌ Error: {e}", 500


@app.route('/init', methods=['GET'])
def init_route():
    try:
        _migrate_settings()
        return "✅ Migration done", 200
    except Exception as e:
        return f"❌ Error: {e}", 500

# Vercel Serverless Entry Point
handler = app

# ==================== PART 10 END ====================
