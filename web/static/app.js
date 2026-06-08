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

loadMarkets().then(loadWatchlist);
