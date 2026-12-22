// 🏆 差枚ランキング（みんレポから取り込んだデータで集計。スロット全機種の台を横断）
function rkGet() { try { return localStorage.getItem("exarena_ui_rk_mode") || "day"; } catch (e) { return "day"; } }
function setRank(mode) { try { localStorage.setItem("exarena_ui_rk_mode", mode); } catch (e) {} renderRanking(); }
function renderRanking() {
  const box = document.getElementById("ranking");
  if (!box) return;
  const slots = Object.keys(MACHINE_CAT).filter(k => MACHINE_CAT[k] === "slot");
  const ms = slots.map(k => ({ k, m: loadM(k) })).filter(x => (x.m.dates || []).length);
  if (!ms.length) { box.hidden = true; return; }
  const mode = rkGet();
  let latest = null;
  ms.forEach(({ m }) => { const d = sortD(m.dates).slice(-1)[0]; if (!latest || sortD([latest, d])[1] === d) latest = d; });
  const val = (m, u, d) => { const c = m.data?.[u]?.[d]; const v = typeof c === "object" ? c?.diff : c; return typeof v === "number" ? v : null; };
  const rows = [];
  ms.forEach(({ k, m }) => {
    const ds = sortD(m.dates);
    const act = m.activeUnits || m.units;
    m.units.forEach(u => {
      let v = null, sub = "";
      if (mode === "day") {
        v = val(m, u, latest);
        const c = m.data?.[u]?.[latest];
        if (c && typeof c === "object") sub = `${c.bonus || ""}・${c.synth || ""}`;
      } else {
        if (!act.includes(u)) return;
        const use = mode === "week" ? ds.slice(-7) : ds;
        const vs = use.map(d => val(m, u, d)).filter(x => x !== null);
        if (!vs.length) return;
        v = vs.reduce((a, b) => a + b, 0);
        const w = vs.filter(x => x > 0).length;
        sub = `${w}/${vs.length}日プラス`;
      }
      if (v !== null) rows.push({ k, name: shortName(m.name), u, v, sub, days: ds.length });
    });
  });
  rows.sort((a, b) => b.v - a.v);
  const top = rows.slice(0, 10), worst = rows.slice(-5).reverse();
  const lbl = { day: `前日 ${latest}`, week: "直近7日", all: "通算" };
  const item = (r, i, cls) => `<div class="rk-row ${cls}" onclick="swGo('${r.k}', ['${r.u}'])"><span class="rk-no">${i + 1}</span><span class="rk-m">${r.name}</span><b class="rk-u">${r.u}</b><span class="rk-v ${r.v >= 10000 ? "rainbow" : (r.v >= 0 ? "pos" : "neg")}">${fmt(r.v)}</span><span class="rk-sub">${r.sub}</span></div>`;
  box.innerHTML = `<div class="ranking-head fold-hd" onclick="toggleFold('ranking')"><span class="ranking-badge">🏆 差枚ランキング</span><span class="ranking-sub">スロット全機種の台を横断（みんレポのデータから集計・タップでその台へ）</span>${foldBtn("ranking")}</div>
    <div class="rk-tabs">${Object.entries(lbl).map(([k, t]) => `<button class="rk-tab ${k === mode ? "on" : ""}" onclick="setRank('${k}')">${t}</button>`).join("")}</div>
    <div class="rk-list">${top.map((r, i) => item(r, i, i < 3 ? "rk-top" + (i + 1) : "")).join("")}</div>
    <div class="rk-wlabel">ワースト5</div>
    <div class="rk-list">${worst.map((r, i) => item(r, rows.length - 1 - i, "rk-worst")).join("")}</div>
    ${mode !== "day" ? `<div class="rk-note">機種によってデータの日数が違います（沖ドキ・北斗は補充中、バジリスクIVは12/21から）。撤去された台は除いています。</div>` : ""}`;
  applyFold("ranking");
  box.hidden = false;
}
