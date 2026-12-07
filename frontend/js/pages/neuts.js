/* 皮革鞣制台 · 中和复鞣
 * lt14：中和挂靠条只从 /api/neuts/dock 读“铬鞣正式定档”集合，
 * 下拉候选由挂靠条行填充；本页不直连试酸候补坞取候选（禁止混读/渗酸假绿）。 */
(function () {
  const api = "/api/neuts";
  const title = "中和复鞣";

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  async function refresh() {
    const rows = await LT.get(api);
    LT.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "status", "lineage", "seal_code", "note"]);
    const sum = await LT.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }

  async function loadDock() {
    const strip = await LT.get("/api/neuts/dock");
    const seal = strip.surface_seal || {};
    const badgeEl = document.getElementById("neut-seal-badge");
    if (badgeEl) badgeEl.textContent = seal.badge || "正式封存徽";
    const codeEl = document.getElementById("neut-seal-code");
    if (codeEl) codeEl.textContent = seal.seal_code || strip.seal_code || "";

    const rows = strip.rows || [];
    const box = document.getElementById("neut-dock");
    if (box) {
      box.innerHTML =
        '<div class="seal-strip"><span class="seal-badge">' + esc(seal.badge || "正式封存徽") + "</span>" +
        '<span class="seal-code">' + esc(seal.seal_code || strip.seal_code || "") + "</span>" +
        '<span class="chip ok">读集合：' + esc(strip.read_set || "铬鞣正式定档") + "</span></div>" +
        '<div class="lt14-grid">' + rows.map(function (r) {
          const seepage = r.acid_seepage === false
            ? '<span class="chip ok">无渗酸</span>'
            : '<span class="chip warn">渗酸风险</span>';
          return (
            '<div class="lt14-row">' +
            "<h3>" + esc(r.drum_no) + " · " + esc(r.drum_label || "") +
            ' <span class="seal-badge">' + esc(r.badge || "正式封存徽") + "</span></h3>" +
            '<div class="lt14-kv"><span class="muted">血缘：</span><b>' + esc(r.bloodline) + "</b></div>" +
            '<div class="lt14-kv"><span class="muted">徽码：</span><span class="seal-code">' + esc(r.seal_code) + "</span></div>" +
            '<div class="lt14-kv"><span class="muted">出厂签：</span>' + esc(r.cert_no || "—") +
            ' · 主档态 ' + esc(r.master_status || "") + " " + seepage + "</div>" +
            '<div class="lt14-kv"><span class="chip ok">可挂靠 bindable=' + String(r.bindable) + "</span></div>" +
            "</div>"
          );
        }).join("") + "</div>" +
        '<p class="seal-note">排除：' + esc((strip.excluded || []).join("、")) + "。" + esc(strip.anti_seepage || "") + "</p>";
    }

    // 写入表单的 drum_no 下拉只填正式定档行——与挂靠条同一读集合。
    const sel = document.getElementById("drum-options");
    if (sel) {
      const current = sel.value;
      sel.innerHTML = rows.map(function (r) {
        return '<option value="' + esc(r.drum_no) + '">' + esc(r.drum_no) + " · " +
          esc(r.drum_label || "") + "（" + esc(r.bloodline) + "）</option>";
      }).join("");
      if (current && rows.some(function (r) { return r.drum_no === current; })) sel.value = current;
    }
  }

  function bind() {
    LT.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => LT.flash(e, true));
    const dockBtn = document.getElementById("btn-dock-refresh");
    if (dockBtn) dockBtn.onclick = () => loadDock().catch((e) => LT.flash(e, true));
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        const data = await LT.post(api, body);
        const item = data.item || {};
        LT.flash(title + "已写入：血缘=" + (item.lineage || "（基线兼容）") + " 徽码=" + (item.seal_code || "—"), false);
        e.target.reset();
        await refresh();
      } catch (ex) { LT.flash(ex, true); }
    };
    document.getElementById("btn-cross").onclick = async () => {
      try {
        const ref = document.getElementById("cross-ref").value.trim();
        const out = await LT.get("/api/gate/snapshot?ref=" + encodeURIComponent(ref));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        LT.renderReadiness(document.getElementById("readiness-box"), out.readiness);
      } catch (ex) { LT.flash(ex, true); }
    };
  }

  function start() {
    bind();
    setTimeout(async () => {
      try {
        await LT.boot(title);
        await refresh();
        await loadDock();
      } catch (e) { LT.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
