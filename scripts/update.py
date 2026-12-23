#!/usr/bin/env python3
"""エクス・アリーナ東京の番長・獣王データを data.json にまとめる。

GitHub Actions から実行される。標準ライブラリのみ使用。外部サイトへはアクセスしない。
- forecast.json の newData（Claudeの予約タスクが みんレポ から読んだ台別データ）を取り込む
- 平均値と照合して検証する
- 予想（forecastHistory）と結果を照らし合わせて dateBadges / predictions を追加する
- forecast.json（Claudeが書く予想）があれば nextForecast に反映、なければ自動で印を出す
"""
import datetime as dt
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data.json"
FORECAST = ROOT / "forecast.json"
JST = dt.timezone(dt.timedelta(hours=9))
WD = "月火水木金土日"
LOG = []


def log(msg):
    print(msg)
    LOG.append(msg)


def today():
    return dt.datetime.now(JST).date()


def to_date(md, ref=None):
    ref = ref or today()
    m, d = map(int, md.split("/"))
    y = ref.year
    if m > ref.month + 6:
        y -= 1
    elif m < ref.month - 6:
        y += 1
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
    day_units = [u for u in m["units"] if diff(m, u, d) is not None]  # その日に稼働していた台
    marks = {u: mk for u, mk in marks.items() if u in day_units}
    if not marks:
        return
    nonx = [u for u, mk in marks.items() if mk != "×"]
    wins = sum(1 for u in nonx if (diff(m, u, d) or 0) > 0)
    plus = sum(1 for u in day_units if (diff(m, u, d) or 0) > 0)
    verdict = "HIT" if nonx and wins == len(nonx) else ("MISS" if wins == 0 else "MIX")
    vals = [diff(m, u, d) for u in day_units]
    if key == "bancho":
        text = f"印{wins}/{len(nonx)}勝"
        result = f"全体 {sum(vals):+,}枚 / " + " / ".join(f"{u} {diff(m, u, d):+,}" for u in marks)
        stats = "B/R：掲載 ｜ 合成：掲載"
    else:
        text = f"{plus}/{len(day_units)}プラス"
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
    vals = {u: diff(m, u, d) for u in m["units"] if diff(m, u, d) is not None}
    tot = sum(vals.values())
    allsum = sum(diff(m, u, x) or 0 for u in m["units"] for x in m["dates"])
    if key == "bancho":
        right = sum(v for u, v in vals.items() if int(u) <= 1091)
        left = sum(v for u, v in vals.items() if int(u) >= 1092)
        plus = sum(v > 0 for v in vals.values())
        m["banner"] = f"自動更新 / {d}全体 {tot:+,}枚 / {len(m['dates'])}日累計 {allsum:+,}枚"
        m["prevRecap"] = f"前日{d}結果：全体{tot:+,}枚（右島{right:+,} / 左島{left:+,}） {plus}/{len(vals)}台プラス"
    else:
        avg = round(tot / len(vals))
        m["banner"] = f"自動更新 / {d}平均 {avg:+,}枚"
        order = sorted(vals, key=lambda u: -vals[u])
        parts = []
        for u in order:
            c = m["data"][u][d]
            extra = c['bonus'] if c.get('synth') in (None, "-") else f"{c['bonus']}, {c['synth']}"
            parts.append(f"{u} {c['diff']:+,}({extra})")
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


def stop_line(m):
    """機種ごとの撤退ライン。過去データの「勝った台」と「負けた台」の合成確率の中央値から線を引く。"""
    win, lose = [], []
    for u in m["units"]:
        for d in m["dates"]:
            c = m["data"].get(u, {}).get(d, {})
            ms = re.match(r"1/(\d+)", str(c.get("synth", "")))
            v = diff(m, u, d)
            if not ms or v is None:
                continue
            (win if v > 0 else lose).append(int(ms.group(1)))
    if not win and not lose:  # 合成が無い（パチンコなど）
        return "回りが悪く、投資がかさむ展開なら深追いせずヤメ（データから決められる基準がまだありません）"
    if len(win) < 8 or len(lose) < 8:
        return f"データがまだ少ないため目安なし（勝ち台{len(win)}件・負け台{len(lose)}件）。朝イチから大きく凹む展開なら深追いしない"
    med = lambda a: sorted(a)[len(a) // 2]
    w, l = med(win), med(lose)
    if l - w <= 10:  # 勝ち台と負け台で合成にほとんど差が無い機種は、合成では見分けにくい
        return f"この機種は勝ち台（中央値1/{w}）と負け台（1/{l}）で合成の差が小さく、合成では見切りにくい。ボーナス間の大きなハマりや投資額の上限で見切る"
    th = round((w + l) / 2)
    return f"朝イチから合成1/{th}より重い展開なら深追いせずヤメ（この機種の過去{len(m['dates'])}日：勝ち台の合成は中央値1/{w}、負け台は1/{l}）"


def auto_forecast(key, m, target):
    """Claudeの予想がない日のための自動の印。通算成績・直近の合成・前日の凹みを点数化。"""
    us, ds = (m.get("activeUnits") or m["units"]), m["dates"]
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
        "marks": marks, "stopLine": stop_line(m), "auto": True,
    }


def main():
    data = json.loads(DATA.read_text(encoding="utf-8"))
    before = json.dumps(data, ensure_ascii=False, sort_keys=True)
    fc_file = json.loads(FORECAST.read_text(encoding="utf-8")) if FORECAST.exists() else {}
    t = today()

    # 0) 新しい機種（forecast.json の newMachines）を追加
    for key, mach in (fc_file.get("newMachines") or {}).items():
        if key not in data["machines"]:
            data["machines"][key] = mach
            log(f"{key}: new machine added ({len(mach.get('dates', []))} days)")

    # 1) forecast.json のイベント名を反映
    for m in data["machines"].values():
        for d, ev in (fc_file.get("events") or {}).items():
            m.setdefault("events", {})[d] = ev
        # 現在の nextForecast も履歴に残す（答え合わせ用）
        nf = m.get("nextForecast")
        if nf and nf.get("targetDate"):
            m.setdefault("forecastHistory", {}).setdefault(nf["targetDate"].split("（")[0], nf)

    # 1b) 今後のイベント（明日以降）。届いたら差し替え、過ぎた日は消す
    up = fc_file.get("upcoming")
    if isinstance(up, dict) and up:
        data["upcomingEvents"] = {d: e for d, e in up.items() if e}
    fm = fc_file.get("floorMap")
    if isinstance(fm, dict) and fm.get("updated"):
        data["floorMap"] = {"updated": str(fm["updated"])[:20], "checked": str(fm.get("checked", ""))[:20]}
    # 店全体（スロット全台）の集計。日付ごとに直近30日分だけ残す
    hl = fc_file.get("hall")
    if isinstance(hl, dict):
        store = data.setdefault("hall", {})
        for d, v in hl.items():
            if isinstance(v, dict) and v.get("units"):
                store[str(d)] = {k: v.get(k) for k in ("total", "avg", "win", "units", "games")}
        for d in sorted(store, key=to_date)[:-30]:
            store.pop(d, None)
    # 全台の差枚TOP20（みんレポの全台ページの上位）。日付ごとに直近7日分だけ残す
    at = fc_file.get("allTop")
    if isinstance(at, dict) and at.get("date") and isinstance(at.get("rows"), list) and at["rows"]:
        store = data.setdefault("allTop", {})
        store[str(at["date"])] = [r for r in at["rows"] if isinstance(r, list) and len(r) >= 3][:20]
        for d in sorted(store, key=to_date)[:-7]:
            store.pop(d, None)
    vd = fc_file.get("verdicts")
    if isinstance(vd, dict) and vd:
        data["upcomingVerdict"] = {d: v for d, v in vd.items() if isinstance(v, dict) and v.get("v")}
    if data.get("upcomingVerdict"):
        data["upcomingVerdict"] = {d: v for d, v in data["upcomingVerdict"].items() if to_date(d) >= t}  # 当日分も残す（今日の結論で使う）
    if data.get("upcomingEvents"):
        data["upcomingEvents"] = {d: e for d, e in sorted(data["upcomingEvents"].items(), key=lambda x: to_date(x[0])) if to_date(d) > t}

    # 2) forecast.json の newData を取り込む（日付順・未取り込みの日だけ）
    new = fc_file.get("newData") or {}
    for key, m in data["machines"].items():
        days = new.get(key) or {}
        added = False
        for d in sorted(days, key=to_date):
            if d in m["dates"] or to_date(d) >= t:
                continue
            day = days[d]
            rows = day.get("units") or {}
            if not rows:
                continue
            if set(rows) != set(m["units"]):
                # 台数の増減（撤去・増台）。平均の照合が通れば受け入れ、新しい台番は追加する
                gone = sorted(set(m["units"]) - set(rows), key=int)
                newu = sorted(set(rows) - set(m["units"]), key=int)
                log(f"{key} {d}: units changed (-{','.join(gone) or 'なし'} / +{','.join(newu) or 'なし'})")
            vals = [rows[u][0] for u in rows]
            if "avg" in day and abs(sum(vals) / len(vals) - day["avg"]) > 1:
                log(f"{key} {d}: average check failed")
                continue
            for u in rows:
                if u not in m["units"]:
                    m["units"].append(u)
                    m["units"].sort(key=int)
                    m["data"].setdefault(u, {})
            for u, row in rows.items():
                if len(row) == 2:  # パチンコ：[差玉, 回転数]
                    m["data"][u][d] = {"diff": row[0], "bonus": f"{row[1]:,}回転", "synth": "-"}
                else:  # スロット：[差枚, BB, RB, 合成の分母]
                    df, bb, rb, den = row
                    m["data"][u][d] = {"diff": df, "bonus": f"B{bb}/R{rb}", "synth": f"1/{den}" if den else "-"}
            m["dates"].append(d)
            m["dates"].sort(key=to_date)
            log(f"{key} {d}: added {len(rows)} units")
            evaluate(key, m, d)
            added = True
        if added:
            recap(key, m)

    # 2b) 最新日に稼働している台（撤去された台を予想から外すため）
    for key, m in data["machines"].items():
        if m.get("dates"):
            last = m["dates"][-1]
            act = [u for u in m["units"] if last in m["data"].get(u, {})]
            if act and len(act) < len(m["units"]):
                m["activeUnits"] = act
            else:
                m.pop("activeUnits", None)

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

    if LOG:
        data["updateLog"] = LOG  # 直近の取り込み内容（サイトの表示には使われない）
    after = json.dumps(data, ensure_ascii=False, sort_keys=True)
    if after != before:
        data["updatedAt"] = dt.datetime.now(JST).isoformat(timespec="seconds")
        DATA.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("data.json updated")
    else:
        print("no changes")


if __name__ == "__main__":
    main()
