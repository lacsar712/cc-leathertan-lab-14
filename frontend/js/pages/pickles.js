/* 皮革鞣制台 · 软化浸酸
 * lt14：试酸候补坞面（旁路队列 + 影子草稿 + 班长抬正沉档）。
 * 本页只读写 /api/trial-acid-dock/*；pickle_bath 正式台账仍走通用 /api/pickles。 */
(function () {
  const api = "/api/pickles";
  const title = "软化浸酸";
  let canWrite = false;

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  async function refresh() {
    const rows = await LT.get(api);
    LT.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "pickle_no", "ph", "status", "note"]);
    const sum = await LT.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }

  function stateChip(state) {
    const active = state === "排队中" || state === "已受理";
    return '<span class="chip ' + (active ? "warn" : "ok") + '">' + esc(state) + "</span>";
  }

  async function loadDockBoard() {
    const board = await LT.get("/api/trial-acid-dock/board");
    const seal = board.surface_seal || {};
    const badgeEl = document.getElementById("acid-dock-badge");
    if (badgeEl) badgeEl.textContent = seal.badge || "正式封存徽";
    const codeEl = document.getElementById("acid-dock-code");
    if (codeEl) codeEl.textContent = seal.seal_code || board.seal_code || "";

    const queues = board.queue || [];
    const shadows = board.shadows || [];
    const qById = {};
    queues.forEach(function (q) { qById[q.id] = q; });

    const qHtml = queues.map(function (q) {
      const active = q.state === "排队中" || q.state === "已受理";
      const archiveBtn = active && canWrite
        ? '<button type="button" class="btn-mini" data-archive-qid="' + q.id + '">班长抬正 · 沉档</button>'
        : (active ? '<span class="muted">只读账号不可抬正</span>' : "");
      return (
        '<div class="lt14-row">' +
        "<h3>队列 " + esc(q.qno) + " " + stateChip(q.state) + "</h3>" +
        '<div class="lt14-kv"><span class="muted">定档鼓：</span><b>' + esc(q.drum_no) + "</b>" +
        ' <span class="seal-code">徽码引用 ' + esc(q.seal_code_ref || "") + "</span></div>" +
        '<div class="lt14-kv"><span class="muted">工单：</span>' + esc(q.work_order || "—") +
        " · 工艺 " + esc(q.actor) + (q.session_id ? " · 会话 " + esc(q.session_id) : "") + "</div>" +
        '<div class="lt14-kv"><span class="muted">事由：</span>' + esc(q.reason || "") + "</div>" +
        '<div class="dock-actions">' + archiveBtn + "</div>" +
        "</div>"
      );
    }).join("") || '<p class="muted">候补坞暂无回改心愿（试酸台账零抬头）。</p>';

    const sHtml = shadows.map(function (s) {
      return (
        '<div class="lt14-row">' +
        "<h3>影子 " + esc(s.shadow_no) + ' <span class="lane-tag">' + esc(s.lane_tag || "试酸旁路意向") + "</span> " +
        stateChip(s.state) + "</h3>" +
        '<div class="lt14-kv"><span class="muted">配对队列：</span>' + esc(s.qno) +
        " → 教练槽 <b>" + esc(s.coach_slot) + "</b></div>" +
        '<div class="lt14-kv"><span class="muted">挂徽参考：</span><span class="seal-code">' +
        esc(s.seal_code_ref || "") + "</span>（治理徽，非对立正式徽）</div>" +
        '<div class="lt14-kv"><span class="muted">轨道：</span>' + esc(s.lineage || "试酸意向-旁路影子(只读)") + "</div>" +
        "</div>"
      );
    }).join("") || '<p class="muted">暂无影子草稿边。</p>';

    const box = document.getElementById("acid-dock-board");
    if (box) {
      box.innerHTML =
        '<div class="seal-strip"><span class="chip ok">在途 ' + (board.active_count || 0) + "</span>" +
        '<span class="chip ok">正式 pickle_bath 抬头=' + (board.zero_formal_headers ? "零" : "异常") + "</span></div>" +
        "<h3 style=\"font-size:14px;margin:10px 0 6px\">旁路队列（回改心愿）</h3>" +
        '<div class="lt14-grid">' + qHtml + "</div>" +
        "<h3 style=\"font-size:14px;margin:16px 0 6px\">影子草稿边（物化意图 · 沉后只读历史）</h3>" +
        '<div class="lt14-grid">' + sHtml + "</div>" +
        '<p class="seal-note">' + esc(board.read_boundary || "") + "</p>";
    }
  }

  function bindDockActions() {
    const box = document.getElementById("acid-dock-board");
    if (!box) return;
    box.addEventListener("click", async function (ev) {
      const btn = ev.target.closest ? ev.target.closest("[data-archive-qid]") : null;
      if (!btn) return;
      const qid = btn.getAttribute("data-archive-qid");
      btn.disabled = true;
      try {
        await LT.post("/api/trial-acid-dock/" + encodeURIComponent(qid) + "/archive", { decision: "沉档" });
        LT.flash("队列 " + qid + " 已抬正沉档，影子同步转入只读历史轨", false);
        await loadDockBoard();
      } catch (ex) {
        LT.flash(ex, true);
        btn.disabled = false;
      }
    });
    const refreshBtn = document.getElementById("btn-dock-board-refresh");
    if (refreshBtn) refreshBtn.onclick = () => loadDockBoard().catch((e) => LT.flash(e, true));
  }

  function bind() {
    LT.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => LT.flash(e, true));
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
    bindDockActions();
  }

  function start() {
    bind();
    setTimeout(async () => {
      try {
        await LT.boot(title);
        try {
          const me = await LT.get("/api/me");
          canWrite = !!(me && me.user && me.user.role === "dispatcher");
        } catch (_) { canWrite = false; }
        await refresh();
        await loadDockBoard();
      } catch (e) { LT.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
