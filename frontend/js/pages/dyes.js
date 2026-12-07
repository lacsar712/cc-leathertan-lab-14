/* 皮革鞣制台 · 染色加脂
 * lt14：正式鼓下拉只来自 /api/drums/formal-drums（铬鞣定档封存读集合）；
 * 本页不直连试酸候补坞、不预绑试酸槽。 */
(function () {
  const api = "/api/dyes";
  const title = "染色加脂";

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

  async function loadFormalDrums() {
    const data = await LT.get("/api/drums/formal-drums");
    const options = data.items || [];
    const codeEl = document.getElementById("dye-seal-code");
    if (codeEl && options.length) codeEl.textContent = options[0].seal_code || "";

    const list = document.getElementById("dye-formal-list");
    if (list) {
      list.innerHTML = options.map(function (o) {
        return '<div class="lt14-row"><h3>' + esc(o.drum_no) + " · " + esc(o.label || "") +
          ' <span class="seal-badge">' + esc(o.badge || "正式封存徽") + "</span></h3>" +
          '<div class="lt14-kv"><span class="muted">徽码：</span><span class="seal-code">' +
          esc(o.seal_code) + "</span></div>" +
          '<div class="lt14-kv"><span class="chip ok">染色加脂可绑</span></div></div>';
      }).join("") || '<p class="muted">暂无铬鞣正式定档鼓</p>';
    }

    const sel = document.getElementById("drum-options");
    if (sel) {
      const current = sel.value;
      sel.innerHTML = options.map(function (o) {
        return '<option value="' + esc(o.drum_no) + '">' + esc(o.drum_no) + " · " +
          esc(o.label || "") + "（" + esc(o.badge || "正式封存徽") + "）</option>";
      }).join("");
      if (current && options.some(function (o) { return o.drum_no === current; })) sel.value = current;
    }
  }

  function bind() {
    LT.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => LT.flash(e, true));
    const formalBtn = document.getElementById("btn-formal-refresh");
    if (formalBtn) formalBtn.onclick = () => loadFormalDrums().catch((e) => LT.flash(e, true));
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
        await loadFormalDrums();
      } catch (e) { LT.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
