#!/usr/bin/env python3
"""エクス・アリーナ東京の番長・獣王データを みんレポ から取り込み、data.json を更新する。

GitHub Actions から毎日実行される。標準ライブラリのみ使用。
- みんレポの店舗タグページから日別レポートを探し、未取り込みの日を機種別ページから読む
- 平均行と照合して読み取りを検証する
- 予想（forecastHistory）と結果を照らし合わせて dateBadges / predictions を追加する
- forecast.json（Claudeが書く予想）があれば nextForecast に反映、なければ自動で印を出す
"""
import datetime as dt
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data.json"
FORECAST = ROOT / "forecast.json"
TAG_URL = "https://min-repo.com/tag/%e3%82%a8%e3%82%af%e3%82%b9%e3%83%bb%e3%82%a2%e3%83%aa%e3%83%bc%e3%83%8a%e6%9d%b1%e4%ba%ac/"
KISHU = {"bancho": "押忍!番長番付", "juoh": "スマスロ獣王"}
JST = dt.timezone(dt.timedelta(hours=9))
WD = "月火水木金土日"
UA = "Mozilla/5.0 (exarena-paper data updater; +https://minerva330.github.io/exarena-paper/)"
LOG = []


def log(msg):
    print(msg)
    LOG.append(msg)


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ja"})
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                body = r.read().decode("utf-8", "replace")
                title = re.search(r"<title>([^<]*)", body)
                log(f"GET {url[:60]} -> {r.status}, {len(body)} bytes, title={title.group(1)[:40] if title else '-'}")
                return body
        except Exception as e:  # noqa: BLE001
            log(f"fetch failed ({i + 1}/3) {url[:60]}: {e}")
            time.sleep(5)
    return ""


def today():
    return dt.datetime.now(JST).date()


def to_date(md, ref=None):
    ref = ref or today()
    m, d = map(int, md.split("/"))
    y = ref.year - (1 if m > ref.month + 1 else 0)
    return dt.date(y, m, d)


def md(d):
    return f"{d.month}/{d.day}"


def label(d):
    return f"{d.month}/{d.day}（{WD[d.weekday()]}）"


def num(s):
    s = s.strip().replace(",", "").replace("+", "").replace("\u2212", "-").replace("&#8722;", "-").replace("&minus;", "-")
    return int(s) if re.fullmatch(r"-?\d+", s) else None


def cells(row):
    return [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S)]


def report_ids(html):
    """店舗タグページ → {'12/20': '3540358', ...}"""
    out = {}
    for rid, m, d in re.findall(r'href="https://min-repo\.com/(\d+)/">(\d+)/(\d+)\(', html):
        out.setdefault(f"{int(m)}/{int(d)}", rid)
    return out


def parse_kishu(html, units):
    """機種別ページ → {unit: (diff, bb, rb, synth_den)}。検証に失敗したら None。"""
    i = html.find("データ一覧</h2>")
    if i < 0:
        return None
    table = html[i: html.find("</table>", i)]
    rows, avg = {}, None
    for r in re.findall(r"<tr[^>]*>(.*?)</tr>", table, re.S):
        c = cells(r)
        if len(c) < 8:
            continue
        if c[0] == "平均":
            avg = num(c[1])
        elif c[0] in units:
            den = re.match(r"1/(\d+)", c[7])
            rows[c[0]] = (num(c[1]), num(c[4]) or 0, num(c[5]) or 0, int(den.group(1)) if den else None)
    if set(rows) != set(units) or any(v[0] is None for v in rows.values()):
        log(f"  units mismatch: got {sorted(rows)}")
        for r in re.findall(r"<tr[^>]*>(.*?)</tr>", table, re.S)[:3]:
            log("  row: " + repr(r[:300]))
        return None
    calc = sum(v[0] for v in rows.values()) / len(rows)
    if avg is not None and abs(calc - avg) > 1:
        log(f"  average check failed: calc {calc:.1f} vs page {avg}")
        return None
    return rows


def diff(m, u, d):
    c = m["data"].get(u, {}).get(d)
    return c.get("diff") if isinstance(c, dict) else c


def split_units(s):
    return [x for x in re.split(r"[・,、\s]+", s) if x]


def evaluate(key, m, d):
    """forecastHistory[d] があれば結果と照らし合わせて dateBadges / predictions を作る。"""
    fc = m.get("forecastHistory", {}).get(d)
    if not fc or d in m.get("dateBadges", {}):
        return
    marks = {}
    for x in fc.get("marks", []):
        for u in split_units(x.get("unit", "")):
            if u in m["units"]:
                marks[u] = x["mark"]
    if not marks:
        return
    nonx = [u for u, mk in marks.items() if mk != "×"]
    wins = sum(1 for u in nonx if (diff(m, u, d) or 0) > 0)
    plus = sum(1 for u in m["units"] if (diff(m, u, d) or 0) > 0)
    verdict = "HIT" if nonx and wins == len(nonx) else ("MISS" if wins == 0 else "MIX")
    vals = [diff(m, u, d) or 0 for u in m["units"]]
    if key == "bancho":
        text = f"印{wins}/{len(nonx)}勝"
        result = f"全体 {sum(vals):+,}枚 / " + " / ".join(f"{u} {diff(m, u, d):+,}" for u in marks)
        stats = "B/R：掲載 ｜ 合成：掲載"
    else:
        text = f"{plus}/{len(m['units'])}プラス"
        avg = round(sum(vals) / len(vals))
        result = stats = f"平均 {avg:+,}枚"
    m.setdefault("dateBadges", {})[d] = {"verdict": verdict, "text": text, "marks": marks}
    picks = " ".join(f"{x['mark']}{x['unit']}" for x in fc.get("marks", []))
    m.setdefault("predictions", []).append({
        "date": d, "event": fc.get("event") or m["events"].get(d, ""), "picks": picks,
        "result": result, "stats": stats, "verdict": verdict, "label": f"{text}（印{wins}/{len(nonx)}的中）" if key == "juoh" else text,
    })
    print(f"  evaluated forecast {d}: {text} {verdict}")


def recap(key, m):
    d = m["dates"][-1]
    vals = {u: diff(m, u, d) for u in m["units"]}
    tot = sum(vals.values())
    allsum = sum(diff(m, u, x) or 0 for u in m["units"] for x in m["dates"])
    if key == "bancho":
        right = sum(v for u, v in vals.items() if int(u) <= 1091)
        left = sum(v for u, v in vals.items() if int(u) >= 1092)
        plus = sum(v > 0 for v in vals.values())
        m["banner"] = f"自動更新 / {d}全体 {tot:+,}枚 / {len(m['dates'])}日累計 {allsum:+,}枚"
        m["prevRecap"] = f"前日{d}結果：全体{tot:+,}枚（右島{right:+,} / 左島{left:+,}） {plus}/16台プラス"
    else:
        avg = round(tot / len(vals))
        m["banner"] = f"自動更新 / {d}平均 {avg:+,}枚"
        order = sorted(vals, key=lambda u: -vals[u])
        parts = []
        for u in order:
            c = m["data"][u][d]
            parts.append(f"{u} {c['diff']:+,}({c['bonus']}, {c['synth']})")
        m["prevRecap"] = f"前日{d}結果：" + " / ".join(parts)


def synth_den(m, u, days):
    g = bb = 0
    for d in days:
        c = m["data"][u].get(d, {})
        mb = re.match(r"B(\d+)/R(\d+)", str(c.get("bonus", "")))
        ms = re.match(r"1/(\d+)", str(c.get("synth", "")))
        if mb and ms:
            n = int(mb.group(1)) + int(mb.group(2))
            g += n * int(ms.group(1))
            bb += n
    return round(g / bb) if bb else None


def auto_forecast(key, m, target):
    """Claudeの予想がない日のための自動の印。通算成績・直近の合成・前日の凹みを点数化。"""
    us, ds = m["units"], m["dates"]
    last = ds[-1]
    window = ds[-30:]
    tot = {u: sum(diff(m, u, d) or 0 for d in window) for u in us}
    prev = {u: diff(m, u, last) or 0 for u in us}
    syn = {u: synth_den(m, u, ds[-3:]) or 999 for u in us}

    def rank(vals, reverse):
        order = sorted(us, key=lambda u: vals[u], reverse=reverse)
        return {u: 1 - i / (len(us) - 1) for i, u in enumerate(order)}

    rt, rs, rp = rank(tot, True), rank(syn, False), rank(prev, False)
    score = {u: 0.45 * rt[u] + 0.35 * rs[u] + 0.20 * rp[u] for u in us}
    order = sorted(us, key=lambda u: -score[u])
    n_ren, n_x = (2, 2) if len(us) >= 10 else (1, 1)
    picks = [("◎", [order[0]]), ("○", [order[1]]), ("▲", [order[2]]),
             ("△", order[3:3 + n_ren]), ("×", order[-n_x:])]

    def why(u):
        s = f"直近{len(window)}日 {tot[u]:+,}枚・前日 {prev[u]:+,}枚"
        if syn[u] != 999:
            s += f"・直近3日の合成1/{syn[u]}"
        return s

    marks = [{"mark": mk, "unit": "・".join(g), "reason": " ／ ".join(why(u) for u in g)} for mk, g in picks]
    return {
        "targetDate": label(target), "event": m["events"].get(md(target), ""),
        "lead": f"（自動選定）直近{len(window)}日の成績・直近3日の合成・前日の凹みからの戻りを点数化して選びました。",
        "marks": marks, "stopLine": "朝イチから合成1/140より重い展開なら深追いせずヤメ", "auto": True,
    }


def main():
    data = json.loads(DATA.read_text(encoding="utf-8"))
    before = json.dumps(data, ensure_ascii=False, sort_keys=True)
    fc_file = json.loads(FORECAST.read_text(encoding="utf-8")) if FORECAST.exists() else {}
    t = today()

    # 1) forecast.json のイベント名を反映
    for m in data["machines"].values():
        for d, ev in (fc_file.get("events") or {}).items():
            m.setdefault("events", {})[d] = ev
        # 現在の nextForecast も履歴に残す（答え合わせ用）
        nf = m.get("nextForecast")
        if nf and nf.get("targetDate"):
            m.setdefault("forecastHistory", {}).setdefault(nf["targetDate"].split("（")[0], nf)

    # 2) みんレポから未取り込みの日を読む
    ids = report_ids(fetch(TAG_URL))
    log(f"report pages found: {sorted(ids, key=to_date)[-7:]}")
    for key, m in data["machines"].items():
        last = to_date(m["dates"][-1])
        todo = sorted((d for d in ids if last < to_date(d) < t), key=to_date)
        added = False
        for d in todo:
            url = f"https://min-repo.com/{ids[d]}/?kishu={urllib.parse.quote(KISHU[key])}"
            try:
                rows = parse_kishu(fetch(url), m["units"])
            except Exception as e:  # noqa: BLE001
                log(f"{key} {d}: parse error {e!r}")
                rows = None
            if rows is None:
                log(f"{key} {d}: skipped (data not ready or check failed)")
                break  # 日付の連続性を保つため、この日以降は次回に回す
            for u, (df, bb, rb, den) in rows.items():
                m["data"][u][d] = {"diff": df, "bonus": f"B{bb}/R{rb}", "synth": f"1/{den}" if den else "-"}
            m["dates"].append(d)
            log(f"{key} {d}: added {len(rows)} units")
            evaluate(key, m, d)
            added = True
            time.sleep(2)
        if added:
            recap(key, m)

    # 3) 本日の予想
    for key, m in data["machines"].items():
        target = t
        fc = fc_file.get(key)
        if fc and fc.get("targetDate", "").split("（")[0] == md(target):
            fc = dict(fc)
            fc["targetDate"] = label(target)
            fc.setdefault("event", m["events"].get(md(target), ""))
            m["nextForecast"] = fc
        elif (m.get("nextForecast") or {}).get("targetDate", "").split("（")[0] != md(target):
            m["nextForecast"] = auto_forecast(key, m, target)
            print(f"{key}: auto forecast for {md(target)}")
        m.setdefault("forecastHistory", {})[md(target)] = m["nextForecast"]
        # 履歴は直近60日分だけ残す
        hist = m["forecastHistory"]
        for d in sorted(hist, key=to_date)[:-60]:
            del hist[d]

    data["updateLog"] = LOG  # 直近の実行内容（サイトの表示には使われない）
    after = json.dumps(data, ensure_ascii=False, sort_keys=True)
    if after != before:
        data["updatedAt"] = dt.datetime.now(JST).isoformat(timespec="seconds")
        DATA.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("data.json updated")
    else:
        print("no changes")


if __name__ == "__main__":
    main()
