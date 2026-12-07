/* 皮革鞣制台 · 鞣制转鼓
 * lt14：转鼓核签榜（同挂正式封存徽）+ 拒码工单卡 + 回试酸旁路心愿入口。
 * 核签榜只调 /api/drums/seal-board；回改心愿只调 /api/trial-acid-dock/requests，
 * 两个读集合不在前端混读。 */
(function () {
  const api = "/api/drums";
  const title = "鞣制转鼓";

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  async function refresh() {
    const rows = await LT.get(api);
    LT.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "status", "note"]);
    const sum = await LT.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }

  async function loadSealBoard() {
    const board = await LT.get("/api/drums/seal-board");
    const seal = board.surface_seal || {};
    const badgeTop = document.getElementById("seal-badge-top");
    if (badgeTop) badgeTop.textContent = seal.badge || "正式封存徽";
    const codeTop = document.getElementById("seal-code-top");
    if (codeTop) codeTop.textContent = seal.seal_code || board.seal_code || "";

    const body = document.getElementById("seal-board-body");
    const rows = board.rows || [];
    if (body) {
      body.innerHTML = rows.map(function (r) {
        const sealed = r.locked === true;
        const reject = r.last_reject_code
          ? '<span class="reject-code" title="拒码写回工单卡">' + esc(r.last_reject_code) + "</span>"
          : "";
        const badge = sealed
          ? '<span class="seal-badge">' + esc(r.badge || "正式封存徽") + "</span>"
          : '<span class="chip warn">无正式封存徽</span>';
        return (
          '<div class="lt14-row">' +
          "<h3>" + esc(r.drum_no) + " " + esc(r.drum_label || "") + " " + badge + "</h3>" +
          '<div class="lt14-kv"><span class="muted">鼓面状态：</span><b>' + esc(r.status) + "</b></div>" +
          '<div class="lt14-kv"><span class="muted">铬鞣血缘：</span>' + esc(r.bloodline || "—") +
          ' · 徽码 <span class="seal-code">' + esc(r.seal_code || "—") + "</span></div>" +
          '<div class="lt14-kv"><span class="muted">出厂签：</span>' + esc(r.cert_no || "—") + " " + reject + "</div>" +
          (r.last_reject_reason ? '<div class="seal-note">拒码回卡：' + esc(r.last_reject_reason) + "</div>" : "") +
          "</div>"
        );
      }).join("") || '<p class="muted">暂无转鼓</p>';
    }

    const evBox = document.getElementById("card-event-list");
    if (evBox) {
      const events = board.card_events || [];
      evBox.innerHTML = events.slice(0, 20).map(function (e) {
        return "<li><span class=\"reject-code\">" + esc(e.reject_code || e.event_kind) + "</span> " +
          esc(e.event_kind) + " · " + esc(e.drum_no) + " · " + esc(e.message || "") +
          ' <span class="muted">' + esc(e.created_at || "") + "</span></li>";
      }).join("") || '<li class="muted">暂无拒码事件（定档锁未受攻击）</li>';
    }
  }

  function bindSeal() {
    const sealBtn = document.getElementById("btn-seal-refresh");
    if (sealBtn) sealBtn.onclick = function () {
      loadSealBoard().catch(function (e) { LT.flash(e, true); });
    };
    const wishForm = document.getElementById("wish-form");
    if (wishForm) {
      wishForm.onsubmit = async function (e) {
        e.preventDefault();
        try {
          const fd = new FormData(wishForm);
          const body = {};
          fd.forEach(function (v, k) { body[k] = v; });
          const data = await LT.post("/api/trial-acid-dock/requests", body);
          const q = (data.item && data.item.queue) || {};
          LT.flash("回改心愿已入试酸候补坞 " + (q.qno || "") + "（队列+影子双写，转鼓主档零改）", false);
          wishForm.reset();
          await loadSealBoard();
        } catch (ex) {
          // 409 LT14-GRAB-02 / 400 LT14-LOCK-01 等 coded 拒绝：错误文案已含拒码，
          // 同时刷新核签榜，让拒码卡片/事件流立即回显。
          LT.flash(ex, true);
          loadSealBoard().catch(function () {});
        }
      };
    }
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
    bindSeal();
  }

  function start() {
    bind();
    setTimeout(async () => {
      try {
        await LT.boot(title);
        await refresh();
        await loadSealBoard();
      } catch (e) { LT.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
