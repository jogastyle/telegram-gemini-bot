import os, re, time, json, telebot, urllib.parse, calendar, random
from datetime import datetime, timedelta
from groq import Groq
from pymongo import MongoClient
from flask import Flask, request

BOT_TOKEN = os.environ.get("BOT_TOKEN")
GROQ_KEY = os.environ.get("GROQ_KEY")
MONGO_URL = os.environ.get("MONGO_URL")

BOT_USERNAME = "@DTR_Mainpuri_Bot"
IST = 5 * 3600 + 30 * 60

ADMIN_USERNAMES = ["AkashV47"]
ADMIN_USER_IDS = []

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

DEFAULT_SR_GROUPS = ["-5276657355", "-5578221329", "-5474470195", "-5327059513"]
DEFAULT_REPORT_GROUPS = ["-1004368616206"]
DEFAULT_MAIN_GROUP = "-1004368616206"
DEFAULT_NEW_GROUP = "-1005853741810"
DEFAULT_MSISDN_MAP = {"9997389467": "Uday Comm Agr", "7895110381": "Maa Vaishno Telecom"}
CHART_COLORS = ["#2196F3", "#F44336", "#4CAF50", "#FF9800", "#9C27B0", "#00BCD4"]
FIXED_EMOJIS = ["🔵", "🔴", "🟢", "🟠", "🟣", "🔷"]

bot = telebot.TeleBot(BOT_TOKEN, threaded=False)
client = Groq(api_key=GROQ_KEY)
_db = None
app = Flask(__name__)

def get_db():
    global _db
    if _db is None: _db = MongoClient(MONGO_URL, serverSelectionTimeoutMS=5000)
    return _db["telegram_bot"]["reports"]

def get_settings(): return get_db().find_one({"_id": "settings"}) or {}
def upd_setting(k, v): get_db().update_one({"_id": "settings"}, {"$set": {k: v}}, upsert=True)
def get_sr_groups(): return get_settings().get("sr_groups", DEFAULT_SR_GROUPS)
def get_report_groups(): return get_settings().get("report_groups", DEFAULT_REPORT_GROUPS)
def get_main_group_id(): return get_settings().get("main_group_id", DEFAULT_MAIN_GROUP)

def add_sr_group(gid):
    groups = get_sr_groups()
    if gid not in groups:
        groups.append(gid); upd_setting("sr_groups", groups); return True
    return False

def remove_sr_group(gid):
    groups = get_sr_groups()
    if gid in groups:
        groups.remove(gid); upd_setting("sr_groups", groups); return True
    return False

def sr_ai_enabled(): return get_settings().get("sr_ai_enabled", False)
def set_sr_ai(state): upd_setting("sr_ai_enabled", state)

def send_to_sr_groups(msg):
    for gid in get_sr_groups():
        try: bot.send_message(gid, msg)
        except Exception as e: print(f"SR send error to {gid}: {e}")

def ts_str(ts): return time.strftime("%Y-%m-%d %H:%M", time.gmtime(ts + IST))
def today_str(): return time.strftime("%Y-%m-%d", time.gmtime(time.time() + IST))
def yest_str(): return time.strftime("%Y-%m-%d", time.gmtime(time.time() + IST - 86400))
def get_wh(): return get_settings().get("wh_start", 7.0), get_settings().get("wh_end", 19.0)
def set_wh(a, b): upd_setting("wh_start", a); upd_setting("wh_end", b)

def is_admin(uid, uname):
    if uid in ADMIN_USER_IDS: return True
    if uname and uname.lstrip("@").lower() in [a.lower().lstrip("@") for a in ADMIN_USERNAMES]: return True
    return False

def is_known_user(uid): return get_db().find_one({"_id": f"user_{uid}"}) is not None
def add_known_user(uid, uname, fname):
    get_db().update_one({"_id": f"user_{uid}"}, {"$set": {"uid": uid, "username": uname, "fname": fname, "added": time.time()}}, upsert=True)

def check_perm(key, adm):
    if key not in PERMS: return True
    return PERMS[key][0] if adm else PERMS[key][1]

def is_report_group(chat_id): return str(chat_id) in get_report_groups()

# ==================== NAME & EMOJI HELPERS ====================
def normalize_name(n):
    if not n: return ""
    return re.sub(r'[.\-_,]+$', '', re.sub(r'\s+', ' ', n.strip().lower())).strip()

def sanitize_key(name): return re.sub(r'[^a-z0-9]+', '_', normalize_name(name)).strip('_')

def get_dist_emoji(name):
    if not name: return "⚪"
    n = normalize_name(name)
    if "uday" in n: return "🔵"
    if "vaishno" in n: return "🔴"
    emoji_map = get_settings().get("emoji_map", {})
    if n in emoji_map: return emoji_map[n]
    used_emojis = list(emoji_map.values()) + ["🔵", "🔴"]
    available = [e for e in FIXED_EMOJIS if e not in used_emojis]
    new_emoji = available[0] if available else "🟡"
    emoji_map[n] = new_emoji; upd_setting("emoji_map", emoji_map)
    return new_emoji

def get_display_name(norm): return get_settings().get("name_map", {}).get(norm, norm.title())

def save_name_mapping(norm, original):
    name_map = get_settings().get("name_map", {})
    if norm not in name_map:
        name_map[norm] = original.strip(); upd_setting("name_map", name_map)

def get_target(name, period="day"):
    if not name: return 0
    key = f"target_{period}_{sanitize_key(name)}"
    v = get_settings().get(key)
    if v is not None: return v
    n = normalize_name(name)
    if "uday" in n: return get_settings().get(f"target_{period}_uday", 0)
    if "vaishno" in n: return get_settings().get(f"target_{period}_mv", 0)
    return 0

def set_target(name, v, period="day"):
    key = f"target_{period}_{sanitize_key(name)}"
    upd_setting(key, v)
    n = normalize_name(name)
    if "uday" in n: upd_setting(f"target_{period}_uday", v)
    elif "vaishno" in n: upd_setting(f"target_{period}_mv", v)

def get_dist_short_map():
    names = _known_dist_names()
    short_to_full = {}
    for name in sorted(names):
        sn = re.sub(r'[^a-z0-9]', '', name)[:2]
        if sn not in short_to_full: short_to_full[sn] = get_display_name(name)
    return short_to_full

def _known_dist_names():
    cutoff = time.time() - (90 * 86400)
    names = set()
    for r in get_db().find({"timestamp": {"$gte": cutoff}, "text": {"$regex": "FTA MNP|FTD"}}):
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if p:
            for n in p.get("distributors", {}).keys(): names.add(normalize_name(n))
    return names

# ==================== PARSING ====================

DIST_P = re.compile(r'Dist\s+([\w\s&.\-\'()/@]+?)\s*-\s*\((\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)\s*/\s*\((\d+)\)')
TOT_P = re.compile(r'^Total\s*-\s*\((\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)\s*/\s*\((\d+)\)', re.M)
TIME_P = re.compile(r'till\s+(\d{1,2})[:\.](\d{2})')
BAL_P = re.compile(r'(\d{10})\s*/\s*(\d+)\s*/\s*(\d+)\s*/\s*([\d\.]+)')

MON = {"jan":1,"feb":2,"mar":3,"apr":4,"may":5,"jun":6,"jul":7,"aug":8,"sep":9,"oct":10,"nov":11,"dec":12}

def parse_mnp(t):
    if not t or ("FTA MNP" not in t and "FTD" not in t): return None
    dists = {}
    for m in DIST_P.finditer(t):
        dists[m.group(1).strip()] = {"jio": int(m.group(2)), "vi": int(m.group(3)), "other": int(m.group(4)), "total": int(m.group(5))}
    total = None
    tm = TOT_P.search(t)
    if tm: total = {"jio": int(tm.group(1)), "vi": int(tm.group(2)), "other": int(tm.group(3)), "total": int(tm.group(4))}
    if not dists and not total: return None
    rtm = TIME_P.search(t)
    return {"distributors": dists, "total": total, "report_time": f"{int(rtm.group(1)):02d}:{rtm.group(2)}" if rtm else None}

def is_balance_report(t):
    if not t: return False
    tl = t.lower()
    return "distributor balance report" in tl or ("balance report" in tl and "msisdn" in tl)

def parse_bal(t):
    if not is_balance_report(t): return None
    items = [{"msisdn": m.group(1), "balance": int(m.group(2)), "sale_lakh": int(m.group(3)), "stock_days": float(m.group(4))} for m in BAL_P.finditer(t)]
    return {"items": items} if items else None

def save_mnp(t, ts):
    p = parse_mnp(t)
    if not p: return
    get_db().insert_one({"text": t, "timestamp": ts, "date_str": ts_str(ts), "parsed": p})
    for n in p.get("distributors", {}).keys(): save_name_mapping(normalize_name(n), n)

def save_bal(t, ts):
    p = parse_bal(t)
    if not p: return None
    get_db().insert_one({"text": t, "timestamp": ts, "date_str": ts_str(ts), "type": "balance", "parsed": p})
    return p

# ==================== NATURAL LANGUAGE PARSERS ====================

def ampm(t, i, h):
    if h >= 13: return h
    if h == 12:
        c = t[max(0,i-20):i+30]
        return 0 if re.search(r'raat|night', c) else 12
    c = t[max(0,i-20):i+30]
    if re.search(r'subah|subha|morning|\bam\b', c): return h
    if re.search(r'dophar|dopahar|afternoon', c): return h+12 if h<12 else h
    if re.search(r'shaam|sham|evening', c): return h+12 if h<12 else h
    if re.search(r'raat|night|\bpm\b', c): return h+12 if h<12 else h
    return h

def ext_time(t):
    L = t.lower()
    m = re.search(r'(\d{1,2})[:\.](\d{2})', L)
    if m: return ampm(L, m.start(), int(m.group(1))), int(m.group(2))
    m = re.search(r'(\d{1,2})\s*(?:baje|bje|pm|am|bajkar)', L)
    if m: return ampm(L, m.start(), int(m.group(1))), 0
    return None

def ext_date(t):
    L = t.lower()
    td = datetime.now().date()
    if re.search(r'\bkal\b', L) or "yesterday" in L: return td - timedelta(days=1)
    if re.search(r'\baaj\b', L) or "today" in L or "abhi" in L: return td
    if re.search(r'\bparso\b', L): return td - timedelta(days=2)
    m = re.search(r'(\d{1,2})\s*(?:st|nd|rd|th)?\s*([a-z]+)', L)
    if m and m.group(2) in MON:
        try:
            c = datetime(td.year, MON[m.group(2)], int(m.group(1))).date()
            if c > td: c = datetime(td.year-1, MON[m.group(2)], int(m.group(1))).date()
            return c
        except: pass
    return None

def parse_range(lo):
    m = re.search(r'(\d{1,2})\s*([a-z]+)\s*(?:se|to|-)\s*(\d{1,2})\s*([a-z]+)', lo)
    if not m: return None, None
    d1, m1, d2, m2 = int(m.group(1)), m.group(2)[:3], int(m.group(3)), m.group(4)[:3]
    if m1 not in MON or m2 not in MON: return None, None
    yr = datetime.now().year
    try:
        sd = datetime(yr, MON[m1], d1).date()
        ed = datetime(yr, MON[m2], d2).date()
        if ed > datetime.now().date():
            yr -= 1
            sd = datetime(yr, MON[m1], d1).date()
            ed = datetime(yr, MON[m2], d2).date()
        return sd, ed
    except: return None, None

def find_rep(dt, h, mi):
    try:
        ist_ts = datetime.combine(dt, datetime.min.time().replace(hour=h, minute=mi)).timestamp()
        ut = ist_ts - IST
        s = datetime.combine(dt, datetime.min.time()).timestamp() - IST
        e = s + 86400
        reps = list(get_db().find({"timestamp": {"$gte": s, "$lt": e}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
        return min(reps, key=lambda r: abs(r["timestamp"] - ut)) if reps else None
    except: return None

# ==================== DATA AGGREGATION ====================

def daily_data(days=7, mtd=False):
    now = datetime.now()
    if mtd: start, days_count = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0), now.day
    else: start, days_count = now - timedelta(days=days-1), days
    
    utc0 = start.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() - IST
    reps = list(get_db().find({"timestamp": {"$gte": utc0}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
    last = {time.strftime("%Y-%m-%d", time.gmtime(r["timestamp"] + IST)): r for r in reps}
    
    labels, dates = [], []
    for i in range(days_count-1, -1, -1):
        d = now - timedelta(days=i); labels.append(d.strftime("%d %b")); dates.append(d.strftime("%Y-%m-%d"))

    name_map = {}
    for k in dates:
        if k in last:
            p = last[k].get("parsed") or parse_mnp(last[k].get("text", ""))
            if p:
                for n in p.get("distributors", {}).keys():
                    name_map[normalize_name(n)] = n.strip()

    per_name, total_series, dist_totals = {norm: [] for norm in name_map}, [], {}
    for k in dates:
        if k not in last:
            for norm in name_map: per_name[norm].append(0)
            total_series.append(0); continue
        p = last[k].get("parsed") or parse_mnp(last[k].get("text", ""))
        day_data = {}
        if p:
            for n, v in p.get("distributors", {}).items():
                norm = normalize_name(n)
                day_data[norm] = day_data.get(norm, 0) + v.get("total", 0)
            total_series.append((p.get("total") or {}).get("total", 0))
        else: total_series.append(0)
        for norm in name_map:
            v = day_data.get(norm, 0)
            per_name[norm].append(v)
            if v: dist_totals[norm] = dist_totals.get(norm, 0) + v

    return {"labels": labels, "dates": dates, "per_name": per_name, "total": total_series, "dist_totals": dist_totals, "names": list(name_map.keys()), "display_names": name_map}

def day_ach():
    now = datetime.now()
    utc0 = datetime.combine(now.date(), datetime.min.time()).timestamp() - IST
    reps = list(get_db().find({"timestamp": {"$gte": utc0}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", -1).limit(1))
    if not reps: return "❌ Aaj koi report nahi aayi."
    p = reps[0].get("parsed") or parse_mnp(reps[0].get("text", ""))
    if not p: return "❌ Report parse nahi ho paayi."
    
    lines = ["📊 FTD Achievement", "", f"Latest: {reps[0].get('date_str', '')}", ""]
    for n, v_dict in p.get("distributors", {}).items():
        v, tgt, em = v_dict.get("total", 0), get_target(n, "day"), get_dist_emoji(n)
        if tgt:
            diff = v - tgt
            lines.append(f"{em} {n}: {v}/{tgt} ({int(v/tgt*100)}%) — {'❌ gap '+str(-diff) if diff < 0 else '✅ +'+str(diff)}")
        else: lines.append(f"{em} {n}: {v}")
    lines.append(f"\n🎯 Total: {(p.get('total') or {}).get('total', 0)}")
    return "\n".join(lines)

def week_ach():
    now = datetime.now()
    mon = now.date() - timedelta(days=now.date().weekday())
    um = datetime.combine(mon, datetime.min.time()).timestamp() - IST
    reps = list(get_db().find({"timestamp": {"$gte": um}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
    per_name, dd = {}, 0
    for r in reps:
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if not p: continue
        dd += 1
        for n, v_dict in p.get("distributors", {}).items():
            norm = normalize_name(n)
            per_name[norm] = per_name.get(norm, 0) + v_dict.get("total", 0)
            
    lines = ["📊 Weekly Achievement", "", f"Abhi tak ({dd} din):"]
    for norm, v in per_name.items():
        display, em = get_display_name(norm), get_dist_emoji(norm)
        tgt, avg = get_target(display, "week"), int(v / dd) if dd else 0
        if tgt:
            diff = v - tgt
            lines.append(f"{em} {display}: {v}/{tgt} ({int(v/tgt*100)}%) — {'❌ gap '+str(-diff) if diff < 0 else '✅ +'+str(diff)} | avg {avg}/din")
        else: lines.append(f"{em} {display}: {v} | avg {avg}/din")
    lines.append(f"\n🎯 Total: {sum(per_name.values())}")
    return "\n".join(lines)

def month_ach():
    now = datetime.now()
    um = datetime.combine(now.date().replace(day=1), datetime.min.time()).timestamp() - IST
    reps = list(get_db().find({"timestamp": {"$gte": um}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
    per_name, dd = {}, 0
    for r in reps:
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if not p: continue
        dd += 1
        for n, v_dict in p.get("distributors", {}).items():
            norm = normalize_name(n)
            per_name[norm] = per_name.get(norm, 0) + v_dict.get("total", 0)
            
    lines = [f"📅 MTD Achievement ({now.strftime('%b %Y')})", "", f"Abhi tak ({dd} din):"]
    all_achieved = True
    for norm, v in per_name.items():
        display, em = get_display_name(norm), get_dist_emoji(norm)
        tgt, avg = get_target(display, "month"), int(v / dd) if dd else 0
        if tgt:
            diff = v - tgt
            if diff < 0: all_achieved = False
            lines.append(f"{em} {display}: {v}/{tgt} ({int(v/tgt*100)}%) — {'❌ gap '+str(-diff) if diff < 0 else '✅ +'+str(diff)} | avg {avg}/din")
        else: all_achieved = False; lines.append(f"{em} {display}: {v} | avg {avg}/din")
    lines.append(f"\n🎯 Total: {sum(per_name.values())}")
    if per_name and all_achieved: lines.append("\n🎉 Sab targets pura ho gaye — koi gap nahi!")
    if per_name: lines.append("\n⚠️ Ye ach 59109 k aadhar par hai — kripya ise final achievement na maane. Final achievement Akash Sir se lein!!")
    return "\n".join(lines)

def gap_daily_calc():
    now = datetime.now()
    um = datetime.combine(now.date().replace(day=1), datetime.min.time()).timestamp() - IST
    reps = list(get_db().find({"timestamp": {"$gte": um}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
    per_name, dd = {}, 0
    for r in reps:
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if not p: continue
        dd += 1
        for n, v_dict in p.get("distributors", {}).items():
            norm = normalize_name(n)
            per_name[norm] = per_name.get(norm, 0) + v_dict.get("total", 0)

    valid_names = []
    for norm, v in per_name.items():
        display = get_display_name(norm)
        tgt = get_target(display, "month")
        if tgt: valid_names.append((display, v, tgt))
        
    if not valid_names: return "❌ Koi month target set nahi hai."

    next_month = (now.date().replace(day=28) + timedelta(days=4)).replace(day=1)
    remaining_days = (next_month - now.date().replace(day=1)).days - now.day

    lines = [f"🎯 Daily Required as per Gap", f"📅 {now.strftime('%b %Y')}", "", "⚖️ Target vs Achievement:"]
    total_gap = 0
    for display, v, tgt in valid_names:
        gap, em = max(0, tgt - v), get_dist_emoji(display)
        total_gap += gap
        lines.append(f"{em} {display}: {v}/{tgt} ({int(v/tgt*100)}%) — {'gap '+str(gap)+' ❌' if gap > 0 else '✅ achieved'}")
        
    if total_gap == 0: return "\n".join(lines) + "\n\n🎉 Sab targets already achieved — koi gap nahi!"
        
    lines.append("")
    if remaining_days > 0:
        end_date = next_month - timedelta(days=1)
        start_remain = now.date() + timedelta(days=1)
        lines.append(f"📅 Bache Hue Din: {remaining_days} ({start_remain.strftime('%d %b')} - {end_date.strftime('%d %b')})\n\n📈 Daily Required (gap pura karne ke liye):\n")
        total_req = 0
        for display, v, tgt in valid_names:
            gap = max(0, tgt - v)
            if gap <= 0: continue
            req, avg, em = gap / remaining_days, int(v / dd) if dd else 0, get_dist_emoji(display)
            lines.append(f"{em} {display}:\n   {gap} ÷ {remaining_days} = ~{req:.1f}/din\n   Current: {avg}/din\n   → +{req-avg:.1f}/din extra push chahiye\n")
            total_req += req
        lines.append(f"🎯 Total Required: ~{total_req:.1f}/din")
    return "\n".join(lines)

def projection(period="day"):
    ws, we = get_wh(); now = datetime.now()
    utc0 = datetime.combine(now.date(), datetime.min.time()).timestamp() - IST
    reps = list(get_db().find({"timestamp": {"$gte": utc0}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
    if not reps: return "⚠️ Aaj koi report nahi aayi."
    p = reps[-1].get("parsed") or parse_mnp(reps[-1].get("text", ""))
    last_dt = datetime.fromtimestamp(reps[-1]["timestamp"] + IST)
    ch = last_dt.hour + last_dt.minute/60
    sh = max(datetime.fromtimestamp(reps[0]["timestamp"] + IST).hour, ws)
    el, rem = max(0.5, ch - sh), max(0, we - ch)
    
    lines = [f"📈 FTD Projection", "", f"Abhi tak ({last_dt.strftime('%H:%M')}):"]
    t_total = (p.get('total') or {}).get('total', 0)
    for n, v_dict in p.get("distributors", {}).items():
        v = v_dict.get("total", 0)
        lines.append(f"{get_dist_emoji(n)} {n}: {v}" + (f" → ~{int(v/el*(el+rem))}" if rem > 0 else ""))
    lines.append(f"🎯 Total: {t_total}" + (f" → ~{int(t_total/el*(el+rem))}" if rem > 0 else ""))
    return "\n".join(lines)

def proj_week():
    now = datetime.now()
    mon = now.date() - timedelta(days=now.date().weekday())
    um = datetime.combine(mon, datetime.min.time()).timestamp() - IST
    reps = list(get_db().find({"timestamp": {"$gte": um}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
    per_name, dd = {}, 0
    for r in reps:
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if not p: continue
        dd += 1
        for n, v_dict in p.get("distributors", {}).items():
            norm = normalize_name(n)
            per_name[norm] = per_name.get(norm, 0) + v_dict.get("total", 0)
    rd = 7 - now.date().weekday() - 1
    lines = ["📊 Weekly Projection", "", f"Abhi tak ({dd} din):"]
    for norm, v in per_name.items():
        display = get_display_name(norm)
        lines.append(f"{get_dist_emoji(display)} {display}: {v}")
    lines.append(f"🎯 Total: {sum(per_name.values())}\n\n📊 Daily Avg + Expected:")
    for norm, v in per_name.items():
        display = get_display_name(norm)
        avg, exp = (int(v/dd) if dd else 0), int(v + (int(v/dd) if dd else 0) * rd)
        tgt, em = get_target(display, "week"), get_dist_emoji(display)
        if tgt:
            pct, diff = int(exp/tgt*100), exp - tgt
            mark = f"❌ gap {-diff}" if diff < 0 else f"✅ +{diff}"
            lines.append(f"{em} {display}: avg {avg}/din → ~{exp} | target {tgt} ({pct}%) {mark}")
        else: lines.append(f"{em} {display}: avg {avg}/din → ~{exp}")
    return "\n".join(lines)

def proj_month():
    now = datetime.now()
    um = datetime.combine(now.date().replace(day=1), datetime.min.time()).timestamp() - IST
    reps = list(get_db().find({"timestamp": {"$gte": um}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
    per_name, dd = {}, 0
    for r in reps:
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if not p: continue
        dd += 1
        for n, v_dict in p.get("distributors", {}).items():
            norm = normalize_name(n)
            per_name[norm] = per_name.get(norm, 0) + v_dict.get("total", 0)
            
    nm = now.date().replace(year=now.year+1, month=1, day=1) if now.month == 12 else now.date().replace(month=now.month+1, day=1)
    rd = (nm - now.date().replace(day=1)).days - now.day
    lines = [f"📅 MTD Projection ({now.strftime('%b %Y')})", "", f"Abhi tak ({dd} din):"]
    for norm, v in per_name.items():
        display = get_display_name(norm)
        lines.append(f"{get_dist_emoji(display)} {display}: {v}")
    lines.append(f"🎯 Total: {sum(per_name.values())}\n\n📈 Expected ({rd} din baaki):")
    for norm, v in per_name.items():
        display = get_display_name(norm)
        avg, exp, tgt, em = (int(v/dd) if dd else 0), int(v + (int(v/dd) if dd else 0) * rd), get_target(display, "month"), get_dist_emoji(display)
        if tgt:
            diff = exp - tgt
            lines.append(f"{em} {display}: avg {avg}/din → ~{exp} | target {tgt} ({int(exp/tgt*100)}%) {'❌ gap '+str(-diff) if diff < 0 else '✅ +'+str(diff)}")
        else: lines.append(f"{em} {display}: avg {avg}/din → ~{exp}")
    return "\n".join(lines)

def proj_till(dy, mon_num):
    now = datetime.now()
    today = now.date()
    try: target_date = datetime(today.year, mon_num, dy).date()
    except: return "❌ Galat date."
    if target_date < today: return f"❌ {dy} {target_date.strftime('%b')} ki date nikal gayi."
    
    days_until = (target_date - today).days
    ms = today.replace(day=1)
    um = datetime.combine(ms, datetime.min.time()).timestamp() - IST
    reps = list(get_db().find({"timestamp": {"$gte": um}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
    per_name, dd = {}, 0
    for r in reps:
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if not p: continue
        dd += 1
        for n, v_dict in p.get("distributors", {}).items():
            norm = normalize_name(n)
            per_name[norm] = per_name.get(norm, 0) + v_dict.get("total", 0)
            
    if dd == 0: return "❌ Koi data nahi hai."
    target_str = target_date.strftime("%d %b")
    lines = [f"📈 Projection till {target_str}", "", f"Aaj tak ({dd} din):"]
    for norm, v in per_name.items():
        display = get_display_name(norm)
        lines.append(f"{get_dist_emoji(display)} {display}: {v}")
    lines.append(f"\n📈 Expected till {target_str} ({days_until} din baaki):")
    for norm, v in per_name.items():
        display = get_display_name(norm)
        avg = int(v / dd)
        exp = int(v + avg * days_until)
        lines.append(f"{get_dist_emoji(display)} {display}: ~{exp}")
    return "\n".join(lines)

def qc(config, w=800, h=400):
    e = urllib.parse.quote(json.dumps(config))
    return f"https://quickchart.io/chart?c={e}&w={w}&h={h}&bkg=white&plugins=chartjs-plugin-datalabels"

def bar_chart(days=7, mtd=False):
    d = daily_data(days, mtd=mtd)
    title_txt = "Daily MNP - MTD" if mtd else f"Daily MNP - Last {days} Days"
    datasets = []
    for i, norm in enumerate(d["names"]):
        display = d["display_names"][norm]
        emoji = get_dist_emoji(display)
        datasets.append({
            "label": (emoji + " " + display)[:20] + "..." if len(display) > 20 else (emoji + " " + display),
            "data": d["per_name"][norm],
            "backgroundColor": CHART_COLORS[i % len(CHART_COLORS)]
        })
    datasets.append({"label": "Total", "data": d["total"], "backgroundColor": "#212121"})
    cfg = {"type": "bar", "data": {"labels": d["labels"], "datasets": datasets},
           "options": {"title": {"display": True, "text": title_txt, "fontSize": 16},
                       "legend": {"position": "bottom"},
                       "plugins": {"datalabels": {"display": True, "color": "white", "anchor": "center", "align": "center",
                                                  "font": {"size": 10, "weight": "bold"},
                                                  "formatter": "function(v){return v>0?v:'';}"}}}}
    return qc(cfg, h=450)

def line_chart(days=7, mtd=False):
    d = daily_data(days, mtd=mtd)
    title_txt = "MNP Trend - MTD" if mtd else f"MNP Trend - Last {days} Days"
    datasets = []
    for i, norm in enumerate(d["names"]):
        display = d["display_names"][norm]
        emoji = get_dist_emoji(display)
        datasets.append({
            "label": (emoji + " " + display)[:20] + "..." if len(display) > 20 else (emoji + " " + display),
            "data": d["per_name"][norm],
            "borderColor": CHART_COLORS[i % len(CHART_COLORS)],
            "fill": False, "tension": 0.3,
            "datalabels": {"display": True, "align": "top", "anchor": "end", "offset": 4,
                           "color": CHART_COLORS[i % len(CHART_COLORS)], "font": {"size": 9, "weight": "bold"},
                           "formatter": "function(v){return v>0?v:'';}"}
        })
    datasets.append({
        "label": "Total", "data": d["total"], "borderColor": "#212121", "fill": False, "tension": 0.3, "borderWidth": 3,
        "datalabels": {"display": True, "align": "top", "anchor": "end", "offset": 12,
                       "color": "#212121", "font": {"size": 10, "weight": "bold"},
                       "formatter": "function(v){return v>0?v:'';}"}
    })
    cfg = {"type": "line", "data": {"labels": d["labels"], "datasets": datasets},
           "options": {"title": {"display": True, "text": title_txt, "fontSize": 16},
                       "legend": {"position": "bottom"}, "layout": {"padding": {"top": 40}}}}
    return qc(cfg, h=450)

def custom_range(sd, ed):
    try:
        s = datetime.combine(sd, datetime.min.time()).timestamp() - IST
        e = datetime.combine(ed, datetime.max.time()).timestamp() - IST
    except: return "❌ Date galat hai."
    if ed < sd: return "❌ End date start se pehle hai."
    reps = list(get_db().find({"timestamp": {"$gte": s, "$lte": e}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
    if not reps: return f"❌ {sd.strftime('%d %b')} se {ed.strftime('%d %b')} tak koi report nahi."
    daily = {time.strftime("%Y-%m-%d", time.gmtime(r["timestamp"] + IST)): r for r in reps}
    per_name, total, dd = {}, 0, 0
    for r in daily.values():
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if not p: continue
        dd += 1
        for n, v in p.get("distributors", {}).items():
            norm = normalize_name(n)
            per_name[norm] = per_name.get(norm, 0) + v.get("total", 0)
        total += (p.get("total") or {}).get("total", 0)
    lines = [f"📅 Custom Report", f"{sd.strftime('%d %b %Y')} → {ed.strftime('%d %b %Y')}", "", f"📆 Din: {dd}"]
    for norm, v in per_name.items():
        display = get_display_name(norm)
        lines.append(f"{get_dist_emoji(display)} {display}: {v}")
    lines.append(f"🎯 Total: {total}\n📊 Avg/din: {int(total/dd) if dd else 0}")
    return "\n".join(lines)

def mom_compare():
    now = datetime.now()
    ms = now.date().replace(day=1)
    lms = ms.replace(year=ms.year-1, month=12) if ms.month == 1 else ms.replace(month=ms.month-1)
    lme = lms + timedelta(days=now.day-1)
    def get_data(sd, ed):
        us, ue = datetime.combine(sd, datetime.min.time()).timestamp() - IST, datetime.combine(ed, datetime.max.time()).timestamp() - IST
        reps = list(get_db().find({"timestamp": {"$gte": us, "$lte": ue}, "text": {"$regex": "FTA MNP|FTD"}}))
        p_n, tot = {}, 0
        for r in reps:
            p = r.get("parsed") or parse_mnp(r.get("text", ""))
            if not p: continue
            for n, v in p.get("distributors", {}).items():
                norm = normalize_name(n)
                p_n[norm] = p_n.get(norm, 0) + v.get("total", 0)
            tot += (p.get("total") or {}).get("total", 0)
        return p_n, tot
    cur_n, cur_t = get_data(ms, now.date())
    last_n, last_t = get_data(lms, lme)
    lines = [f"📊 Month-over-Month ({now.day} din)", ""]
    lines.append(f"📅 Is mahine ({ms.strftime('%d %b')} - {now.strftime('%d %b')}):")
    for norm, v in cur_n.items(): lines.append(f"  {get_dist_emoji(norm)} {get_display_name(norm)}: {v}")
    lines.append(f"🎯 Total: {cur_t}\n")
    lines.append(f"📅 Pichhle mahine ({lms.strftime('%d %b')} - {lme.strftime('%d %b')}):")
    for norm, v in last_n.items(): lines.append(f"  {get_dist_emoji(norm)} {get_display_name(norm)}: {v}")
    lines.append(f"🎯 Total: {last_t}\n")
    lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n📊 Comparison (same naam wale):")
    for norm in set(cur_n.keys()) | set(last_n.keys()):
        display = get_display_name(norm)
        cv, lv = cur_n.get(norm, 0), last_n.get(norm, 0)
        if norm in cur_n and norm in last_n:
            diff = cv - lv
            pct = int((cv - lv) / lv * 100) if lv else 0
            lines.append(f"{get_dist_emoji(display)} {display}: {lv} → {cv} ({'+' if diff>=0 else ''}{diff}, {'📈' if diff>=0 else '📉'}{pct}%)")
        elif norm in cur_n: lines.append(f"{get_dist_emoji(display)} {display}: ⚠️ Pichhle mahine ka data nahi hai. Ab: {cv}")
        else: lines.append(f"{get_dist_emoji(display)} {display}: ⚠️ Is mahine ka data nahi hai. Pehle: {lv}")
    if last_t > 0:
        g = int((cur_t - last_t) / last_t * 100)
        lines.append(f"\n🎯 Total Growth: {'+' if g>=0 else ''}{g}% {'📈' if g>=0 else '📉'}")
    return "\n".join(lines)

def peak_hours(days=7):
    now = datetime.now()
    ws_h, we_h = 7, 21
    s = now - timedelta(days=days-1)
    us = s.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() - IST
    reps = list(get_db().find({"timestamp": {"$gte": us}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
    if not reps: return "❌ Koi report nahi mili."
    bd = {}
    for r in reps:
        k = time.strftime("%Y-%m-%d", time.gmtime(r["timestamp"] + IST))
        bd.setdefault(k, []).append(r)
    hr_total, hr_days, partner_hr = {}, {}, {}
    for k, rr in bd.items():
        prev_data, prev_ts = {}, None
        day_hours, day_partner_hours = set(), {}
        for r in rr:
            p = r.get("parsed") or parse_mnp(r.get("text", ""))
            if not p: continue
            ct = (p.get("total") or {}).get("total", 0)
            h = datetime.fromtimestamp(prev_ts + IST).hour if prev_ts else 0
            if prev_data.get("total", 0) > 0 and prev_ts and ws_h <= h < we_h:
                d = ct - prev_data["total"]
                if d > 0: hr_total[h] = hr_total.get(h, 0) + d; day_hours.add(h)
            for n, v_dict in p.get("distributors", {}).items():
                norm = normalize_name(n)
                curr = v_dict.get("total", 0)
                if prev_data.get(norm, 0) > 0 and prev_ts and ws_h <= h < we_h:
                    diff = curr - prev_data[norm]
                    if diff > 0:
                        partner_hr.setdefault(norm, {}).setdefault(h, 0)
                        partner_hr[norm][h] += diff
                        day_partner_hours.setdefault(norm, set()).add(h)
            prev_data["total"] = ct
            for n, v in p.get("distributors", {}).items(): prev_data[normalize_name(n)] = v.get("total", 0)
            prev_ts = r["timestamp"]
        for h in day_hours: hr_days[h] = hr_days.get(h, 0) + 1
    if not hr_total: return "❌ Working hours (7 AM - 9 PM) me koi data nahi mila."
    combined = sorted([(h, int(tot / hr_days.get(h, 1))) for h, tot in hr_total.items()], key=lambda x: -x[1])
    lines = [f"🕐 Peak Hours (Last {days} Days)", "⏰ 7:00 AM - 9:00 PM", "", "🌟 Overall (Total):"]
    for i, (h, avg) in enumerate(combined[:3], 1):
        lines.append(f"{'🥇' if i==1 else '🥈' if i==2 else '🥉'} {h:02d}:00 - {h+1:02d}:00 → avg {avg} MNP")
    lines.append("\n👥 Partner-wise:")
    for norm, hrs in partner_hr.items():
        display = get_display_name(norm)
        p_combined = sorted([(h, int(tot / hr_days.get(h, 1))) for h, tot in hrs.items()], key=lambda x: -x[1])
        if p_combined:
            lines.append(f"\n{get_dist_emoji(display)} {display}:")
            for i, (h, avg) in enumerate(p_combined[:2], 1):
                lines.append(f"  {i}. {h:02d}:00 - {h+1:02d}:00 (avg {avg}/din)")
    return "\n".join(lines)

def weekly_sum():
    d = daily_data(7); dt = d["dist_totals"]
    lines = ["📊 Weekly MNP Summary", "(Last 7 days)", "", "Distributor-wise:"]
    for norm in d["names"]:
        display = d["display_names"][norm]
        lines.append(f"{get_dist_emoji(display)} {display}: {dt.get(norm, 0)}")
    lines.append(f"\n🎯 Total (sab milakar): {sum(dt.values())}")
    nz = {d["labels"][i]: d["total"][i] for i in range(len(d["labels"])) if d["total"][i] > 0}
    if nz:
        b, w = max(nz.items(), key=lambda x: x[1]), min(nz.items(), key=lambda x: x[1])
        lines.append(f"\n🏆 Best day: {b[0]} ({b[1]})\n📉 Lowest: {w[0]} ({w[1]})")
    return "\n".join(lines)

def monthly_sum():
    now = datetime.now()
    ms = now.date().replace(day=1)
    um = datetime.combine(ms, datetime.min.time()).timestamp() - IST
    reps = list(get_db().find({"timestamp": {"$gte": um}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
    per_name, dd, day_breakdown = {}, 0, {}
    for r in reps:
        p = r.get("parsed") or parse_mnp(r.get("text", ""))
        if not p: continue
        dd += 1
        day_total = 0
        for n, v_dict in p.get("distributors", {}).items():
            norm = normalize_name(n)
            per_name[norm] = per_name.get(norm, 0) + v_dict.get("total", 0)
            day_total += v_dict.get("total", 0)
        day_breakdown[time.strftime("%Y-%m-%d", time.gmtime(r["timestamp"] + IST))] = day_total
    lines = [f"📅 Monthly Summary ({ms.strftime('%b %Y')})", "", "Distributor-wise:"]
    for norm, v in per_name.items():
        display = get_display_name(norm)
        lines.append(f"{get_dist_emoji(display)} {display}: {v}")
    lines.append("")
    lines.append(f"🎯 Total (sab milakar): {sum(per_name.values())}")
    lines.append(f"📆 Din: {dd}")
    if day_breakdown:
        b, w = max(day_breakdown.items(), key=lambda x: x[1]), min(day_breakdown.items(), key=lambda x: x[1])
        lines.append(f"\n🏆 Best day: {b[0]} ({b[1]})")
        lines.append(f"📉 Lowest: {w[0]} ({w[1]})")
    return "\n".join(lines)

def bal_alert(p, th=3):
    if not p: return None
    msisdn_map = get_settings().get("msisdn_map", DEFAULT_MSISDN_MAP)
    low = []
    for it in p.get("items", []):
        n = msisdn_map.get(it["msisdn"])
        if n and it["stock_days"] < th:
            low.append({"name": n, "d": it["stock_days"], "b": it["balance"], "s": it["sale_lakh"]})
    if not low: return None
    lines = ["🚨 Low Balance Alert", ""]
    for it in low:
        lines.append(f"{get_dist_emoji(it['name'])} {it['name']}")
        lines.append(f"   Stock Days: {it['d']}")
        lines.append(f"   Balance: {it['b']:,}")
        lines.append(f"   Sale: {it['s']} Lakh\n")
    lines.append(f"⚠️ Aapka balance {th} din se kam hai - aaj hi billing karayen!")
    return "\n".join(lines)

def stock_chk(th=3):
    lt = list(get_db().find({"type": "balance"}).sort("timestamp", -1).limit(1))
    if not lt: return "❌ Koi balance report nahi mili."
    p = lt[0].get("parsed")
    if not p: return "❌ Balance report parse nahi ho paayi."
    al = bal_alert(p, th)
    if al: return al
    msisdn_map = get_settings().get("msisdn_map", DEFAULT_MSISDN_MAP)
    lines = ["✅ Sab distributors ka stock theek hai", ""]
    for it in p.get("items", []):
        n = msisdn_map.get(it["msisdn"], it["msisdn"])
        lines.append(f"🔹 {n}: {it['stock_days']} din")
    return "\n".join(lines)

def dist_cmp(days=7, today_only=False):
    if today_only: days = 1
    d = daily_data(days)
    if not d["names"]: return "❌ Koi data nahi."
    grand = sum(d["dist_totals"].values())
    if grand == 0: return "❌ Koi data nahi."
    hdr = "⚖️ Distributor Comparison (AAJ)" if today_only else f"⚖️ Distributor Comparison (last {days} days)"
    lines = [hdr, ""]
    winner, win_val = None, -1
    for norm in d["names"]:
        display = d["display_names"][norm]
        v = d["dist_totals"].get(norm, 0)
        pct = int(v/grand*100) if grand else 0
        vals = d["per_name"].get(norm, [])
        av = int(v/days) if days else 0
        bi = vals.index(max(vals)) if vals else 0
        lines.append(f"{get_dist_emoji(display)} {display}: {v} ({pct}%)")
        lines.append(f"   Avg: {av}/din | Best: {d['labels'][bi]} ({max(vals)})")
        if v > win_val: win_val = v; winner = display
    lines.append(f"\n🏆 Winner: {get_dist_emoji(winner)} {winner}")
    return "\n".join(lines)

def growth(period="week"):
    now, today = datetime.now(), datetime.now().date()
    def sp(a, b):
        reps = list(get_db().find({"timestamp": {"$gte": a, "$lte": b}, "text": {"$regex": "FTA MNP|FTD"}}))
        tn = {}
        for r in reps:
            p = parse_mnp(r.get("text", ""))
            if p:
                for n, v in p.get("distributors", {}).items():
                    norm = normalize_name(n)
                    tn[norm] = tn.get(norm, 0) + v.get("total", 0)
        return tn
    if period == "week":
        tm, lm = today - timedelta(days=today.weekday()), today - timedelta(days=today.weekday()+7)
        ts, ls = datetime.combine(tm, datetime.min.time()).timestamp() - IST, datetime.combine(lm, datetime.min.time()).timestamp() - IST
        dd = today.weekday() + 1
        lae_ts = datetime.combine(lm + timedelta(days=dd-1), datetime.max.time()).timestamp() - IST
        tn, ln = sp(ts, now.timestamp()), sp(ls, lae_ts)
        label = "Week"
    else:
        tms = today.replace(day=1)
        lms = tms.replace(year=tms.year-1, month=12) if tms.month == 1 else tms.replace(month=tms.month-1)
        ts, ls = datetime.combine(tms, datetime.min.time()).timestamp() - IST, datetime.combine(lms, datetime.min.time()).timestamp() - IST
        lae_ts = datetime.combine(lms + timedelta(days=today.day-1), datetime.max.time()).timestamp() - IST
        tn, ln = sp(ts, now.timestamp()), sp(ls, lae_ts)
        label = "Month"
    lines = [f"📊 Growth Rate ({label})", ""]
    for norm in set(tn.keys()) | set(ln.keys()):
        display = get_display_name(norm)
        cv, lv = tn.get(norm, 0), ln.get(norm, 0)
        if lv > 0:
            g = int((cv - lv) / lv * 100)
            lines.append(f"{get_dist_emoji(display)} {display}: {lv} → {cv} ({'+' if g>=0 else ''}{g}% {'📈' if g>=0 else '📉'})")
        else: lines.append(f"{get_dist_emoji(display)} {display}: Pichhla data nahi. Ab: {cv}")
    return "\n".join(lines)

def get_sch_state(uid):
    return get_db().find_one({"_id": f"sch_state_{uid}"})

def set_sch_state(uid, data):
    get_db().update_one({"_id": f"sch_state_{uid}"}, {"$set": data}, upsert=True)

def clear_sch_state(uid):
    get_db().delete_one({"_id": f"sch_state_{uid}"})

def _send_to_target(text, target):
    sent = 0
    if target in ("main", "all"):
        bot.send_message(get_settings().get("main_group_id", DEFAULT_MAIN_GROUP), text)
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
    now_ist = datetime.now() + timedelta(seconds=IST)
    today = now_ist.strftime("%Y-%m-%d")
    cur_h, cur_m = now_ist.hour, now_ist.minute

    # ONCE
    for sch in get_db().find({"type": "scheduled_msg", "active": True, "repeat": "once", "sent": False, "date": {"$lte": today}}):
        if sch["date"] < today:
            get_db().update_one({"_id": sch["_id"]}, {"$set": {"sent": True, "missed": True}})
            continue
        due = (cur_h > sch["hour"]) or (cur_h == sch["hour"] and cur_m >= sch["minute"])
        if not due: continue
        claimed = get_db().find_one_and_update({"_id": sch["_id"], "sent": False}, {"$set": {"sent": True, "sent_at": time.time()}})
        if claimed:
            try: _send_to_target(claimed["text"], claimed["target"])
            except Exception as e:
                retries = claimed.get("retries", 0) + 1
                upd = {"retries": retries, "error": str(e)[:300]}
                if retries < 3: upd["sent"] = False
                else: upd["failed"] = True
                get_db().update_one({"_id": claimed["_id"]}, {"$set": upd})

    # DAILY
    for sch in get_db().find({"type": "scheduled_msg", "active": True, "repeat": "daily", "$or": [{"last_sent_date": {"$ne": today}}, {"last_sent_date": {"$exists": False}}]}):
        if sch.get("date", "1970-01-01") > today: continue
        due = (cur_h > sch["hour"]) or (cur_h == sch["hour"] and cur_m >= sch["minute"])
        if not due: continue
        claimed = get_db().find_one_and_update({"_id": sch["_id"], "last_sent_date": {"$ne": today}}, {"$set": {"last_sent_date": today, "last_sent_at": time.time()}})
        if claimed:
            try: _send_to_target(claimed["text"], claimed["target"])
            except Exception as e:
                retries = claimed.get("retries", 0) + 1
                upd = {"retries": retries, "error": str(e)[:300]}
                if retries < 3: upd["last_sent_date"] = None
                else: upd["failed"] = True
                get_db().update_one({"_id": claimed["_id"]}, {"$set": upd})

# ==================== FLASK CRON ENDPOINTS ====================

@app.route('/sr-10am', methods=['GET'])
def sr_10am():
    try:
        for gid in get_sr_groups(): bot.send_message(gid, "📋 Aaj ki open SR report download karli??\n\nKitni SR hai??\n\nNahi kari to abhi karo!!")
        return "Sent", 200
    except Exception as e: return "Error: " + str(e), 500

@app.route('/sr-2pm', methods=['GET'])
def sr_2pm():
    try:
        for gid in get_sr_groups(): bot.send_message(gid, "⏰ Aaj ki panding SR Close ho gi??\n\nAgar nahi to 5 bje se pahle close karo or final data bhejo!!")
        return "Sent", 200
    except Exception as e: return "Error: " + str(e), 500

@app.route('/sr-5pm', methods=['GET'])
def sr_5pm():
    try:
        for gid in get_sr_groups(): bot.send_message(gid, "🚨 Sari SR complete ho gi??\n\nKoi ZI to panding nhi hai?\n\nAgar nahi to remark bhejo!!")
        return "Sent", 200
    except Exception as e: return "Error: " + str(e), 500

@app.route('/check-performance', methods=['GET'])
def chk_perf():
    try:
        t = perf_alert()
        main_group = get_settings().get("main_group_id", DEFAULT_MAIN_GROUP)
        if t.startswith("❌") or t.startswith("⚠️"):
            bot.send_message(main_group, t); return "No action", 200
        if "Sab targets pura" in t: return "All targets achieved", 200
        bot.send_message(main_group, t); return "Alert sent", 200
    except Exception as e: return "Error: " + str(e), 500

@app.route('/daily-quote', methods=['GET'])
def daily_quote():
    try:
        main_group = get_settings().get("main_group_id", DEFAULT_MAIN_GROUP)
        bot.send_message(main_group, "🌅 Good Morning Team")
        time.sleep(1)
        today = datetime.now().strftime("%d %B %Y")
        day_name = datetime.now().strftime("%A")
        theme = random.choice(MOTIVATION_THEMES)
        r = client.chat.completions.create(
            messages=[
                {"role": "system", "content": "You are a creative Hindi motivational writer. Write ONLY in Devanagari script. Write exactly 2-3 lines. NO greeting, NO author name, NO English words, NO theme mention. Every message must be UNIQUE and FRESH - never repeat previous lines. Be creative."},
                {"role": "user", "content": f"Aaj {day_name}, {today} hai. Theme: {theme}. Is theme par ek BILKUL NAYA 2-3 line ka motivational message likho jo pehle kabhi use na hua ho."}
            ], model="openai/gpt-oss-20b")
        bot.send_message(main_group, "💪 " + r.choices[0].message.content.strip())
        return "Sent", 200
    except Exception as e: return "Error: " + str(e), 500

@app.route('/weekly-summary', methods=['GET'])
def weekly_ep():
    try:
        bot.send_message(get_settings().get("main_group_id", DEFAULT_MAIN_GROUP), weekly_sum())
        return "Sent", 200
    except Exception as e: return "Error: " + str(e), 500

@app.route('/save-report', methods=['POST'])
def save_ep():
    try:
        data = request.get_json(force=True, silent=True) or request.form.to_dict()
        txt = data.get("text", "").strip()
        if not txt: return "No text", 400
        save_mnp(txt, time.time())
        return "Saved", 200
    except Exception as e: return "Error: " + str(e), 500

@app.route('/noon-check', methods=['GET'])
def noon_check():
    try:
        utc0 = datetime.combine(datetime.now().date(), datetime.min.time()).timestamp() - IST
        reps = list(get_db().find({"timestamp": {"$gte": utc0}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", -1).limit(1))
        msg = "☀️ 12 PM Reminder\n\nAbhi aadha din baaki hai — speed badaiye!!\nAaj ka target miss nahi karna hai.\n\n"
        if reps:
            p = reps[0].get("parsed") or parse_mnp(reps[0].get("text", ""))
            if p:
                for n, v_dict in p.get("distributors", {}).items():
                    v, tgt, em = v_dict.get("total", 0), get_target(n, "day"), get_dist_emoji(n)
                    msg += f"{em} {n}: {v}/{tgt}\n"
        bot.send_message(get_settings().get("main_group_id", DEFAULT_MAIN_GROUP), msg)
        return "Sent", 200
    except Exception as e: return "Error: " + str(e), 500

@app.route('/peak-alert', methods=['GET'])
def peak_alert():
    try:
        utc0 = datetime.combine(datetime.now().date(), datetime.min.time()).timestamp() - IST
        reps = list(get_db().find({"timestamp": {"$gte": utc0}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", -1).limit(1))
        msg = "⚡ 4 PM Peak Hours Alert\n\nPuri speed up guys...\n\n"
        if reps:
            p = reps[0].get("parsed") or parse_mnp(reps[0].get("text", ""))
            if p:
                for n, v_dict in p.get("distributors", {}).items():
                    v, tgt, em = v_dict.get("total", 0), get_target(n, "day"), get_dist_emoji(n)
                    msg += f"{em} {n}: {v}/{tgt}\n"
        bot.send_message(get_settings().get("main_group_id", DEFAULT_MAIN_GROUP), msg)
        return "Sent", 200
    except Exception as e: return "Error: " + str(e), 500

@app.route('/night-summary', methods=['GET'])
def night_summary():
    try:
        utc0 = datetime.combine(datetime.now().date(), datetime.min.time()).timestamp() - IST
        reps = list(get_db().find({"timestamp": {"$gte": utc0}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", -1).limit(1))
        main_group = get_settings().get("main_group_id", DEFAULT_MAIN_GROUP)
        if not reps:
            bot.send_message(main_group, "🌙 Aaj koi report nahi aayi.")
            return "No report", 200
        p = reps[0].get("parsed") or parse_mnp(reps[0].get("text", ""))
        lines = ["🌙 Aaj ka Final Summary", ""]
        for n, v_dict in p.get("distributors", {}).items():
            v, tgt, em = v_dict.get("total", 0), get_target(n, "day"), get_dist_emoji(n)
            if tgt: lines.append(f"{em} {n}: {v}/{tgt} {'✅' if v >= tgt else f'❌ gap {tgt-v}'}")
            else: lines.append(f"{em} {n}: {v}")
        lines.append(f"\n🎯 Total: {(p.get('total') or {}).get('total', 0)}")
        bot.send_message(main_group, "\n".join(lines))
        return "Sent", 200
    except Exception as e: return "Error: " + str(e), 500

@app.route('/report-missing', methods=['GET'])
def report_missing():
    try:
        now = datetime.now()
        if now.hour < 7 or now.hour > 21: return "Outside working hours", 200
        cutoff = (now - timedelta(hours=2)).timestamp()
        reps = list(get_db().find({"timestamp": {"$gte": cutoff}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", -1).limit(1))
        if reps: return "Reports on track", 200
        last = list(get_db().find({"text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", -1).limit(1))
        last_time = datetime.fromtimestamp(last[0]["timestamp"] + IST).strftime("%H:%M") if last else "Koi report nahi"
        msg = f"⚠️ Report Missing Alert\n\nPichhle 2 ghante se koi MNP report nahi aayi!\n\nLast report: {last_time}\nAbhi: {now.strftime('%H:%M')}\n\nCheck karo - SMS system ya network issue?"
        bot.send_message(get_settings().get("main_group_id", DEFAULT_MAIN_GROUP), msg)
        return "Alert sent", 200
    except Exception as e: return "Error: " + str(e), 500

@app.route('/debug-ftd', methods=['GET'])
def debug_ftd():
    try:
        utc0 = datetime.combine(datetime.now().date(), datetime.min.time()).timestamp() - IST
        reps = list(get_db().find({"timestamp": {"$gte": utc0}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
        out = [f"Reports found: {len(reps)}", ""]
        for r in reps[-2:]:
            parsed = r.get('parsed') or {}
            out.append(f"Time: {r.get('date_str', '?')}")
            out.append(f"Text: {r.get('text', '')[:300]}")
            out.append(f"Distributors: {list(parsed.get('distributors', {}).keys())}")
            out.append(f"Total: {parsed.get('total')}\n---")
        return "<pre>" + "\n".join(out) + "</pre>", 200
    except Exception as e: return "Error: " + str(e), 500

@app.route('/cleanup-bad', methods=['GET'])
def cleanup_bad():
    try:
        db = get_db()
        all_reps = list(db.find({}))
        deleted = 0
        for r in all_reps:
            text = r.get("text", "")
            if "FTD" in text and "FTA MNP" not in text and not parse_mnp(text):
                db.delete_one({"_id": r["_id"]}); deleted += 1
        return f"Deleted {deleted} bad entries", 200
    except Exception as e: return "Error: " + str(e), 500

@app.route('/run-scheduled', methods=['GET'])
def run_scheduled_ep():
    try:
        _do_schedule_check()
        return "OK", 200
    except Exception as e: return "Error: " + str(e), 500

    @bot.message_handler(func=lambda m: True)
def handle(message):
    try:
        text = message.text or ""
        uid = message.from_user.id
        adm = is_admin(uid, message.from_user.username)
        chat_id_str = str(message.chat.id)
        is_priv = message.chat.type == "private"
        is_sr_group = chat_id_str in get_sr_groups()
        
        if not is_sr_group:
            try: add_known_user(uid, message.from_user.username, message.from_user.first_name)
            except: pass

        # ===== SR GROUPS LOGIC =====
        if is_sr_group:
            if adm and text:
                lo_sr = text.lower().strip()
                if lo_sr in ["sr ai on", "/sr ai on", "ai on"]:
                    upd_setting("sr_ai_enabled", True); bot.reply_to(message, "✅ SR AI reply ON"); return
                if lo_sr in ["sr ai off", "/sr ai off", "ai off"]:
                    upd_setting("sr_ai_enabled", False); bot.reply_to(message, "🔇 SR AI reply OFF"); return

                # Feature 1: Advanced SR Management
                if lo_sr.startswith("sr add "):
                    gid = lo_sr.replace("sr add ", "").strip()
                    if add_sr_group(gid): bot.reply_to(message, f"✅ SR group added: `{gid}`", parse_mode="Markdown")
                    else: bot.reply_to(message, "⚠️ Already exists.")
                    return
                if lo_sr.startswith("sr remove "):
                    gid = lo_sr.replace("sr remove ", "").strip()
                    if remove_sr_group(gid): bot.reply_to(message, f"✅ SR group removed: `{gid}`", parse_mode="Markdown")
                    else: bot.reply_to(message, "⚠️ Nahi mila.")
                    return
                if lo_sr in ["sr list", "sr groups"]:
                    groups = get_sr_groups()
                    lines = [f"📋 *SR Groups ({len(groups)})*"] + [f"• `{g}`" for g in groups]
                    bot.reply_to(message, "\n".join(lines), parse_mode="Markdown"); return

            if get_settings().get("sr_ai_enabled", False) and text:
                is_tag = BOT_USERNAME.lower() in text.lower()
                is_reply_to_bot = message.reply_to_message and message.reply_to_message.from_user and message.reply_to_message.from_user.is_bot
                if is_tag or is_reply_to_bot:
                    try:
                        r = client.chat.completions.create(messages=[{"role": "system", "content": "Reply in 1-2 short lines."}, {"role": "user", "content": text.replace(BOT_USERNAME, "")}], model="openai/gpt-oss-20b")
                        bot.reply_to(message, r.choices[0].message.content.strip())
                    except: pass
            return

        # ===== REPORT & BALANCE SAVE =====
        if chat_id_str in get_settings().get("report_groups", DEFAULT_REPORT_GROUPS):
            if "FTA MNP" in text or "FTD" in text:
                save_mnp(text, message.date)
            elif is_balance_report(text):
                p = save_bal(text, message.date)
                if p:
                    al = bal_alert(p, get_settings().get("stock_threshold", 3))
                    if al: bot.send_message(chat_id_str, al)
            return

        # Ignore non-private, non-tagged messages
        is_tag = BOT_USERNAME.lower() in text.lower()
        if not is_priv and not is_tag: return
        
        # Known user check for private chat
        if is_priv and not adm and not is_known_user(uid):
            bot.reply_to(message, "🙏 Ye bot sirf DTR Mainpuri group ke liye hai.")
            return

        ct = text.replace(BOT_USERNAME, "").strip() or "Hi"
        lo = ct.lower()

        # ===== MANUAL SAVE AS / DELETE LAST / WHO AM I =====
        savem = re.search(r'save\s+as\s+(\d{1,2})\s*([a-z]+)\s*(\d{1,2})(?::(\d{2}))?', lo)
        if savem and message.reply_to_message and adm:
            try:
                dyy = int(savem.group(1)); mstr = savem.group(2).lower()[:3]
                hr = int(savem.group(3)); mi = int(savem.group(4)) if savem.group(4) else 0
                if mstr not in MON: bot.reply_to(message, "❌ Month samjha nahi. Jaise: save as 1 oct 22 baje"); return
                yr = datetime.now().year
                dt = datetime(yr, MON[mstr], dyy, hr, mi)
                ts = dt.timestamp() - IST
                orig = message.reply_to_message.text or ""
                p_mnp = parse_mnp(orig)
                p_bal = parse_bal(orig)
                if p_mnp:
                    get_db().insert_one({"text": orig, "timestamp": ts, "date_str": ts_str(ts), "parsed": p_mnp})
                    bot.reply_to(message, f"✅ MNP Report saved: {dt.strftime('%d %b %Y %H:%M')}")
                elif p_bal:
                    get_db().insert_one({"text": orig, "timestamp": ts, "date_str": ts_str(ts), "type": "balance", "parsed": p_bal})
                    bot.reply_to(message, f"✅ Balance Report saved: {dt.strftime('%d %b %Y %H:%M')}")
                else: bot.reply_to(message, "❌ Ye MNP ya Balance report nahi hai.")
            except Exception as ee: bot.reply_to(message, f"❌ Error: {str(ee)}")
            return

        if lo.strip() in ["delete last", "last delete", "undo"]:
            if not adm: bot.reply_to(message, "❌ Sirf admin."); return
            last = list(get_db().find({"text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", -1).limit(1))
            if not last: bot.reply_to(message, "❌ Koi report nahi."); return
            doc = last[0]
            get_db().delete_one({"_id": doc["_id"]})
            bot.reply_to(message, f"✅ Deleted report: {doc.get('date_str', '')}")
            return

        if lo.strip() in ["who am i", "main kaun hu", "mera role"]:
            r = "👑 Owner/Admin" if adm else "👤 Normal User"
            bot.reply_to(message, f"{r}\n\nUsername: @{message.from_user.username or 'not set'}\nUser ID: {uid}\nName: {message.from_user.first_name}")
            return

        # ===== SCHEDULE STATE MACHINE =====
        if is_priv and adm:
            st = get_sch_state(uid)
            if st and st.get("flow") == "schedule":
                step, data = st.get("step"), st.get("data", {})
                if lo.strip() in ["cancel", "band", "stop", "/cancel", "/start", "/menu"]:
                    clear_sch_state(uid); bot.reply_to(message, "❌ Schedule cancelled."); return
                if step == "text":
                    data["text"] = text.strip(); set_sch_state(uid, {"flow": "schedule", "step": "target", "data": data})
                    bot.reply_to(message, "✅ Message saved.\n\n📬 Target? (`main` / `sr_all` / `all` / `sr:<gid>` / `chat:<gid>`)", parse_mode="Markdown"); return
                if step == "target":
                    t = lo.strip()
                    if t in ("main", "sr_all", "all"): data["target"] = t
                    elif t.startswith("sr:") and t[3:] in get_sr_groups(): data["target"] = t
                    elif t.startswith("chat:"): data["target"] = t
                    else: bot.reply_to(message, "❌ Invalid target."); return
                    set_sch_state(uid, {"flow": "schedule", "step": "time", "data": data})
                    bot.reply_to(message, "⏰ Time? (24hr IST, jaise `14:30`)", parse_mode="Markdown"); return
                if step == "time":
                    m = re.match(r'^(\d{1,2})[:\.](\d{2})$', lo.strip())
                    if not m: bot.reply_to(message, "❌ Format: HH:MM"); return
                    data["hour"], data["minute"] = int(m.group(1)), int(m.group(2))
                    set_sch_state(uid, {"flow": "schedule", "step": "date", "data": data})
                    bot.reply_to(message, "📅 Date? (`today` / `tomorrow` / `YYYY-MM-DD`)", parse_mode="Markdown"); return
                if step == "date":
                    t = lo.strip()
                    today_d = (datetime.now() + timedelta(seconds=IST)).date()
                    if t in ("today", "aaj"): d = today_d
                    elif t in ("tomorrow", "kal"): d = today_d + timedelta(days=1)
                    else:
                        try: d = datetime.strptime(t, "%Y-%m-%d").date()
                        except: bot.reply_to(message, "❌ Format: today / tomorrow / YYYY-MM-DD"); return
                        if d < today_d: bot.reply_to(message, "❌ Past date allowed nahi."); return
                    data["date"] = d.strftime("%Y-%m-%d")
                    set_sch_state(uid, {"flow": "schedule", "step": "repeat", "data": data})
                    bot.reply_to(message, "🔁 Repeat? (`once` / `daily`)", parse_mode="Markdown"); return
                if step == "repeat":
                    if lo.strip() not in ("once", "daily"): bot.reply_to(message, "❌ `once` ya `daily`"); return
                    data["repeat"] = lo.strip()
                    set_sch_state(uid, {"flow": "schedule", "step": "confirm", "data": data})
                    bot.reply_to(message, f"📋 Confirm?\nMsg: {data['text'][:50]}\nTarget: {data['target']}\nTime: {data['hour']:02d}:{data['minute']:02d}\nDate: {data['date']}\nRepeat: {data['repeat']}\n\n`yes` / `cancel`", parse_mode="Markdown"); return
                if step == "confirm":
                    if lo.strip() in ("yes", "haan", "ha", "ok", "y"):
                        get_db().insert_one({"type": "scheduled_msg", "text": data["text"], "target": data["target"], "hour": data["hour"], "minute": data["minute"], "date": data["date"], "repeat": data["repeat"], "created_by": uid, "created_at": time.time(), "sent": False, "active": True})
                        clear_sch_state(uid); bot.reply_to(message, "✅ Scheduled!")
                    else: clear_sch_state(uid); bot.reply_to(message, "❌ Cancelled.")
                    return

        # ===== SCHEDULE COMMANDS =====
        if lo.strip() in ("sch", "/sch"):
            if not is_priv or not adm: bot.reply_to(message, "❌ Sirf admin DM me."); return
            set_sch_state(uid, {"flow": "schedule", "step": "text", "data": {}})
            bot.reply_to(message, "📝 Message text bhejo."); return
        if lo.strip() in ("sch list", "/sch list"):
            if not adm: bot.reply_to(message, "❌ Sirf admin."); return
            schs = list(get_db().find({"type": "scheduled_msg", "active": True}).sort("created_at", -1))
            if not schs: bot.reply_to(message, "❌ Koi scheduled message nahi."); return
            lines = [f"📋 *Scheduled ({len(schs)})*\n"]
            for s in schs: lines.append(f"`{str(s['_id'])[-6:]}` — {s['hour']:02d}:{s['minute']:02d} {s.get('date','')} → `{s.get('target','main')}`\n_{s['text'][:40]}_\n")
            bot.reply_to(message, "\n".join(lines), parse_mode="Markdown"); return
        if lo.strip().startswith(("sch del ", "/sch del ")):
            if not adm: bot.reply_to(message, "❌ Sirf admin."); return
            sid = lo.strip().split()[-1]
            for s in get_db().find({"type": "scheduled_msg", "active": True}):
                if str(s["_id"]).endswith(sid):
                    get_db().update_one({"_id": s["_id"]}, {"$set": {"active": False}})
                    bot.reply_to(message, f"✅ Deleted `{sid}`.", parse_mode="Markdown"); return
            bot.reply_to(message, "❌ ID nahi mila."); return

        # ===== GROUP COMMANDS =====
        if lo.startswith("group add "):
            if not adm: bot.reply_to(message, "❌ Sirf admin."); return
            gid = lo.replace("group add ", "").strip()
            groups = get_settings().get("report_groups", DEFAULT_REPORT_GROUPS)
            if gid not in groups: groups.append(gid); upd_setting("report_groups", groups); bot.reply_to(message, f"✅ Added `{gid}`", parse_mode="Markdown")
            else: bot.reply_to(message, "⚠️ Already exists.")
            return
        if lo.startswith("group remove "):
            if not adm: bot.reply_to(message, "❌ Sirf admin."); return
            gid = lo.replace("group remove ", "").strip()
            groups = get_settings().get("report_groups", DEFAULT_REPORT_GROUPS)
            if gid in groups: groups.remove(gid); upd_setting("report_groups", groups); bot.reply_to(message, f"✅ Removed `{gid}`", parse_mode="Markdown")
            return
        if lo.strip() in ("group list", "groups"):
            if not adm: bot.reply_to(message, "❌ Sirf admin."); return
            groups = get_settings().get("report_groups", DEFAULT_REPORT_GROUPS)
            main = get_settings().get("main_group_id", DEFAULT_MAIN_GROUP)
            lines = [f"📋 *Report Groups*\n"] + [f"{'⭐ ' if g==main else '• '}`{g}`" for g in groups] + [f"\nMain: `{main}`\nNew: `{get_settings().get('new_group_id', DEFAULT_NEW_GROUP)}`"]
            bot.reply_to(message, "\n".join(lines), parse_mode="Markdown"); return
        if lo.startswith("setmain "):
            if not adm: bot.reply_to(message, "❌ Sirf admin."); return
            upd_setting("main_group_id", lo.replace("setmain ", "").strip()); bot.reply_to(message, "✅ Main group set."); return
        if lo.strip() in ("testmain", "test main"):
            if not adm: bot.reply_to(message, "❌ Sirf admin."); return
            try: bot.send_message(get_settings().get("main_group_id", DEFAULT_MAIN_GROUP), "✅ Test: main group reachable hai."); bot.reply_to(message, "✅ Success!")
            except Exception as e: bot.reply_to(message, f"❌ Fail: {e}")
            return

        # ===== MSISDN COMMANDS =====
        mapm = re.match(r'^map\s+(\d{10,15})\s+(.+)$', lo)
        if mapm:
            if not adm: bot.reply_to(message, "❌ Sirf admin."); return
            msisdn, dist_token = mapm.group(1), mapm.group(2).strip()
            m = get_settings().get("msisdn_map", DEFAULT_MSISDN_MAP)
            m[msisdn] = dist_token.title(); upd_setting("msisdn_map", m); bot.reply_to(message, f"✅ Mapped `{msisdn}` → `{dist_token.title()}`", parse_mode="Markdown"); return
        if lo.strip() in ("maplist", "map list"):
            if not adm: bot.reply_to(message, "❌ Sirf admin."); return
            m = get_settings().get("msisdn_map", DEFAULT_MSISDN_MAP)
            lines = ["📱 *MSISDN Mapping*\n"] + [f"• `{ms}` → `{name}`" for ms, name in m.items()]
            bot.reply_to(message, "\n".join(lines), parse_mode="Markdown"); return
        umm = re.match(r'^unmap\s+(\d{10,15})$', lo)
        if umm:
            if not adm: bot.reply_to(message, "❌ Sirf admin."); return
            m = get_settings().get("msisdn_map", DEFAULT_MSISDN_MAP)
            if umm.group(1) in m: del m[umm.group(1)]; upd_setting("msisdn_map", m); bot.reply_to(message, "✅ Removed.")
            return

        # ===== WORKING HOURS & STOCK THRESHOLD (Feature 5 & 9) =====
        whm = re.search(r'working\s*hours?\s*(\d{1,2})(?::(\d{2}))?\s*(?:se|to|-)\s*(\d{1,2})(?::(\d{2}))?', lo)
        if whm and (is_tag or is_priv) and adm:
            a = int(whm.group(1)) + (int(whm.group(2))/60 if whm.group(2) else 0)
            b = int(whm.group(3)) + (int(whm.group(4))/60 if whm.group(4) else 0)
            set_wh(a, b); bot.reply_to(message, f"✅ Working hours set: {int(a)}:00 se {int(b)}:00"); return
        if ("working hours" in lo or "working hrs" in lo) and any(w in lo for w in ["status", "kitna", "check", "dikhao"]):
            a, b = get_wh(); bot.reply_to(message, f"⏰ Current working hours: {int(a)}:00 se {int(b)}:00"); return

        stm = re.search(r'stock\s*threshold\s*(\d+)', lo)
        if stm and adm:
            upd_setting("stock_threshold", int(stm.group(1))); bot.reply_to(message, f"✅ Stock alert threshold set: {stm.group(1)} din"); return

        # ===== MENU =====
        if lo.strip() in ["/start", "/menu", "menu", "start", "help", "commands"]:
            if not check_perm("menu", adm): bot.reply_to(message, "❌ Menu disabled."); return
            from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
            kb = InlineKeyboardMarkup(row_width=2)
            kb.add(InlineKeyboardButton("📊 Graphs", callback_data="menu_graphs"), InlineKeyboardButton("📈 Projection", callback_data="menu_proj"), InlineKeyboardButton("🎯 Performance", callback_data="menu_perf"), InlineKeyboardButton("🚨 Stock Check", callback_data="stock_check"), InlineKeyboardButton("⚖️ Distributors", callback_data="dist_compare"), InlineKeyboardButton("📋 Weekly Summary", callback_data="weekly_summary"))
            if adm: kb.add(InlineKeyboardButton("📅 Month vs Month", callback_data="mom_compare"), InlineKeyboardButton("🏆 Best/Worst", callback_data="best_worst"), InlineKeyboardButton("📊 Distributor Charts", callback_data="menu_dist"), InlineKeyboardButton("🏆 Peak Hours", callback_data="peak_hours"), InlineKeyboardButton("🎯 Target Status", callback_data="tgt_status"))
            bot.reply_to(message, "🤖 DTR Mainpuri Bot Menu\n\nKya dekhna chahte ho?", reply_markup=kb); return

        # ===== OTHER COMMANDS (Target, Graphs, etc.) =====
        _handle_part2(message, text, lo, ct, adm, uid)

    except Exception as e:
        try: bot.reply_to(message, "Error: " + str(e))
        except: pass

        def _handle_part2(message, text, lo, ct, adm, uid):
    try:
        # ===== TARGET SETTING =====
        # Weekly: "se week tgt 500"
        wtm = re.search(rf'^([a-z0-9\s]+?)\s+week\s+(?:target|tgt)\s+(\d+)$', lo)
        if wtm and check_perm("target_set", adm):
            dist_token, val = wtm.group(1).strip(), int(wtm.group(2))
            resolved = dist_token.title()
            for norm in _known_dist_names():
                if norm.startswith(normalize_name(dist_token)):
                    resolved = get_display_name(norm); break
            set_target(resolved, val, "week"); bot.reply_to(message, f"✅ {resolved} Weekly Target set: {val}"); return

        # Monthly: "se month tgt 2000"
        mtm = re.search(rf'^([a-z0-9\s]+?)\s+month\s+(?:target|tgt)\s+(\d+)$', lo)
        if mtm and check_perm("target_set", adm):
            dist_token, val = mtm.group(1).strip(), int(mtm.group(2))
            resolved = dist_token.title()
            for norm in _known_dist_names():
                if norm.startswith(normalize_name(dist_token)):
                    resolved = get_display_name(norm); break
            set_target(resolved, val, "month"); bot.reply_to(message, f"✅ {resolved} Monthly Target set: {val}"); return

        # Daily: "se tgt 100"
        tg = re.search(rf'^([a-z0-9\s]+?)\s+(?:target|tgt)\s+(\d+)$', lo)
        if tg and check_perm("target_set", adm):
            dist_token, val = tg.group(1).strip(), int(tg.group(2))
            resolved = dist_token.title()
            for norm in _known_dist_names():
                if norm.startswith(normalize_name(dist_token)):
                    resolved = get_display_name(norm); break
            set_target(resolved, val, "day"); bot.reply_to(message, f"✅ {resolved} Daily Target set: {val}"); return

        # Target status
        if ("target" in lo or "tgt" in lo) and any(w in lo for w in ["status", "kitna", "check", "dikhao"]):
            s = get_settings()
            lines = ["🎯 Current Targets", ""]
            for period, plabel in [("day", "📆 Daily"), ("week", "📊 Weekly"), ("month", "📅 Monthly")]:
                lines.append(plabel + ":")
                found = False
                for k, v in s.items():
                    prefix = f"target_{period}_"
                    if k.startswith(prefix) and v:
                        name_key = k[len(prefix):]
                        display = None
                        for norm in _known_dist_names():
                            if sanitize_key(get_display_name(norm)) == name_key:
                                display = get_display_name(norm); break
                        if not display and name_key == "uday": display = "Uday Comm Agr"
                        if not display and name_key == "mv": display = "Maa Vaishno Telecom"
                        if display:
                            lines.append(f"  • {get_dist_emoji(display)} {display}: {v}")
                            found = True
                if not found: lines.append("  (koi target set nahi)")
                lines.append("")
            bot.reply_to(message, "\n".join(lines)); return

        # ===== PROJECTIONS =====
        if any(w in lo for w in ["projection", "prediction", "predict", "forecast", "anuman"]):
            if not check_perm("projections", adm): bot.reply_to(message, "❌ Currently disabled."); return
            
            # Projection till date check (Feature 6)
            dm = re.search(r'(\d{1,2})\s*([a-z]{3,9})', lo)
            if dm:
                try:
                    dyy, mstr = int(dm.group(1)), dm.group(2).lower()[:3]
                    if mstr in MON and 1 <= dyy <= 31:
                        bot.reply_to(message, proj_till(dyy, MON[mstr])); return
                except: pass

            if any(w in lo for w in ["week", "hafte", "saaptah"]): bot.reply_to(message, proj_week())
            elif any(w in lo for w in ["month", "mahine", "mahina", "maasik", "mtd"]): bot.reply_to(message, proj_month())
            else: bot.reply_to(message, projection("day"))
            return

        # ===== ACHIEVEMENTS =====
        if "month" in lo and any(w in lo for w in ["ach", "achievement"]):
            if not check_perm("performance", adm): bot.reply_to(message, "❌ Currently disabled."); return
            send_mtd_with_btn(message.chat.id, reply_to_msg=message); return
        if "mahine" in lo and any(w in lo for w in ["ach", "achievement", "performance"]):
            if not check_perm("performance", adm): bot.reply_to(message, "❌ Currently disabled."); return
            send_mtd_with_btn(message.chat.id, reply_to_msg=message); return
        if "week" in lo and any(w in lo for w in ["ach", "achievement"]):
            if not check_perm("performance", adm): bot.reply_to(message, "❌ Currently disabled."); return
            bot.reply_to(message, week_ach()); return
        if "hafte" in lo and any(w in lo for w in ["ach", "achievement", "performance"]):
            if not check_perm("performance", adm): bot.reply_to(message, "❌ Currently disabled."); return
            bot.reply_to(message, week_ach()); return
        if any(w in lo for w in ["ftd", "aaj ka"]):
            if not check_perm("performance", adm): bot.reply_to(message, "❌ Currently disabled."); return
            bot.reply_to(message, day_ach()); return
        if any(w in lo for w in ["ach", "achievement", "achiv", "achiev"]):
            if not check_perm("performance", adm): bot.reply_to(message, "❌ Currently disabled."); return
            t = ext_time(lo)
            bot.reply_to(message, perf_alert(t[0], t[1]) if t else perf_alert()); return

        # Performance check
        hp = any(w in lo for w in ["performance", "perfomance", "alert"])
        hc = any(w in lo for w in ["check", "karo", "do", "batao", "dikhao", "dekho"])
        if hp and hc:
            if not check_perm("performance", adm): bot.reply_to(message, "❌ Currently disabled."); return
            t = ext_time(lo)
            bot.reply_to(message, perf_alert(t[0], t[1]) if t else perf_alert()); return

        # ===== GAP =====
        if lo.strip() == "gap":
            bot.reply_to(message, gap_daily_calc()); return

        # ===== CUSTOM REPORT =====
        if "report" in lo and (" se " in lo or " to " in lo):
            sd, ed = parse_range(lo)
            if sd and ed: bot.reply_to(message, custom_range(sd, ed)); return
            
        cr = re.search(r'^([a-z0-9\s]+?)\s*(?:ka\s*)?report$', lo)
        if cr:
            if not check_perm("custom_report", adm): bot.reply_to(message, "❌ Currently disabled."); return
            dy = int(re.search(r'(\d{1,2})\s*(?:din|days)', lo).group(1)) if re.search(r'(\d{1,2})\s*(?:din|days)', lo) else 7
            bot.reply_to(message, cust_rep(cr.group(1), dy)); return

        # ===== CHARTS =====
        dcm = re.search(r'\b(uday|mv|vaishno|maa\s*vaishno)\b.*\b(bar|line)\b', lo)
        if dcm and ("chart" in lo or "graph" in lo or lo.strip().startswith(dcm.group(1))):
            if not check_perm("graphs", adm): bot.reply_to(message, "❌ Currently disabled."); return
            dist, ctype = dcm.group(1), dcm.group(2)
            mtd = "mtd" in lo
            dy = int(re.search(r'(\d{1,2})\s*(?:din|days)', lo).group(1)) if re.search(r'(\d{1,2})\s*(?:din|days)', lo) else 7
            bot.send_message(message.chat.id, "⏳ Chart ban raha hai...")
            try:
                url = dist_chart(dist, ctype, dy, mtd=mtd)
                if url: bot.send_photo(message.chat.id, url)
                else: bot.send_message(message.chat.id, f"❌ '{dist}' ka chart nahi ban paya.")
            except Exception as ge: bot.send_message(message.chat.id, f"Chart error: {str(ge)}")
            return

        if any(w in lo for w in ["graph", "chart"]):
            if not check_perm("graphs", adm): bot.reply_to(message, "❌ Currently disabled."); return
            dy = int(re.search(r'(\d{1,2})\s*(?:din|days)', lo).group(1)) if re.search(r'(\d{1,2})\s*(?:din|days)', lo) else 7
            wb, wl, mtd = "bar" in lo or "column" in lo, "line" in lo or "trend" in lo, "mtd" in lo
            wa = any(w in lo for w in ["sabhi", "full", "teeno", "all", "sab", "sare"])
            bot.send_message(message.chat.id, "⏳ Graph ban raha hai...")
            ts = ["bar", "line"] if wa or (wb and wl) else (["line"] if wl else ["bar"])
            for t in ts:
                try:
                    bot.send_photo(message.chat.id, bar_chart(dy, mtd=mtd) if t == "bar" else line_chart(dy, mtd=mtd))
                    time.sleep(1)
                except Exception as ge: bot.send_message(message.chat.id, f"Graph error ({t}): {str(ge)}")
            return

        # ===== SUMMARIES =====
        if "weekly" in lo or "hafte ka summary" in lo or "hafte ki summary" in lo:
            if not check_perm("weekly_summary", adm): bot.reply_to(message, "❌ Currently disabled."); return
            bot.reply_to(message, weekly_sum())
            try: bot.send_photo(message.chat.id, line_chart(7))
            except: pass
            return
        if "monthly" in lo or "mahine ka summary" in lo or "mahine ki summary" in lo:
            if not check_perm("weekly_summary", adm): bot.reply_to(message, "❌ Currently disabled."); return
            bot.reply_to(message, monthly_sum())
            try: bot.send_photo(message.chat.id, line_chart(mtd=True))
            except: pass
            return

        # ===== COMPARE / MOM =====
        if "month compare" in lo or "mtd vs last" in lo or "mom" in lo:
            bot.reply_to(message, mom_compare()); return
        if any(w in lo for w in ["compare", "farq", "antar", "difference"]):
            if not check_perm("compare", adm): bot.reply_to(message, "❌ Currently disabled."); return
            parts = re.split(r'\baur\b|\bor\b|\bya\b|\band\b|\bvs\b|\bse\b', lo)
            an = []
            for p in parts:
                t = ext_time(p); d = ext_date(p)
                if t or d: an.append((d, t))
            if len(an) >= 2:
                a1, a2 = an[0], an[1]
                d1 = a1[0] or (datetime.now().date() - timedelta(days=1))
                d2 = a2[0] or datetime.now().date()
                t1 = a1[1] or (12, 0); t2 = a2[1] or (12, 0)
                r1 = find_rep(d1, t1[0], t1[1]); r2 = find_rep(d2, t2[0], t2[1])
                if not r1: bot.reply_to(message, f"❌ {d1.strftime('%d %b')} {t1[0]:02d}:{t1[1]:02d} ke aas-paas koi report nahi."); return
                if not r2: bot.reply_to(message, f"❌ {d2.strftime('%d %b')} {t2[0]:02d}:{t2[1]:02d} ke aas-paas koi report nahi."); return
                l1 = f"{d1.strftime('%d %b')} {t1[0]:02d}:{t1[1]:02d}"; l2 = f"{d2.strftime('%d %b')} {t2[0]:02d}:{t2[1]:02d}"
                bot.reply_to(message, cmp_text(r1, r2, l1, l2)); return
            lt = list(get_db().find({"text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", -1).limit(2))
            if len(lt) >= 2: bot.reply_to(message, cmp_text(lt[1], lt[0])); return
            bot.reply_to(message, "❌ Database mein kam se kam 2 MNP reports chahiye."); return

        # ===== BEST/WORST =====
        if "best day" in lo or "worst day" in lo or "best/worst" in lo:
            dy = int(re.search(r'(\d{1,2})\s*(?:din|days)', lo).group(1)) if re.search(r'(\d{1,2})\s*(?:din|days)', lo) else 30
            bot.reply_to(message, best_worst(dy)); return

        # ===== PEAK HOURS =====
        if any(w in lo for w in ["peak hour", "peak hours", "peak time"]):
            if not check_perm("peak_hours", adm): bot.reply_to(message, "❌ Currently disabled."); return
            dy = int(re.search(r'(\d{1,2})\s*(?:din|days)', lo).group(1)) if re.search(r'(\d{1,2})\s*(?:din|days)', lo) else 7
            bot.reply_to(message, peak_hours(dy)); return

        # ===== STOCK / BALANCE =====
        if any(w in lo for w in ["stock check", "stock alert", "balance check", "low stock", "stock status"]):
            if not check_perm("stock_check", adm): bot.reply_to(message, "❌ Currently disabled."); return
            th = int(re.search(r'threshold\s*(\d+)', lo).group(1)) if re.search(r'threshold\s*(\d+)', lo) else get_settings().get("stock_threshold", 3)
            bot.reply_to(message, stock_chk(th)); return

        # ===== GROWTH =====
        if any(w in lo for w in ["growth", "growth rate", "kitne percent badha"]):
            if not check_perm("performance", adm): bot.reply_to(message, "❌ Currently disabled."); return
            if any(w in lo for w in ["month", "mahine", "mahina"]): bot.reply_to(message, growth("month"))
            else: bot.reply_to(message, growth("week"))
            return

        # ===== AI FALLBACK =====
        r = client.chat.completions.create(messages=[{"role": "system", "content": "You are a helpful assistant. Reply in 1-3 lines."}, {"role": "user", "content": ct}], model="openai/gpt-oss-20b")
        bot.reply_to(message, r.choices[0].message.content)

    except Exception as e:
        try: bot.reply_to(message, "Error: " + str(e))
        except: pass

        # ==================== DISTRIBUTOR CHART HELPER ====================

def dist_chart(dist, ctype="bar", days=7, mtd=False):
    d = daily_data(days, mtd=mtd)
    dl = normalize_name(dist)
    matched_norm = None
    for norm in d["names"]:
        if norm == dl or norm.startswith(dl):
            matched_norm = norm; break
    if not matched_norm:
        smap = get_dist_short_map()
        if dl in smap: matched_norm = normalize_name(smap[dl])
    if not matched_norm: return None
    
    display = get_display_name(matched_norm)
    vals = d["per_name"].get(matched_norm, [0]*days)
    color = CHART_COLORS[d["names"].index(matched_norm) % len(CHART_COLORS)]
    title_txt = f"{display} - MTD" if mtd else f"{display} - Last {days} Days"
    if len(title_txt) > 60: title_txt = title_txt[:57] + "..."
    
    if ctype == "bar":
        cfg = {"type": "bar", "data": {"labels": d["labels"], "datasets": [
            {"label": display[:20], "data": vals, "backgroundColor": color}]},
               "options": {"title": {"display": True, "text": title_txt, "fontSize": 16},
                           "legend": {"display": False},
                           "plugins": {"datalabels": {"display": True, "color": "white", "anchor": "center", "align": "center",
                                                      "font": {"size": 11, "weight": "bold"},
                                                      "formatter": "function(v){return v>0?v:'';}"}}}}
    elif ctype == "line":
        cfg = {"type": "line", "data": {"labels": d["labels"], "datasets": [
            {"label": display[:20], "data": vals, "borderColor": color, "fill": False, "tension": 0.3, "borderWidth": 3,
             "datalabels": {"display": True, "align": "top", "anchor": "end", "offset": 6,
                            "color": color, "font": {"size": 11, "weight": "bold"},
                            "formatter": "function(v){return v>0?v:'';}"}}]},
               "options": {"title": {"display": True, "text": title_txt, "fontSize": 16},
                           "legend": {"display": False}, "layout": {"padding": {"top": 40}}}}
    else:
        return None
    return qc(cfg, h=400)

# ==================== CALLBACK HANDLERS ====================

@bot.callback_query_handler(func=lambda c: True)
def cb(call):
    try:
        bot.answer_callback_query(call.id)
        cid = call.message.chat.id
        mid = call.message.message_id
        d = call.data
        uid = call.from_user.id
        adm = is_admin(uid, call.from_user.username)
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

        if d == "menu_main":
            kb = build_main_menu_kb(adm)
            try: bot.edit_message_text("🤖 DTR Mainpuri Bot Menu\n\nKya dekhna chahte ho?", cid, mid, reply_markup=kb)
            except: bot.send_message(cid, "🤖 DTR Mainpuri Bot Menu\n\nKya dekhna chahte ho?", reply_markup=kb)
            return

        if d == "menu_graphs":
            kb = InlineKeyboardMarkup(row_width=2)
            kb.add(InlineKeyboardButton("📊 Bar", callback_data="graph_bar"), InlineKeyboardButton("📈 Line", callback_data="graph_line"))
            kb.add(InlineKeyboardButton("📊 MTD Bar", callback_data="graph_bar_mtd"), InlineKeyboardButton("📈 MTD Line", callback_data="graph_line_mtd"))
            kb.add(InlineKeyboardButton("🔙 Back to Menu", callback_data="menu_main"))
            try: bot.edit_message_text("📊 Graphs Menu\n\nKaunsa graph chahiye?", cid, mid, reply_markup=kb)
            except: bot.send_message(cid, "📊 Graphs Menu\n\nKaunsa graph chahiye?", reply_markup=kb)
            return

        if d in ("graph_bar", "graph_line", "graph_bar_mtd", "graph_line_mtd"):
            if not check_perm("graphs", adm): bot.send_message(cid, "❌ Currently disabled hai."); return
            mtd = d.endswith("_mtd")
            try: bot.send_photo(cid, bar_chart(7, mtd=mtd) if "bar" in d else line_chart(7, mtd=mtd))
            except Exception as e: bot.send_message(cid, f"Graph error: {str(e)}")
            return

        if d == "menu_proj":
            if not check_perm("projections", adm): bot.send_message(cid, "❌ Currently disabled hai."); return
            kb = InlineKeyboardMarkup(row_width=1)
            kb.add(InlineKeyboardButton("📊 FTD Projection (Aaj)", callback_data="proj_ftd"), InlineKeyboardButton("📅 Weekly Projection", callback_data="proj_week"), InlineKeyboardButton("📅 MTD Projection", callback_data="proj_month"), InlineKeyboardButton("🔙 Back to Menu", callback_data="menu_main"))
            try: bot.edit_message_text("📈 Projection Menu", cid, mid, reply_markup=kb)
            except: bot.send_message(cid, "📈 Projection Menu", reply_markup=kb)
            return

        if d == "proj_ftd": bot.send_message(cid, projection("day")); return
        if d == "proj_week": bot.send_message(cid, proj_week()); return
        if d == "proj_month": bot.send_message(cid, proj_month()); return

        if d == "menu_perf":
            if not check_perm("performance", adm): bot.send_message(cid, "❌ Currently disabled hai."); return
            kb = InlineKeyboardMarkup(row_width=1)
            kb.add(InlineKeyboardButton("📊 FTD Achievement", callback_data="perf_ftd"), InlineKeyboardButton("📅 Weekly Achievement", callback_data="perf_week"), InlineKeyboardButton("📅 MTD Achievement", callback_data="perf_month"), InlineKeyboardButton("⚠️ Performance Check", callback_data="perf_check"), InlineKeyboardButton("🔙 Back to Menu", callback_data="menu_main"))
            try: bot.edit_message_text("🎯 Performance Menu", cid, mid, reply_markup=kb)
            except: bot.send_message(cid, "🎯 Performance Menu", reply_markup=kb)
            return

        if d == "perf_ftd": bot.send_message(cid, day_ach()); return
        if d == "perf_week": bot.send_message(cid, week_ach()); return
        if d == "perf_month": send_mtd_with_btn(cid); return
        if d == "perf_check": bot.send_message(cid, perf_alert()); return
        if d == "gap_daily": bot.send_message(cid, gap_daily_calc()); return

        if d == "stock_check":
            if not check_perm("stock_check", adm): bot.send_message(cid, "❌ Currently disabled hai."); return
            bot.send_message(cid, stock_chk(get_settings().get("stock_threshold", 3))); return

        if d == "dist_compare":
            if not check_perm("distributors", adm): bot.send_message(cid, "❌ Currently disabled hai."); return
            bot.send_message(cid, dist_cmp(7)); return

        if d == "weekly_summary":
            if not check_perm("weekly_summary", adm): bot.send_message(cid, "❌ Currently disabled hai."); return
            bot.send_message(cid, weekly_sum())
            try: bot.send_photo(cid, line_chart(7))
            except: pass
            return

        if d == "mom_compare": bot.send_message(cid, mom_compare()); return
        if d == "best_worst": bot.send_message(cid, best_worst(30)); return

        if d == "menu_dist":
            if not check_perm("graphs", adm): bot.send_message(cid, "❌ Currently disabled hai."); return
            names = sorted(_known_dist_names())
            if not names: bot.send_message(cid, "❌ Koi distributor data nahi mila."); return
            kb = InlineKeyboardMarkup(row_width=2)
            for n in names[:8]:
                display = get_display_name(n)
                label = display[:20] + "..." if len(display) > 20 else display
                kb.add(InlineKeyboardButton(f"{get_dist_emoji(display)} {label}", callback_data=f"dchart:{n}:bar"))
            kb.add(InlineKeyboardButton("🔙 Back to Menu", callback_data="menu_main"))
            try: bot.edit_message_text("📊 Distributor Charts\n\nKaunsa distributor?", cid, mid, reply_markup=kb)
            except: bot.send_message(cid, "📊 Distributor Charts\n\nKaunsa distributor?", reply_markup=kb)
            return

        if d.startswith("dchart:"):
            parts = d.split(":")
            if len(parts) >= 3:
                token, ctype = parts[1], parts[2]
                try:
                    url = dist_chart(token, ctype, 7)
                    if url: bot.send_photo(cid, url)
                    else: bot.send_message(cid, f"❌ '{token}' ka chart nahi ban paya.")
                except Exception as e: bot.send_message(cid, f"Chart error: {str(e)}")
            return

        if d == "peak_hours":
            if not check_perm("peak_hours", adm): bot.send_message(cid, "❌ Currently disabled hai."); return
            bot.send_message(cid, peak_hours(7)); return

        if d == "tgt_status":
            if not check_perm("target_status", adm): bot.send_message(cid, "❌ Currently disabled hai."); return
            s = get_settings()
            lines = ["🎯 Current Targets", ""]
            for period, plabel in [("day", "📆 Daily"), ("week", "📊 Weekly"), ("month", "📅 Monthly")]:
                lines.append(plabel + ":")
                found = False
                for k, v in s.items():
                    prefix = f"target_{period}_"
                    if k.startswith(prefix) and v:
                        name_key = k[len(prefix):]
                        display = None
                        for norm in _known_dist_names():
                            if sanitize_key(get_display_name(norm)) == name_key:
                                display = get_display_name(norm); break
                        if not display and name_key == "uday": display = "Uday Comm Agr"
                        if not display and name_key == "mv": display = "Maa Vaishno Telecom"
                        if display: lines.append(f"  • {get_dist_emoji(display)} {display}: {v}"); found = True
                if not found: lines.append("  (koi target set nahi)")
                lines.append("")
            bot.send_message(cid, "\n".join(lines)); return

    except Exception as e:
        try: bot.send_message(cid, f"Error: {str(e)}")
        except: pass

def build_main_menu_kb(adm):
    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
    kb = InlineKeyboardMarkup(row_width=2)
    kb.add(InlineKeyboardButton("📊 Graphs", callback_data="menu_graphs"), InlineKeyboardButton("📈 Projection", callback_data="menu_proj"), InlineKeyboardButton("🎯 Performance", callback_data="menu_perf"), InlineKeyboardButton("🚨 Stock Check", callback_data="stock_check"), InlineKeyboardButton("⚖️ Distributors", callback_data="dist_compare"), InlineKeyboardButton("📋 Weekly Summary", callback_data="weekly_summary"))
    if adm: kb.add(InlineKeyboardButton("📅 Month vs Month", callback_data="mom_compare"), InlineKeyboardButton("🏆 Best/Worst", callback_data="best_worst"), InlineKeyboardButton("📊 Distributor Charts", callback_data="menu_dist"), InlineKeyboardButton("🏆 Peak Hours", callback_data="peak_hours"), InlineKeyboardButton("🎯 Target Status", callback_data="tgt_status"))
    return kb

# ==================== WELCOME MESSAGE ====================

@bot.message_handler(content_types=['new_chat_members'])
def welcome_new_member(message):
    try:
        if not is_report_group(message.chat.id): return
        for member in message.new_chat_members:
            if member.is_bot: continue
            name = member.first_name or member.username or "Member"
            welcome_text = (f"🎉 Welcome to DTR Mainpuri Group!\n\n👋 Hello {name} Sir!\n🤝 Aapka swagat hai!\n\n"
                            "🤵 Mai hu Akash Sir ka Personal Assistant Report's\n\n"
                            "📊 Aapki kisi bhi madad ke liye main yahi hoon —\n"
                            "mujhe bulane ke liye tag karke /menu bhejen")
            bot.send_message(message.chat.id, welcome_text)
    except Exception as e: print("Welcome error:", str(e))

# ============================================================
# PART 10: Remaining Helpers, Webhook Routes & Entry Point
# ============================================================

# ==================== REMAINING HELPERS ====================

def send_mtd_with_btn(chat_id, reply_to_msg=None):
    text = month_ach()
    has_tgt = any(k.startswith("target_month_") and v for k, v in get_settings().items())
    if has_tgt:
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
        kb = InlineKeyboardMarkup(row_width=1).add(InlineKeyboardButton("📊 Daily Required as per Gap", callback_data="gap_daily"))
        if reply_to_msg: bot.reply_to(reply_to_msg, text, reply_markup=kb)
        else: bot.send_message(chat_id, text, reply_markup=kb)
    else:
        if reply_to_msg: bot.reply_to(reply_to_msg, text)
        else: bot.send_message(chat_id, text)

def perf_alert(h=None, mi=None):
    now = datetime.now()
    if h is not None:
        r = None
        utc0 = datetime.combine(now.date(), datetime.min.time()).timestamp() - IST
        reps = list(get_db().find({"timestamp": {"$gte": utc0}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", 1))
        if reps: r = min(reps, key=lambda x: abs(datetime.fromtimestamp(x["timestamp"] + IST).hour + datetime.fromtimestamp(x["timestamp"] + IST).minute/60 - (h + (mi or 0)/60)))
        if not r: return f"❌ {h:02d}:{(mi or 0):02d} ke aas-paas report nahi mili."
        lbl = f"till {h:02d}:{(mi or 0):02d}"
    else:
        utc0 = datetime.combine(now.date(), datetime.min.time()).timestamp() - IST
        reps = list(get_db().find({"timestamp": {"$gte": utc0}, "text": {"$regex": "FTA MNP|FTD"}}).sort("timestamp", -1).limit(1))
        if not reps: return "⚠️ Aaj koi report nahi aayi."
        r, lbl = reps[0], "latest"
        
    p = r.get("parsed") or parse_mnp(r.get("text", ""))
    if not p: return "❌ Report parse nahi ho paayi."
    
    tds, yds = today_str(), yest_str()
    alerts, extras = [], []
    for n, v_dict in p.get("distributors", {}).items():
        v, tgt, em = v_dict.get("total", 0), get_target(n, "day"), get_dist_emoji(n)
        if not tgt: continue
        if v < tgt:
            gap = tgt - v
            alerts.append(f"{em} {n}: {v}/{tgt} ({int(v/tgt*100)}%) - gap {gap}")
            if get_settings().get(f"last_fail_{sanitize_key(n)}") == yds: extras.append(f"❗ {n} - aap aaj bhi target pura nahi kar paye!")
            upd_setting(f"last_fail_{sanitize_key(n)}", tds)
        else: upd_setting(f"last_fail_{sanitize_key(n)}", "")
            
    if alerts:
        msg = f"⚠️ Low Performance Alert ({lbl})\n\n" + "\n".join(alerts)
        if extras: msg += "\n\n" + "\n".join(extras)
        for n, v_dict in p.get("distributors", {}).items():
            v, tgt = v_dict.get("total", 0), get_target(n, "day")
            if tgt and v >= tgt: msg += f"\n✅ {get_dist_emoji(n)} {n} ne target pura kar liya!"
        return msg
    return f"✅ Sab targets pura ho gaye ({lbl})"

def best_worst(days=30):
    d = daily_data(days)
    nz = [(d["labels"][i], d["total"][i]) for i in range(len(d["total"])) if d["total"][i] > 0]
    if not nz: return "❌ Koi data nahi."
    best, worst = max(nz, key=lambda x: x[1]), min(nz, key=lambda x: x[1])
    return f"🏆 Best/Worst Day (last {days} days)\n\n🥇 Best day: {best[0]} — {best[1]} MNP\n📉 Worst day: {worst[0]} — {worst[1]} MNP"

def cust_rep(dist, days=7):
    d = daily_data(days)
    dl = normalize_name(dist)
    matched_norm = None
    for norm in d["names"]:
        if norm == dl or norm.startswith(dl):
            matched_norm = norm; break
    if not matched_norm:
        smap = get_dist_short_map()
        if dl in smap: matched_norm = normalize_name(smap[dl])
    if not matched_norm: return f"❌ Distributor '{dist}' nahi pehchana."
    
    display = get_display_name(matched_norm)
    vals = d["per_name"].get(matched_norm, [0]*days)
    tot, dd = sum(vals), len([v for v in vals if v > 0])
    av = int(tot/dd) if dd else 0
    bi = vals.index(max(vals)) if vals else 0
    
    lines = [f"{get_dist_emoji(display)} {display} - Last {days} Days", "",
             f"Total: {tot}", f"Daily avg: {av}/din",
             f"Best day: {d['labels'][bi]} ({max(vals)})", "", "Daily breakdown:"]
    for i, l in enumerate(d["labels"]): lines.append(f"• {l}: {vals[i]}")
    return "\n".join(lines)

def cmp_text(r1, r2, l1="Pehle", l2="Ab"):
    p1 = r1.get("parsed") or parse_mnp(r1.get("text", ""))
    p2 = r2.get("parsed") or parse_mnp(r2.get("text", ""))
    if not p1 or not p2: return "Reports parse nahi ho paayi."
    lines = ["📊 MNP Comparison", f"{l1}: {r1.get('date_str','')} (till {p1.get('report_time','?')})", f"{l2}: {r2.get('date_str','')} (till {p2.get('report_time','?')})", ""]
    for d in sorted(set(p1["distributors"]) | set(p2["distributors"])):
        a = p1["distributors"].get(d, {}).get("total", 0)
        b = p2["distributors"].get(d, {}).get("total", 0)
        diff = b - a
        lines.append(f"{get_dist_emoji(d)} {d}: {a} -> {b} ({'+' if diff>=0 else ''}{diff})")
    a = (p1["total"] or {}).get("total", 0)
    b = (p2["total"] or {}).get("total", 0)
    diff = b - a
    lines.append("")
    lines.append(f"🎯 Total: {a} -> {b} ({'+' if diff>=0 else ''}{diff})")
    return "\n".join(lines)

# ==================== VERCEL WEBHOOK ROUTES ====================

@app.route('/webhook', methods=['POST'])
def webhook():
    try:
        update = telebot.types.Update.de_json(request.get_data().decode('utf-8'))
        bot.process_new_updates([update])
        return "OK", 200
    except Exception as e: return "Error", 500

@app.route('/set-webhook', methods=['GET'])
def set_webhook_route():
    try:
        host = request.headers.get('Host', '')
        bot.remove_webhook(); time.sleep(1)
        bot.set_webhook(url=f"https://{host}/webhook")
        return f"✅ Webhook set: https://{host}/webhook", 200
    except Exception as e: return f"❌ Error: {e}", 500

@app.route('/init', methods=['GET'])
def init_route():
    try: return "✅ Migration done", 200
    except Exception as e: return f"❌ Error: {e}", 500

@app.route('/webhook-info', methods=['GET'])
def webhook_info():
    try:
        info = bot.get_webhook_info()
        return f"URL: {info.url}\nPending: {info.pending_update_count}\nLast error: {info.last_error_message or 'None'}", 200
    except Exception as e: return f"Error: {e}", 500

# ==================== VERCEL ENTRY POINT ====================

handler = app    
