let markets = [];
let watchlist = [];

const kindSelect = document.getElementById("kind");
const marketSelect = document.getElementById("market");
const refMarketSelect = document.getElementById("ref-market");
const stockFields = document.getElementById("stock-fields");
const addForm = document.getElementById("add-form");
const watchlistEl = document.getElementById("watchlist");
const resultsEl = document.getElementById("results");
const fetchBtn = document.getElementById("fetch-advice");
const sessionSelect = document.getElementById("session");

function filterMarkets(kind) {
  return markets.filter((m) => m.kind === kind);
}

function filterIndexMarkets() {
  return markets.filter((m) => m.kind === "index");
}

function renderMarketOptions(select, list, selectedId) {
  select.innerHTML = "";
  list.forEach((m) => {
    const opt = document.createElement("option");
    opt.value = m.id;
    opt.textContent = `${m.label}（示例 ${m.symbol_hint}）`;
    opt.dataset.hint = m.symbol_hint;
    if (m.id === selectedId) opt.selected = true;
    select.appendChild(opt);
  });
}

function updateMarketSelects() {
  const kind = kindSelect.value;
  renderMarketOptions(marketSelect, filterMarkets(kind));
  renderMarketOptions(refMarketSelect, filterIndexMarkets());
  stockFields.style.display = kind === "stock" ? "block" : "none";

  const selected = marketSelect.selectedOptions[0];
  if (selected && !document.getElementById("symbol").value) {
    document.getElementById("symbol").placeholder = `如 ${selected.dataset.hint}`;
  }
}

async function loadMarkets() {
  const res = await fetch("/api/markets");
  const data = await res.json();
  markets = data.markets;
  updateMarketSelects();
}

async function loadWatchlist() {
  const res = await fetch("/api/watchlist");
  const data = await res.json();
  watchlist = data.items;
  renderWatchlist();
}

function renderWatchlist() {
  watchlistEl.innerHTML = "";
  if (!watchlist.length) {
    watchlistEl.innerHTML = "<li class='placeholder'>暂无标的</li>";
    return;
  }
  watchlist.forEach((item) => {
    const li = document.createElement("li");
    li.className = "watch-item";
    const costText =
      item.cost_price != null ? `成本 ${item.cost_price}` : "未填成本";
    const refText =
      item.ref_market_label && item.kind === "stock"
        ? ` · 参考 ${item.ref_market_label}`
        : "";
    li.innerHTML = `
      <div class="watch-item-main">
        <div class="watch-item-title">${item.display_name || item.symbol}</div>
        <div class="watch-item-meta">
          ${item.market_label} · ${item.symbol} · ${item.kind === "index" ? "指数" : costText}${refText}
        </div>
      </div>
      <button class="btn btn-danger" data-id="${item.id}">删除</button>
    `;
    li.querySelector("button").addEventListener("click", () => removeItem(item.id));
    watchlistEl.appendChild(li);
  });
}

async function removeItem(id) {
  await fetch(`/api/watchlist/${id}`, { method: "DELETE" });
  await loadWatchlist();
}

addForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const kind = kindSelect.value;
  const marketOpt = marketSelect.selectedOptions[0];
  const refOpt = refMarketSelect.selectedOptions[0];
  const payload = {
    kind,
    market_id: marketSelect.value,
    market_label: marketOpt.textContent.split("（")[0],
    symbol: document.getElementById("symbol").value.trim(),
    display_name:
      document.getElementById("display-name").value.trim() ||
      document.getElementById("symbol").value.trim(),
    cost_price: kind === "stock" ? parseOptionalFloat("cost-price") : null,
    shares: kind === "stock" ? parseOptionalInt("shares") : null,
    ref_market_id: kind === "stock" ? refMarketSelect.value : null,
    ref_market_label:
      kind === "stock" ? refOpt.textContent.split("（")[0] : null,
    ref_symbol:
      kind === "stock"
        ? markets.find((m) => m.id === refMarketSelect.value)?.symbol_hint
        : null,
  };

  await fetch("/api/watchlist", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  addForm.reset();
  updateMarketSelects();
  await loadWatchlist();
});

function parseOptionalFloat(id) {
  const v = document.getElementById(id).value;
  return v ? parseFloat(v) : null;
}

function parseOptionalInt(id) {
  const v = document.getElementById(id).value;
  return v ? parseInt(v, 10) : null;
}

fetchBtn.addEventListener("click", async () => {
  if (!watchlist.length) {
    alert("请先添加至少一个标的");
    return;
  }
  fetchBtn.disabled = true;
  resultsEl.innerHTML = "<div class='loading'>正在获取行情并调用 DeepSeek，请稍候…</div>";

  try {
    const res = await fetch("/api/advice", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session: sessionSelect.value }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "请求失败");
    renderResults(data.results);
  } catch (err) {
    resultsEl.innerHTML = `<p class="placeholder" style="color:#ef4444">${err.message}</p>`;
  } finally {
    fetchBtn.disabled = false;
  }
});

function renderResults(results) {
  resultsEl.innerHTML = "";
  results.forEach((r) => {
    const card = document.createElement("article");
    card.className = `result-card${r.error ? " error" : ""}`;
    const quoteText = r.quote
      ? `${r.quote.name} ${r.quote.price.toFixed(2)}（${r.quote.change_pct >= 0 ? "+" : ""}${r.quote.change_pct.toFixed(2)}%）`
      : "";
    card.innerHTML = `
      <div class="result-header">
        <div class="result-title">${r.title}</div>
        <div class="result-quote">${quoteText}</div>
      </div>
      <div class="result-action">建议：${r.action}</div>
      <ol class="result-reasons">
        ${r.reasons.map((reason) => `<li>${reason}</li>`).join("")}
      </ol>
    `;
    resultsEl.appendChild(card);
  });
}

kindSelect.addEventListener("change", updateMarketSelects);
marketSelect.addEventListener("change", () => {
  const selected = marketSelect.selectedOptions[0];
  if (selected) {
    document.getElementById("symbol").placeholder = `如 ${selected.dataset.hint}`;
  }
});

/* ================================================================
 * 历史分析记录弹窗
 * 功能：分页展示（每页100条）、模态弹窗、回到顶部
 * ================================================================ */

/** 历史弹窗相关 DOM 元素 */
const historyModal = document.getElementById("history-modal");
const openHistoryBtn = document.getElementById("open-history-btn");
const closeHistoryBtn = document.getElementById("close-history-btn");
const historyBody = document.getElementById("history-modal-body");
const historyPagination = document.getElementById("history-pagination");
const backToTopBtn = document.getElementById("back-to-top-btn");

/** 历史弹窗当前状态：{ page, totalPages } */
let historyState = { page: 1, pageSize: 100, totalPages: 1 };

/**
 * 打开历史分析记录弹窗，加载第一页数据。
 */
async function openHistoryModal() {
  historyModal.style.display = "flex";
  historyState.page = 1;
  await loadHistoryPage(historyState.page);
}

/**
 * 关闭历史分析记录弹窗。
 */
function closeHistoryModal() {
  historyModal.style.display = "none";
  backToTopBtn.style.display = "none";
}

/**
 * 加载指定页码的历史记录并渲染到弹窗中。
 * @param {number} page - 页码（从 1 开始）
 */
async function loadHistoryPage(page) {
  historyBody.innerHTML = '<p class="placeholder">加载中…</p>';
  historyPagination.innerHTML = "";

  try {
    const res = await fetch(
      `/api/advice/history?page=${page}&page_size=${historyState.pageSize}`
    );
    if (!res.ok) throw new Error("加载历史记录失败");
    const data = await res.json();

    historyState.page = data.page;
    historyState.totalPages = data.total_pages;

    renderHistoryItems(data.items);
    renderPagination(data.page, data.total_pages, data.total);
    // 滚动弹窗内容区域到顶部
    historyBody.scrollTop = 0;
  } catch (err) {
    historyBody.innerHTML = `<p class="placeholder" style="color:#ef4444">加载失败：${err.message}</p>`;
  }
}

/**
 * 渲染历史记录条目列表。
 * 每条记录显示时间、建议类型，以及各标的的完整分析报告
 *（标题、报价、建议操作、理由列表）。
 * @param {Array} items - 历史记录数组
 */
function renderHistoryItems(items) {
  if (!items.length) {
    historyBody.innerHTML = '<p class="placeholder">暂无历史分析记录</p>';
    return;
  }

  historyBody.innerHTML = "";
  items.forEach((entry) => {
    const div = document.createElement("div");
    div.className = "history-entry";

    // 格式化时间戳为可读格式
    const ts = entry.timestamp
      ? new Date(entry.timestamp).toLocaleString("zh-CN", {
          year: "numeric",
          month: "2-digit",
          day: "2-digit",
          hour: "2-digit",
          minute: "2-digit",
        })
      : "未知时间";

    const sessionLabel =
      entry.session === "morning" ? "☀️ 盘前建议" : "🌙 收盘建议";

    // 构建每个标的的完整报告 HTML
    const itemsHtml = (entry.results || [])
      .map((r) => {
        // 失败的情况
        if (r.error) {
          return `
            <div class="history-item-detail error">
              <div class="history-item-name">✗ ${escapeHtml(r.title)}</div>
              <div class="history-item-action failed">获取失败：${escapeHtml(r.error)}</div>
            </div>`;
        }

        // 报价信息
        let quoteHtml = "";
        if (r.quote && r.quote.name) {
          const pct = r.quote.change_pct != null ? r.quote.change_pct : 0;
          const sign = pct >= 0 ? "+" : "";
          quoteHtml = `
            <div class="history-item-quote">
              ${escapeHtml(r.quote.name)} ${r.quote.price != null ? r.quote.price.toFixed(2) : "-"}（${sign}${pct.toFixed(2)}%）
            </div>`;
        }

        // 理由列表
        const reasonsHtml = (r.reasons || [])
          .map((reason) => `<li>${escapeHtml(reason)}</li>`)
          .join("");

        return `
          <div class="history-item-detail">
            <div class="history-item-name">${escapeHtml(r.title)}</div>
            ${quoteHtml}
            <div class="history-item-action">建议：${escapeHtml(r.action)}</div>
            <ol class="history-item-reasons">${reasonsHtml}</ol>
          </div>`;
      })
      .join("");

    div.innerHTML = `
      <div class="history-entry-header">
        <span class="history-entry-time">${ts}</span>
        <span class="history-entry-session">${sessionLabel}</span>
      </div>
      <div class="history-entry-items">${itemsHtml}</div>
    `;
    historyBody.appendChild(div);
  });
}

/**
 * HTML 转义，防止 XSS。
 * @param {string} str - 待转义字符串
 * @returns {string} 转义后的安全字符串
 */
function escapeHtml(str) {
  const div = document.createElement("div");
  div.appendChild(document.createTextNode(str));
  return div.innerHTML;
}

/**
 * 渲染分页控件。
 * @param {number} page - 当前页码
 * @param {number} totalPages - 总页数
 * @param {number} total - 总记录数
 */
function renderPagination(page, totalPages, total) {
  historyPagination.innerHTML = "";

  // 总记录数提示
  const info = document.createElement("span");
  info.className = "page-info";
  info.textContent = `共 ${total} 条记录`;
  historyPagination.appendChild(info);

  // 上一页按钮
  const prevBtn = document.createElement("button");
  prevBtn.className = "btn-page";
  prevBtn.textContent = "‹ 上一页";
  prevBtn.disabled = page <= 1;
  prevBtn.addEventListener("click", () => loadHistoryPage(page - 1));
  historyPagination.appendChild(prevBtn);

  // 页码按钮（最多显示 7 个页码）
  const maxVisible = 7;
  let startPage = Math.max(1, page - Math.floor(maxVisible / 2));
  let endPage = Math.min(totalPages, startPage + maxVisible - 1);
  if (endPage - startPage < maxVisible - 1) {
    startPage = Math.max(1, endPage - maxVisible + 1);
  }

  if (startPage > 1) {
    const firstBtn = document.createElement("button");
    firstBtn.className = "btn-page";
    firstBtn.textContent = "1";
    firstBtn.addEventListener("click", () => loadHistoryPage(1));
    historyPagination.appendChild(firstBtn);
    if (startPage > 2) {
      const ellipsis = document.createElement("span");
      ellipsis.className = "page-info";
      ellipsis.textContent = "…";
      historyPagination.appendChild(ellipsis);
    }
  }

  for (let i = startPage; i <= endPage; i++) {
    const pageBtn = document.createElement("button");
    pageBtn.className = "btn-page";
    if (i === page) pageBtn.classList.add("active");
    pageBtn.textContent = String(i);
    pageBtn.addEventListener("click", () => loadHistoryPage(i));
    historyPagination.appendChild(pageBtn);
  }

  if (endPage < totalPages) {
    if (endPage < totalPages - 1) {
      const ellipsis = document.createElement("span");
      ellipsis.className = "page-info";
      ellipsis.textContent = "…";
      historyPagination.appendChild(ellipsis);
    }
    const lastBtn = document.createElement("button");
    lastBtn.className = "btn-page";
    lastBtn.textContent = String(totalPages);
    lastBtn.addEventListener("click", () => loadHistoryPage(totalPages));
    historyPagination.appendChild(lastBtn);
  }

  // 下一页按钮
  const nextBtn = document.createElement("button");
  nextBtn.className = "btn-page";
  nextBtn.textContent = "下一页 ›";
  nextBtn.disabled = page >= totalPages;
  nextBtn.addEventListener("click", () => loadHistoryPage(page + 1));
  historyPagination.appendChild(nextBtn);
}

/**
 * 监听弹窗内容区域的滚动，控制"回到顶部"按钮的显隐。
 * 当滚动超过一屏（clientHeight）时显示按钮。
 */
historyBody.addEventListener("scroll", () => {
  if (historyBody.scrollTop > historyBody.clientHeight) {
    backToTopBtn.style.display = "block";
  } else {
    backToTopBtn.style.display = "none";
  }
});

/**
 * 点击"回到顶部"按钮，将弹窗内容区域平滑滚动到顶部。
 */
backToTopBtn.addEventListener("click", () => {
  historyBody.scrollTo({ top: 0, behavior: "smooth" });
});

/** 打开弹窗按钮 */
openHistoryBtn.addEventListener("click", openHistoryModal);

/** 关闭弹窗按钮 */
closeHistoryBtn.addEventListener("click", closeHistoryModal);

/**
 * 点击弹窗遮罩层（弹窗内容外部）关闭弹窗。
 */
historyModal.addEventListener("click", (e) => {
  if (e.target === historyModal) {
    closeHistoryModal();
  }
});

/**
 * 按 Escape 键关闭弹窗。
 */
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && historyModal.style.display === "flex") {
    closeHistoryModal();
  }
});

/* ================================================================
 * End of 历史分析记录弹窗
 * ================================================================ */

loadMarkets().then(loadWatchlist);
