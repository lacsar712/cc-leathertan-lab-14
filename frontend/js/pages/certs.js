/* 皮革鞣制台 · 出厂鞣制签
 * lt14：签发链联读 /api/certs/chain（只认铬鞣定档血缘）
 *       审计汇编 /api/gate/audit + 账实对账 /api/gate/reconcile。 */
(function () {
  const api = "/api/certs";
  const title = "出厂鞣制签";

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  async function refresh() {
    const rows = await LT.get(api);
    LT.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "cert_no", "drum_no", "grade", "status"]);
    const sum = await LT.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }

  async function loadChain() {
    const input = document.getElementById("chain-drum");
    const drumNo = (input && input.value.trim()) || "DRUM-07";
    const chain = await LT.get("/api/certs/chain?drum_no=" + encodeURIComponent(drumNo));
    const out = document.getElementById("cert-chain-out");
    if (!out) return;
    const ok = chain.chain_ok === true;
    out.className = ok ? "chain-ok" : "chain-bad";
    out.innerHTML =
      '<div class="seal-strip">' +
      '<span class="' + (ok ? "chain-ok" : "chain-bad") + '">' + (ok ? "✔ 签发链一致：只认铬鞣定档" : "✘ 签发链不一致") + "</span>" +
      '<span class="seal-badge">正式封存徽</span><span class="seal-code">' + esc(chain.seal_code || "—") + "</span></div>" +
      '<div class="lt14-grid">' +
      chainItem("定档鼓", chain.drum_no) +
      chainItem("铬鞣血缘", chain.bloodline) +
      chainItem("定档名目", chain.designation) +
      chainItem("出厂签号", chain.cert_no) +
      chainItem("签状态", chain.cert_status) +
      chainItem("鼓面状态", chain.drum_status) +
      "</div>" +
      '<p class="seal-note">' + esc(chain.note || "") + "</p>";
  }

  function chainItem(k, v) {
    return '<div class="lt14-row"><div class="muted" style="font-size:12px">' + esc(k) +
      '</div><b>' + esc(v == null ? "—" : v) + "</b></div>";
  }

  async function loadReconcile() {
    const report = await LT.get("/api/gate/reconcile");
    const box = document.getElementById("reconcile-box");
    if (!box) return;
    box.className = report.ok ? "chain-ok" : "chain-bad";
    box.innerHTML =
      '<div class="seal-strip"><b>' + (report.ok ? "账实对账全部通过 ok=true" : "对账存在异常 ok=false") + "</b>" +
      '<span class="muted">' + esc(report.generated_at || "") + "</span></div>" +
      (report.checks || []).map(function (c) {
        return '<div class="check-line"><span class="' + (c.ok ? "check-ok" : "check-bad") + '">' +
          (c.ok ? "OK" : "BAD") + "</span><span><b>" + esc(c.name) + "</b> <span class=\"muted\">" +
          esc(c.detail) + "</span></span></div>";
      }).join("");
  }

  async function loadAudit() {
    const compiled = await LT.get("/api/gate/audit?limit=80");
    const box = document.getElementById("audit-box");
    if (!box) return;
    const items = compiled.items || [];
    box.textContent = "审计汇编 total=" + compiled.total + " returned=" + compiled.returned +
      " by_table=" + JSON.stringify(compiled.by_table || {}) + "\n\n" +
      items.map(function (a) {
        return "[" + (a.created_at || "") + "] " + (a.table_name || "") + "#" + (a.row_id ?? "") +
          " " + (a.action || "") + " by=" + (a.actor || "") + " :: " + (a.detail || "");
      }).join("\n");
  }

  function bind() {
    LT.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => LT.flash(e, true));
    document.getElementById("btn-chain").onclick = () => loadChain().catch((e) => LT.flash(e, true));
    document.getElementById("btn-reconcile").onclick = () => loadReconcile().catch((e) => LT.flash(e, true));
    document.getElementById("btn-audit").onclick = () => loadAudit().catch((e) => LT.flash(e, true));
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await LT.post(api, body);
        LT.flash(title + "已写入", false);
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
        await loadChain();
        await loadReconcile();
      } catch (e) { LT.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
