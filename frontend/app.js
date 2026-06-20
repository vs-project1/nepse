// Global state
let stockCatalog = [];
let priceChartInstance = null;
let growthChartInstance = null;
let stratEquityChartInstance = null;
let activeSymbol = "NIFRA";
let wsClient = null;
let strategyStockLoaded = false; // Tracks whether signals have been loaded for strategy view

// Base API URL — always uses same host:port the page was served from
const API_BASE = window.location.protocol === 'file:'
    ? 'http://127.0.0.1:8000'
    : window.location.origin;


// 1. LRU Cache (max 10 items) for instant symbol switching revalidation
const lruCache = new Map();

function getFromLRU(symbol) {
    const key = symbol.toUpperCase().trim();
    if (lruCache.has(key)) {
        const entry = lruCache.get(key);
        lruCache.delete(key);
        lruCache.set(key, entry); // Move to MRU
        return entry;
    }
    return null;
}

function saveToLRU(symbol, data) {
    const key = symbol.toUpperCase().trim();
    if (lruCache.has(key)) {
        lruCache.delete(key);
    }
    lruCache.set(key, data);
    if (lruCache.size > 10) {
        const oldestKey = lruCache.keys().next().value;
        lruCache.delete(oldestKey);
    }
}

// 2. Debouncing utility
function debounce(func, delay) {
    let timeout;
    return function(...args) {
        clearTimeout(timeout);
        timeout = setTimeout(() => func.apply(this, args), delay);
    };
}

// On page load
document.addEventListener("DOMContentLoaded", () => {
    initApp();
});

// App initialization
async function initApp() {
    updateLiveTime();
    setInterval(updateLiveTime, 60000);
    
    // Load stock list for search autocomplete
    try {
        const res = await fetch(`${API_BASE}/api/stocks`);
        if (res.ok) {
            stockCatalog = await res.json();
            setupAutocomplete();
        }
    } catch (e) {
        console.error("Failed to load stock list:", e);
    }
    
    // Setup search input and buttons
    const searchInput = document.getElementById("symbol-search");
    const searchBtn = document.getElementById("search-btn");
    
    searchBtn.addEventListener("click", () => {
        const symbol = searchInput.value.toUpperCase().trim();
        if (symbol) loadStockData(symbol, true);
    });
    
    searchInput.addEventListener("keypress", (e) => {
        if (e.key === "Enter") {
            const symbol = searchInput.value.toUpperCase().trim();
            if (symbol) loadStockData(symbol, true);
        }
    });

    // Quick Select Buttons — update search bar and load data in place (no forced view switch)
    document.querySelectorAll(".quick-select-btn").forEach(btn => {
        btn.addEventListener("click", (e) => {
            const currentBtn = e.target.closest(".quick-select-btn");
            const symbol = currentBtn.getAttribute("data-symbol");
            if (!symbol) return; // Navigation buttons have no data-symbol
            const searchInput = document.getElementById("symbol-search");
            if (searchInput) searchInput.value = symbol;
            // Hide autocomplete if open
            const autocomplete = document.getElementById("autocomplete-list");
            if (autocomplete) autocomplete.classList.add("hidden");
            loadStockData(symbol, true);
        });
    });
    
    // Initial fetch (load default)
    loadStockData(activeSymbol, true);

    // Start real-time background websocket connection
    initWebSocket();
    
    // Initialize pairs trading console
    initPairsTrading();
    
    // Initialize strategies console
    initStrategies();

    // Initialize unified navigation
    initNavigation();

    // Simulation toggle
    const simToggle = document.getElementById("sim-toggle");
    const savedSimMode = localStorage.getItem("simMode") === "true";
    simToggle.checked = savedSimMode;
    if (savedSimMode) {
        clearInterval(refreshInterval);
        startSimPolling();
    }
    simToggle.addEventListener("change", () => {
        const on = simToggle.checked;
        localStorage.setItem("simMode", on);
        // Note: With WebSockets, the server can be told to send sim vs real data,
        // or we just re-fetch to get the simulated latest data and let the ws keep streaming.
        if (wsClient && wsClient.readyState === WebSocket.OPEN) {
            wsClient.send(JSON.stringify({action: "subscribe", symbol: activeSymbol}));
        }
    });
}

// Live clock update
function updateLiveTime() {
    const timeSpan = document.getElementById("live-time");
    if (timeSpan) {
        const now = new Date();
        timeSpan.textContent = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    }
}

// Autocomplete and Dropdown Menu logic
function setupAutocomplete() {
    const input = document.getElementById("symbol-search");
    const listContainer = document.getElementById("autocomplete-list");
    const dropdownToggle = document.getElementById("dropdown-toggle-btn");
    
    // Renders matching list items
    function renderMatches(matches) {
        listContainer.innerHTML = "";
        if (matches.length === 0) {
            listContainer.classList.add("hidden");
            return;
        }
        
        matches.forEach(match => {
            const item = document.createElement("div");
            item.className = "autocomplete-item";
            item.innerHTML = `
                <span class="autocomplete-symbol">${match.symbol}</span>
                <span class="autocomplete-name">${match.name}</span>
            `;
            item.addEventListener("click", () => {
                input.value = match.symbol;
                listContainer.classList.add("hidden");
                loadStockData(match.symbol, true);
            });
            listContainer.appendChild(item);
        });
        listContainer.classList.remove("hidden");
    }

    // Debounced suggestion filter (300ms)
    const debouncedFilter = debounce((query) => {
        if (!query) {
            renderMatches(stockCatalog.slice(0, 50));
            return;
        }
        
        const matches = stockCatalog.filter(stock => 
            stock.symbol.toUpperCase().startsWith(query) || 
            stock.name.toUpperCase().includes(query)
        ).slice(0, 50);
        
        renderMatches(matches);
    }, 300);

    // Show filtered results when user types (debounced)
    input.addEventListener("input", () => {
        const query = input.value.toUpperCase().trim();
        debouncedFilter(query);
    });
    
    // Click dropdown toggle button -> show full list (first 100 items scrollable)
    dropdownToggle.addEventListener("click", (e) => {
        e.stopPropagation();
        if (listContainer.classList.contains("hidden")) {
            renderMatches(stockCatalog.slice(0, 100));
            input.focus();
        } else {
            listContainer.classList.add("hidden");
        }
    });

    // Show list when input gets focus
    input.addEventListener("focus", () => {
        const query = input.value.toUpperCase().trim();
        if (!query) {
            renderMatches(stockCatalog.slice(0, 100));
        }
    });
    
    // Close dropdown on click outside
    document.addEventListener("click", (e) => {
        if (!input.contains(e.target) && !listContainer.contains(e.target) && !dropdownToggle.contains(e.target)) {
            listContainer.classList.add("hidden");
        }
    });
}

// Format Large Numbers
function formatNumber(num, isMoney = false) {
    if (num === null || num === undefined || isNaN(num)) return "--";
    
    if (Math.abs(num) < 1000 && !isMoney) {
        return num.toFixed(2);
    }
    
    const moneyPrefix = isMoney ? "NPR " : "";
    
    if (num >= 10000000) {
        return `${moneyPrefix}${(num / 10000000).toFixed(2)} Cr`;
    } else if (num >= 100000) {
        return `${moneyPrefix}${(num / 100000).toFixed(2)} Lakh`;
    }
    
    return moneyPrefix + num.toLocaleString(undefined, { maximumFractionDigits: 2 });
}

// Fetch stock data from local API (utilizing LRU revalidation)
async function loadStockData(symbol, showLoading = false) {
    symbol = symbol.toUpperCase().trim();
    activeSymbol = symbol; // Keep track of active symbol
    
    // 1. Try checking cache first for instant revalidation render
    const cachedData = getFromLRU(symbol);
    if (cachedData) {
        updateUI(cachedData);
        showLoading = false; // Bypass full screen overlay spinner
    }
    
    const loader = document.getElementById("loading-overlay");
    if (showLoading && loader) {
        loader.classList.remove("hidden");
    }
    
    try {
        const res = await fetch(`${API_BASE}/api/stock/${symbol}`);
        if (!res.ok) {
            updateStatusText(`Symbol '${symbol}' not found or server error`);
            return;
        }
        
        const data = await res.json();
        
        // Only update UI if user hasn't switched symbols while fetching
        if (activeSymbol === symbol) {
            // Only cache and render if we got real price data — don't overwrite
            // good cached data with a zero-price stale response.
            if (data.price) {
                saveToLRU(symbol, data);
                updateUI(data);
                
                // Subscribe to websocket stream for this symbol
                if (wsClient && wsClient.readyState === WebSocket.OPEN) {
                    wsClient.send(JSON.stringify({action: "subscribe", symbol: symbol}));
                }
            }
            updateStatusText(`Last Sync: ${new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`);
        }
        
    } catch (e) {
        console.error("Error loading stock data:", e);
        updateStatusText("Backend offline — start the server and refresh");
    } finally {
        if (showLoading && loader) {
            loader.classList.add("hidden");
        }
    }
}

// Real-time WebSocket connection
function initWebSocket() {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const host = window.location.port ? window.location.host : '127.0.0.1:8000';
    const wsUrl = `${protocol}//${host}/ws/stream`;
    
    wsClient = new WebSocket(wsUrl);
    
    wsClient.onopen = () => {
        console.log("[WebSocket] Connected");
        if (activeSymbol) {
            wsClient.send(JSON.stringify({action: "subscribe", symbol: activeSymbol}));
        }
    };
    
    wsClient.onmessage = (event) => {
        try {
            const msg = JSON.parse(event.data);
            if (msg.type === "TICK" && msg.symbol === activeSymbol) {
                const data = msg.data;
                document.getElementById("stock-price").textContent = formatNumber(data.price, true);
                const badge = document.getElementById("stock-change");
                const pct = data.change_pct || 0;
                badge.innerHTML = `${pct >= 0 ? '<i class="fa-solid fa-caret-up"></i>' : '<i class="fa-solid fa-caret-down"></i>'} ${Math.abs(pct).toFixed(2)}%`;
                badge.className = `change-badge ${pct >= 0 ? "up" : "down"}`;
                
                // Optional: update chart if applicable
                if (priceChartInstance) {
                    // Update chart efficiently
                    const ds = priceChartInstance.data.datasets[0];
                    // Example: append to latest or update the last point
                }
            }
        } catch (e) {
            console.error("WS Parse error", e);
        }
    };
    
    wsClient.onclose = () => {
        console.log("[WebSocket] Disconnected, retrying...");
        setTimeout(initWebSocket, 5000);
    };
}

function updateStatusText(text) {
    const textEl = document.getElementById("market-status-text");
    if (textEl) {
        textEl.innerHTML = `<span class="status-indicator online"></span> ${text}`;
    }
}

// Update DOM elements with data
function updateUI(data) {
    // Header Info
    document.getElementById("stock-name").textContent = data.name;
    document.getElementById("stock-symbol").textContent = data.symbol;
    document.getElementById("stock-sector").textContent = data.sector;
    
    // Price details
    document.getElementById("stock-price").textContent = formatNumber(data.price, true);
    
    const changeBadge = document.getElementById("stock-change");
    const changePct = data.change_pct ?? 0;
    changeBadge.innerHTML = `${changePct >= 0 ? '<i class="fa-solid fa-caret-up"></i>' : '<i class="fa-solid fa-caret-down"></i>'} ${Math.abs(changePct).toFixed(2)}%`;
    
    if (changePct >= 0) {
        changeBadge.className = "change-badge up";
    } else {
        changeBadge.className = "change-badge down";
    }
    
    // Update data source and confidence metadata badges
    const sourceBadge = document.getElementById("data-source-badge");
    const confidenceBadge = document.getElementById("data-confidence-badge");
    
    if (sourceBadge && confidenceBadge) {
        const src = data.source || "cache";
        sourceBadge.textContent = `Source: ${src}`;
        sourceBadge.className = `source-badge ${src}`;
        
        const conf = data.confidence !== undefined ? (data.confidence * 100).toFixed(0) : "90";
        confidenceBadge.textContent = `Confidence: ${conf}%`;
    }

    // Update Valuation Range Slider
    const rangeFloor = data.valuation_range ? data.valuation_range.floor : 0;
    const rangeCeiling = data.valuation_range ? data.valuation_range.ceiling : 0;
    const currentPrice = data.price || 0;
    
    const sliderFloorText = document.getElementById("slider-val-floor");
    const sliderCeilingText = document.getElementById("slider-val-ceiling");
    const sliderPriceText = document.getElementById("slider-val-price");
    const sliderPin = document.getElementById("val-price-pin");
    const sliderRange = document.getElementById("val-slider-range");
    const rangeStatus = document.getElementById("val-range-status");
    
    if (rangeFloor > 0 && rangeCeiling > 0 && !isNaN(rangeFloor) && !isNaN(rangeCeiling)) {
        // Handle Inverted Bounds (Ceiling < Floor) which is common in NEPSE
        const lowerBound = Math.min(rangeFloor, rangeCeiling);
        const upperBound = Math.max(rangeFloor, rangeCeiling);
        const isInverted = rangeCeiling < rangeFloor;
        
        sliderFloorText.textContent = `Floor: NPR ${rangeFloor.toFixed(2)}`;
        sliderCeilingText.textContent = `Ceiling: NPR ${rangeCeiling.toFixed(2)}`;
        sliderPriceText.textContent = `Price: NPR ${currentPrice.toFixed(2)}`;
        
        let percent = 50;
        if (upperBound > lowerBound) {
            percent = ((currentPrice - lowerBound) / (upperBound - lowerBound)) * 100;
        }
        percent = Math.max(0, Math.min(100, percent));
        
        sliderPin.style.left = `${percent}%`;
        sliderRange.style.left = `0%`;
        sliderRange.style.width = `100%`;
        
        if (isInverted) {
            sliderRange.style.background = "linear-gradient(90deg, rgba(239, 68, 68, 0.3), rgba(34, 197, 94, 0.3))"; // Red to Green since Ceiling is lower
        } else {
            sliderRange.style.background = "linear-gradient(90deg, rgba(34, 197, 94, 0.3), rgba(239, 68, 68, 0.3))";
        }
        
        if (currentPrice < lowerBound) {
            rangeStatus.textContent = "Deep Discount";
            rangeStatus.style.background = "var(--color-up-bg)";
            rangeStatus.style.color = "var(--color-up)";
        } else if (currentPrice > upperBound) {
            rangeStatus.textContent = "High Premium";
            rangeStatus.style.background = "var(--color-down-bg)";
            rangeStatus.style.color = "var(--color-down)";
        } else {
            const ratio = (currentPrice - lowerBound) / (upperBound - lowerBound);
            if (ratio < 0.33) {
                rangeStatus.textContent = "Undervalued";
                rangeStatus.style.background = "rgba(16, 185, 129, 0.1)";
                rangeStatus.style.color = "var(--color-up)";
            } else if (ratio > 0.67) {
                rangeStatus.textContent = "Overvalued";
                rangeStatus.style.background = "rgba(245, 158, 11, 0.1)";
                rangeStatus.style.color = "var(--accent)";
            } else {
                rangeStatus.textContent = "Fair Value";
                rangeStatus.style.background = "rgba(139, 92, 246, 0.1)";
                rangeStatus.style.color = "var(--accent-purple)";
            }
        }
    } else {
        sliderFloorText.textContent = "Floor: N/A";
        sliderCeilingText.textContent = "Ceiling: N/A";
        sliderPriceText.textContent = `Price: NPR ${currentPrice.toFixed(2)}`;
        sliderPin.style.left = "50%";
        sliderRange.style.width = "0%";
        rangeStatus.textContent = "No Value Bounds";
        rangeStatus.style.background = "rgba(255, 255, 255, 0.04)";
        rangeStatus.style.color = "var(--text-muted)";
    }
    
    // Card Metrics
    document.getElementById("val-pe").textContent = data.pe ? data.pe.toFixed(2) : "--";
    document.getElementById("val-pe-status").textContent = data.pe ? (data.pe < 15 ? "Undervalued P/E" : "Normal P/E") : "No P/E Data";
    
    document.getElementById("val-pb").textContent = data.pb ? data.pb.toFixed(2) : "--";
    document.getElementById("val-book-value").textContent = `BVPS: ${formatNumber(data.book_value, true)}`;
    
    document.getElementById("val-eps").textContent = formatNumber(data.eps, true);
    document.getElementById("val-shares-out").textContent = `Shares: ${formatNumber(data.shares_outstanding)}`;
    
    // Ranges Summary Grid
    document.getElementById("val-open").textContent = formatNumber(data.open, true);
    document.getElementById("val-high").textContent = formatNumber(data.high, true);
    document.getElementById("val-low").textContent = formatNumber(data.low, true);
    document.getElementById("val-close").textContent = formatNumber(data.close, true);
    
    // Profile
    const info = data.general_info;
    document.getElementById("val-ceo").textContent = info.ceo || "--";
    document.getElementById("val-location").textContent = info.location || "--";
    document.getElementById("val-contact").textContent = info.contact || "--";
    document.getElementById("val-email").textContent = info.email || "--";
    
    const webLink = document.getElementById("val-website");
    if (info.website) {
        webLink.href = info.website;
        webLink.classList.remove("hidden");
    } else {
        webLink.classList.add("hidden");
    }
    
    // Shareholding Breakdown
    const promoterPct = info.promoter_holding || 0;
    const publicPct = info.public_holding || 0;
    
    document.getElementById("val-promoter-lbl").textContent = `${promoterPct.toFixed(1)}%`;
    document.getElementById("val-public-lbl").textContent = `${publicPct.toFixed(1)}%`;
    
    document.getElementById("val-promoter-bar").style.width = `${promoterPct}%`;
    document.getElementById("val-public-bar").style.width = `${publicPct}%`;
    
    const totalShares = data.shares_outstanding || 0;
    const promoterQty = totalShares * (promoterPct / 100);
    const publicQty = totalShares * (publicPct / 100);
    
    document.getElementById("val-promoter-shares").textContent = formatNumber(promoterQty);
    document.getElementById("val-public-shares").textContent = formatNumber(publicQty);
    
    // ────────────────────────────────────────────────────────────
    // Financials View — populate all fields
    // ────────────────────────────────────────────────────────────

    // Stock context header in Financials
    const finSymbolBadge = document.getElementById("fin-symbol-badge");
    const finStockName   = document.getElementById("fin-stock-name");
    const finSectorBadge = document.getElementById("fin-sector-badge");
    const finPriceEl     = document.getElementById("fin-price");
    const finChangeBadge = document.getElementById("fin-change-badge");
    const fin52Low       = document.getElementById("fin-52w-low");
    const fin52High      = document.getElementById("fin-52w-high");
    const finBarFill     = document.getElementById("fin-range-bar-fill");
    const finVolumeEl    = document.getElementById("fin-volume");
    const finMktCapEl    = document.getElementById("fin-mktcap");
    const finPeEl        = document.getElementById("fin-pe");
    const finPeSubEl     = document.getElementById("fin-pe-sub");
    const finPbEl        = document.getElementById("fin-pb");
    const finPbSubEl     = document.getElementById("fin-pb-sub");

    if (finSymbolBadge) finSymbolBadge.textContent = data.symbol || "--";
    if (finStockName)   finStockName.textContent   = data.name   || "--";
    if (finSectorBadge) finSectorBadge.textContent = data.sector || "--";
    if (finPriceEl)     finPriceEl.textContent     = `NPR ${(data.price || 0).toFixed(2)}`;

    if (finChangeBadge) {
        const finChgPct = data.change_pct ?? 0;
        finChangeBadge.innerHTML = `${finChgPct >= 0 ? '<i class="fa-solid fa-caret-up"></i>' : '<i class="fa-solid fa-caret-down"></i>'} ${Math.abs(finChgPct).toFixed(2)}%`;
        finChangeBadge.className = `change-badge ${finChgPct >= 0 ? 'up' : 'down'}`;
    }

    const wkLow  = data["52_week_low"]  || 0;
    const wkHigh = data["52_week_high"] || 0;
    if (fin52Low)  fin52Low.textContent  = wkLow  ? `NPR ${wkLow.toFixed(0)}`  : "--";
    if (fin52High) fin52High.textContent = wkHigh ? `NPR ${wkHigh.toFixed(0)}` : "--";
    if (finBarFill && wkHigh > wkLow && wkLow > 0) {
        const pct = Math.max(0, Math.min(100, ((data.price - wkLow) / (wkHigh - wkLow)) * 100));
        finBarFill.style.left = `${pct}%`;
    }

    if (finVolumeEl)  finVolumeEl.textContent  = data.volume  ? formatNumber(data.volume)  : "--";
    const mktCap = (data.shares_outstanding || 0) * (data.price || 0);
    if (finMktCapEl)  finMktCapEl.textContent  = mktCap > 0 ? formatNumber(mktCap, true) : "--";

    if (finPeEl)    finPeEl.textContent    = data.pe   ? data.pe.toFixed(2)  : "--";
    if (finPeSubEl) finPeSubEl.textContent = data.pe   ? (data.pe < 20 ? "Reasonable P/E" : data.pe < 40 ? "Elevated P/E" : "High P/E") : "Price / Earnings";
    if (finPbEl)    finPbEl.textContent    = data.pb   ? data.pb.toFixed(2)  : "--";
    if (finPbSubEl) finPbSubEl.textContent = data.book_value ? `BVPS: NPR ${data.book_value.toFixed(2)}` : "Price / Book Value";

    // Dividend KPIs
    const finDivYield   = document.getElementById("fin-div-yield");
    const finPayoutRatio= document.getElementById("fin-payout-ratio");
    if (finDivYield)    finDivYield.textContent    = (data.dividend_yield !== undefined && data.dividend_yield !== null) ? data.dividend_yield.toFixed(2) : "--";
    if (finPayoutRatio) finPayoutRatio.textContent = (data.payout_ratio   !== undefined && data.payout_ratio   !== null) ? data.payout_ratio.toFixed(2)   : "--";

    // Render Financial History Tables
    const stmtTbody   = document.getElementById("financials-stmt-tbody");
    const ratiosTbody = document.getElementById("financials-ratios-tbody");
    
    if (stmtTbody && ratiosTbody) {
        stmtTbody.innerHTML   = "";
        ratiosTbody.innerHTML = "";
        
        const history = data.financial_history || [];
        if (history.length === 0) {
            stmtTbody.innerHTML   = `<tr><td colspan="7" style="text-align:center;color:var(--text-muted);padding:24px;">No quarterly financial history available</td></tr>`;
            ratiosTbody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--text-muted);padding:24px;">No financial ratios available</td></tr>`;
        } else {
            // Show most recent quarters first
            const reversedHistory = [...history].reverse();
            reversedHistory.forEach(item => {
                const fy    = item.fiscal_year || "--";
                const q     = (item.quarter !== null && item.quarter !== undefined) ? `Q${item.quarter}` : "--";
                const rev   = (item.revenue_ttm !== null && item.revenue_ttm !== undefined)     ? formatNumber(item.revenue_ttm)      : "--";
                const profit= (item.net_profit_ttm !== null && item.net_profit_ttm !== undefined)? formatNumber(item.net_profit_ttm)  : "--";
                const epsVal= (item.eps_ttm !== null && item.eps_ttm !== undefined)              ? item.eps_ttm.toFixed(2)            : "--";
                const bvpsVal=(item.bvps  !== null && item.bvps  !== undefined)                 ? item.bvps.toFixed(2)               : "--";
                // YoY growth fields
                const revYoY = (item.revenuettm_yoy_growth !== null && item.revenuettm_yoy_growth !== undefined)
                    ? `<span class="fin-yoy ${item.revenuettm_yoy_growth >= 0 ? 'fin-yoy-up' : 'fin-yoy-down'}">${item.revenuettm_yoy_growth >= 0 ? '+' : ''}${(item.revenuettm_yoy_growth * 100).toFixed(1)}%</span>` : "--";
                const profYoY = (item.netprofitqtrly_yoy_growth !== null && item.netprofitqtrly_yoy_growth !== undefined)
                    ? `<span class="fin-yoy ${item.netprofitqtrly_yoy_growth >= 0 ? 'fin-yoy-up' : 'fin-yoy-down'}">${item.netprofitqtrly_yoy_growth >= 0 ? '+' : ''}${(item.netprofitqtrly_yoy_growth * 100).toFixed(1)}%</span>` : "--";

                const trStmt = document.createElement("tr");
                trStmt.innerHTML = `
                    <td>${fy}</td>
                    <td>${q}</td>
                    <td>NPR ${rev}</td>
                    <td>${revYoY}</td>
                    <td>NPR ${profit}</td>
                    <td>NPR ${epsVal}</td>
                    <td>NPR ${bvpsVal}</td>
                `;
                stmtTbody.appendChild(trStmt);
                
                const roeVal    = (item.roe_ttm !== null && item.roe_ttm !== undefined)             ? `${(item.roe_ttm * 100).toFixed(2)}%`      : "--";
                const roaVal    = (item.roa_ttm !== null && item.roa_ttm !== undefined)             ? `${(item.roa_ttm * 100).toFixed(2)}%`      : "--";
                const marginVal = (item.net_margin_ttm !== null && item.net_margin_ttm !== undefined)? `${(item.net_margin_ttm * 100).toFixed(2)}%` : "--";
                const turnoverVal=(item.asset_turnover_ttm !== null && item.asset_turnover_ttm !== undefined)? item.asset_turnover_ttm.toFixed(2)  : "--";
                
                const trRatio = document.createElement("tr");
                trRatio.innerHTML = `
                    <td>${fy}</td>
                    <td>${q}</td>
                    <td>${roeVal}</td>
                    <td>${roaVal}</td>
                    <td>${marginVal}</td>
                    <td>${turnoverVal}</td>
                    <td>${profYoY}</td>
                `;
                ratiosTbody.appendChild(trRatio);
            });
        }
    }
    
    // Synchronize Quick Select State
    document.querySelectorAll(".quick-select-btn").forEach(btn => {
        if (btn.getAttribute("data-symbol") === data.symbol) {
            btn.classList.add("active");
        } else {
            btn.classList.remove("active");
        }
    });
    
    // Update visual charts & quant indicators from history
    loadStockHistoryAndSignals(data.symbol, data.price);
    
    // Draw the quarterly growth chart
    renderGrowthChart(data);
    
    // Update strategy signals consensus comparison
    loadStrategySignals(data.symbol);
}

// Fetch historical price series and calculate indicators
async function loadStockHistoryAndSignals(symbol, currentPrice) {
    try {
        const res = await fetch(`${API_BASE}/api/stock/${symbol}/history`);
        if (!res.ok) return;
        const histData = await res.json();
        
        // Update Technical signals UI
        updateSignalsUI(histData.signals, currentPrice);
        
        // Render daily price chart with Bollinger Bands & SMAs
        renderDailyPriceChart(histData);
        
        // Check data quality and show warning if needed
        checkDataQuality(histData);
        
        // Advance how-to guide to step 2
        updateHowToStep(2);
    } catch (e) {
        console.error("Failed to load historical quant details:", e);
    }
}

// Populate Technical Signals Widget
function updateSignalsUI(signals, currentPrice) {
    // RSI
    document.getElementById("signal-rsi-val").textContent = signals.rsi.toFixed(2);
    const rsiBadge = document.getElementById("signal-rsi-badge");
    rsiBadge.textContent = signals.rsi_signal;
    rsiBadge.className = `signal-badge ${signals.rsi_signal.toLowerCase()}`;
    
    // SMA Trend (using score text)
    const smaValText = document.getElementById("signal-sma-val");
    const smaBadge = document.getElementById("signal-sma-badge");
    
    let trendDesc = "Mixed";
    let trendClass = "neutral";
    if (signals.trend_score > 1) {
        trendDesc = "Bullish";
        trendClass = "bullish";
    } else if (signals.trend_score < -1) {
        trendDesc = "Bearish";
        trendClass = "bearish";
    }
    
    smaValText.textContent = `Score: ${signals.trend_score.toFixed(1)}`;
    smaBadge.textContent = trendDesc;
    smaBadge.className = `signal-badge ${trendClass}`;
    
    // Bollinger Bands
    const bbValText = document.getElementById("signal-bb-val");
    const bbBadge = document.getElementById("signal-bb-badge");
    
    const upper = signals.bb_upper || currentPrice;
    const lower = signals.bb_lower || currentPrice;
    bbValText.textContent = `${lower.toFixed(0)} - ${upper.toFixed(0)}`;
    
    if (currentPrice >= upper) {
        bbBadge.textContent = "Upper Breach";
        bbBadge.className = "signal-badge bearish";
    } else if (currentPrice <= lower) {
        bbBadge.textContent = "Lower Breach";
        bbBadge.className = "signal-badge bullish";
    } else {
        bbBadge.textContent = "Inside";
        bbBadge.className = "signal-badge neutral";
    }
    
    // Volatility (ATR)
    const atrValText = document.getElementById("signal-atr-val");
    const atrBadge = document.getElementById("signal-atr-badge");
    
    const atr = signals.atr || 0.0;
    atrValText.textContent = `NPR ${atr.toFixed(2)}`;
    
    const volRatio = currentPrice > 0 ? (atr / currentPrice) : 0;
    if (volRatio >= 0.04) {
        atrBadge.textContent = "High Vol";
        atrBadge.className = "signal-badge bearish"; // high risk is flagged amber/red
    } else {
        atrBadge.textContent = "Normal Vol";
        atrBadge.className = "signal-badge neutral";
    }
    
    // Volume Confirmation
    const volValText = document.getElementById("signal-vol-val");
    const volBadge = document.getElementById("signal-vol-badge");
    
    volValText.textContent = `Avg: ${formatNumber(signals.avg_vol_30)}`;
    if (signals.volume_confirmed) {
        volBadge.textContent = "Confirmed";
        volBadge.className = "signal-badge bullish";
    } else {
        volBadge.textContent = "Low Vol";
        volBadge.className = "signal-badge neutral";
    }
    
    // Overall Rating
    const ratingBox = document.getElementById("signal-overall-rating");
    ratingBox.textContent = `${signals.overall_rating} (${signals.overall_score_pct}%)`;
    ratingBox.style.background = signals.rating_color;
    ratingBox.style.color = "#000";
}

// Render Daily Price chart with SMA 50, 200 and shaded Bollinger Bands
function renderDailyPriceChart(histData) {
    const dates = histData.dates || [];
    const prices = histData.prices || [];
    const sma50 = histData.sma50 || [];
    const sma200 = histData.sma200 || [];
    const bbUpper = histData.bb_upper || [];
    const bbLower = histData.bb_lower || [];
    
    const sliceCount = 120; // Show last 120 trading days
    const labels = dates.slice(-sliceCount);
    const priceValues = prices.slice(-sliceCount);
    const sma50Values = sma50.slice(-sliceCount);
    const sma200Values = sma200.slice(-sliceCount);
    const bbUpperValues = bbUpper.slice(-sliceCount);
    const bbLowerValues = bbLower.slice(-sliceCount);
    
    if (priceChartInstance) {
        priceChartInstance.data.labels = labels;
        priceChartInstance.data.datasets[0].data = priceValues;
        priceChartInstance.data.datasets[1].data = sma50Values;
        priceChartInstance.data.datasets[2].data = sma200Values;
        priceChartInstance.data.datasets[3].data = bbUpperValues;
        priceChartInstance.data.datasets[4].data = bbLowerValues;
        priceChartInstance.update('none'); // Update without animation for smoother streaming
        return;
    }
    
    const ctxPrice = document.getElementById("priceRangeChart").getContext("2d");
    
    priceChartInstance = new Chart(ctxPrice, {
        type: 'line',
        data: {
            labels: labels,
            datasets: [
                {
                    label: 'Price',
                    data: priceValues,
                    borderColor: '#f59e0b',
                    backgroundColor: 'transparent',
                    borderWidth: 2.5,
                    pointRadius: 0,
                    tension: 0.1,
                    order: 1
                },
                {
                    label: 'SMA 50 (Med)',
                    data: sma50Values,
                    borderColor: '#3b82f6',
                    backgroundColor: 'transparent',
                    borderWidth: 1.5,
                    pointRadius: 0,
                    tension: 0.1,
                    order: 2
                },
                {
                    label: 'SMA 200 (Long)',
                    data: sma200Values,
                    borderColor: '#ec4899',
                    backgroundColor: 'transparent',
                    borderWidth: 1.8,
                    pointRadius: 0,
                    tension: 0.1,
                    order: 3
                },
                {
                    label: 'BB Upper',
                    data: bbUpperValues,
                    borderColor: 'rgba(139, 92, 246, 0.15)',
                    backgroundColor: 'transparent',
                    borderWidth: 1,
                    pointRadius: 0,
                    tension: 0.1,
                    order: 4
                },
                {
                    label: 'BB Lower',
                    data: bbLowerValues,
                    borderColor: 'rgba(139, 92, 246, 0.15)',
                    backgroundColor: 'rgba(139, 92, 246, 0.02)',
                    borderWidth: 1,
                    pointRadius: 0,
                    tension: 0.1,
                    fill: '-1', // Fill to BB Upper (previous dataset)
                    order: 5
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: {
                mode: 'index',
                intersect: false
            },
            plugins: {
                legend: {
                    labels: { color: '#94a3b8', font: { family: 'Fira Code', size: 10 } }
                }
            },
            scales: {
                x: {
                    grid: { color: 'rgba(255,255,255,0.02)' },
                    ticks: { color: '#94a3b8', font: { family: 'Fira Code', size: 9 } }
                },
                y: {
                    grid: { color: 'rgba(255,255,255,0.04)' },
                    ticks: { color: '#94a3b8', font: { family: 'Fira Code', size: 9 } }
                }
            }
        }
    });
}

// Render Net Profit quarterly growth chart (Bar chart)
function renderGrowthChart(data) {
    const qData = data.quarterly_growth || [];
    const growthRecords = qData.filter(r => r.particulars === "netprofitqtrly_yoy_growth").sort((a,b) => new Date(a.financial_date) - new Date(b.financial_date));
    const growthLabels = growthRecords.map(r => `FY ${r.fiscal_year} Q${r.quarter}`);
    const growthValues = growthRecords.map(r => r.value * 100);
    
    if (growthChartInstance) {
        growthChartInstance.destroy();
    }
    
    const ctxGrowth = document.getElementById("growthChart").getContext("2d");
    
    growthChartInstance = new Chart(ctxGrowth, {
        type: 'bar',
        data: {
            labels: growthLabels,
            datasets: [{
                label: 'YoY Growth %',
                data: growthValues,
                backgroundColor: growthValues.map(val => val >= 0 ? 'rgba(16, 185, 129, 0.3)' : 'rgba(244, 63, 94, 0.3)'),
                borderColor: growthValues.map(val => val >= 0 ? '#10b981' : '#f43f5e'),
                borderWidth: 1.5,
                borderRadius: 4
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { display: false }
            },
            scales: {
                x: {
                    grid: { color: 'rgba(255,255,255,0.02)' },
                    ticks: { color: '#94a3b8', font: { family: 'Fira Code', size: 9 } }
                },
                y: {
                    grid: { color: 'rgba(255,255,255,0.04)' },
                    ticks: { 
                        color: '#94a3b8', 
                        font: { family: 'Fira Code', size: 9 },
                        callback: function(value) { return value.toFixed(1) + '%'; }
                    }
                }
            }
        }
    });
}

// Global chart instances for pairs arb
let pairSpreadChartInstance = null;
let pairEquityChartInstance = null;

// Initialize Stat Arb Event Handlers (called at end of initApp)
function initPairsTrading() {
    // Scan button handler
    const scanBtn = document.getElementById("scan-pairs-btn");
    if (scanBtn) {
        scanBtn.addEventListener("click", runSectorScan);
    }
    
    // Analyze button handler
    const analyzeBtn = document.getElementById("analyze-pair-btn");
    if (analyzeBtn) {
        analyzeBtn.addEventListener("click", () => {
            const s1 = document.getElementById("pair-symbol-1").value.toUpperCase().trim();
            const s2 = document.getElementById("pair-symbol-2").value.toUpperCase().trim();
            if (s1 && s2) {
                loadPairAnalysis(s1, s2);
            } else {
                alert("Please enter both asset symbols (e.g. NIFRA and AHPC).");
            }
        });
    }
}

async function runSectorScan() {
    const sector = document.getElementById("sector-select").value;
    const scanBtn = document.getElementById("scan-pairs-btn");
    const icon = scanBtn.querySelector("i");
    
    // Spin icon
    icon.className = "fa-solid fa-circle-notch fa-spin";
    scanBtn.disabled = true;
    
    try {
        const res = await fetch(`${API_BASE}/api/pairs/scan?sector=${encodeURIComponent(sector)}`);
        if (!res.ok) throw new Error("Failed to scan sector pairs.");
        const pairs = await res.json();
        
        const tbody = document.getElementById("pairs-scanner-tbody");
        tbody.innerHTML = "";
        
        if (pairs.length === 0) {
            tbody.innerHTML = `<tr><td colspan="5" style="padding: 20px; text-align: center; color: var(--text-muted);">No pairs met the required cointegration threshold (ADF t-stat &le; -3.3) over the 2-year lookback in this sector.</td></tr>`;
            return;
        }
        
        pairs.forEach(p => {
            const tr = document.createElement("tr");
            const cointText = p.is_cointegrated ? `<span style="color: var(--color-up); font-weight: 700;">Coint</span>` : `<span style="color: var(--text-muted);">No</span>`;
            
            tr.innerHTML = `
                <td style="padding: 10px 5px; font-weight: 700; font-family: var(--font-mono);">${p.symbol1}-${p.symbol2}</td>
                <td style="padding: 10px 5px; font-family: var(--font-mono);">${p.correlation.toFixed(2)}</td>
                <td style="padding: 10px 5px; font-family: var(--font-mono);">${p.adf_tstat.toFixed(1)} ${cointText}</td>
                <td style="padding: 10px 5px; font-family: var(--font-mono);">${p.half_life_days}</td>
                <td style="padding: 10px 5px; font-family: var(--font-mono); font-weight: 600; color: ${p.total_return >= 0 ? 'var(--color-up)' : 'var(--color-down)'};">${p.total_return > 0 ? '+' : ''}${p.total_return.toFixed(1)}%</td>
            `;
            
            tr.addEventListener("click", () => {
                document.querySelectorAll("#pairs-scanner-tbody tr").forEach(row => row.classList.remove("active-pair"));
                tr.classList.add("active-pair");
                
                document.getElementById("pair-symbol-1").value = p.symbol1;
                document.getElementById("pair-symbol-2").value = p.symbol2;
                loadPairAnalysis(p.symbol1, p.symbol2);
            });
            tbody.appendChild(tr);
        });
    } catch (e) {
        console.error("Sector scan failed:", e);
        alert("Sector scan failed. Make sure symbols are cached.");
    } finally {
        icon.className = "fa-solid fa-circle-notch";
        scanBtn.disabled = false;
    }
}

async function loadPairAnalysis(s1, s2) {
    s1 = s1.toUpperCase().trim();
    s2 = s2.toUpperCase().trim();
    
    try {
        const res = await fetch(`${API_BASE}/api/pairs/analyze?symbol1=${s1}&symbol2=${s2}`);
        if (!res.ok) throw new Error("Pair analysis failed.");
        const data = await res.json();
        
        // Update stats
        document.getElementById("pair-stat-badge").textContent = `Beta: ${data.betas[data.betas.length - 1].toFixed(3)}`;
        document.getElementById("pair-stat-corr").textContent = data.correlation.toFixed(2);
        document.getElementById("pair-stat-adf").textContent = `${data.adf_tstat.toFixed(2)} (${data.is_cointegrated ? 'Coint' : 'No Coint'})`;
        document.getElementById("pair-stat-halflife").textContent = data.half_life_days + " days";
        
        // Update Backtest KPIs
        const bt = data.backtest;
        document.getElementById("pair-trades-badge").textContent = `Trades: ${bt.trade_count}`;
        
        const retEl = document.getElementById("pair-bt-return");
        retEl.textContent = `${bt.total_return >= 0 ? '+' : ''}${bt.total_return.toFixed(1)}%`;
        retEl.style.color = bt.total_return >= 0 ? 'var(--color-up)' : 'var(--color-down)';
        
        document.getElementById("pair-bt-sharpe").textContent = bt.sharpe_ratio.toFixed(2);
        document.getElementById("pair-bt-drawdown").textContent = `${bt.max_drawdown.toFixed(1)}%`;
        document.getElementById("pair-bt-winrate").textContent = `${bt.win_rate.toFixed(1)}%`;
        
        // Render charts
        renderPairSpreadChart(data);
        renderPairEquityChart(data.dates, bt.equity_curve);
        
    } catch (e) {
        console.error("Pair analysis failed:", e);
        alert("Failed to analyze pair. Make sure price histories are cached.");
    }
}

function renderPairSpreadChart(data) {
    const dates = data.dates;
    const zscores = data.zscores;
    const sliceCount = 120;
    
    const labels = dates.slice(-sliceCount);
    const zValues = zscores.slice(-sliceCount);
    
    // Constant bands
    const upperLimit = Array(labels.length).fill(2.0);
    const lowerLimit = Array(labels.length).fill(-2.0);
    const upperExit = Array(labels.length).fill(0.5);
    const lowerExit = Array(labels.length).fill(-0.5);
    const zeroLine = Array(labels.length).fill(0.0);
    
    if (pairSpreadChartInstance) {
        pairSpreadChartInstance.destroy();
    }
    
    const ctx = document.getElementById("pairSpreadChart").getContext("2d");
    pairSpreadChartInstance = new Chart(ctx, {
        type: 'line',
        data: {
            labels: labels,
            datasets: [
                {
                    label: 'Spread Z-Score',
                    data: zValues,
                    borderColor: '#8b5cf6',
                    backgroundColor: 'transparent',
                    borderWidth: 2,
                    pointRadius: 0,
                    tension: 0.1
                },
                {
                    label: 'Short Entry (+2.0)',
                    data: upperLimit,
                    borderColor: '#f43f5e',
                    borderDash: [4, 4],
                    backgroundColor: 'transparent',
                    borderWidth: 1,
                    pointRadius: 0
                },
                {
                    label: 'Long Entry (-2.0)',
                    data: lowerLimit,
                    borderColor: '#10b981',
                    borderDash: [4, 4],
                    backgroundColor: 'transparent',
                    borderWidth: 1,
                    pointRadius: 0
                },
                {
                    label: 'Exits (±0.5)',
                    data: upperExit,
                    borderColor: 'rgba(255, 255, 255, 0.15)',
                    borderDash: [6, 6],
                    backgroundColor: 'transparent',
                    borderWidth: 1,
                    pointRadius: 0
                },
                {
                    label: 'Exit Bound',
                    data: lowerExit,
                    borderColor: 'rgba(255, 255, 255, 0.15)',
                    borderDash: [6, 6],
                    backgroundColor: 'transparent',
                    borderWidth: 1,
                    pointRadius: 0
                },
                {
                    label: 'Mean (0.0)',
                    data: zeroLine,
                    borderColor: 'rgba(255, 255, 255, 0.2)',
                    backgroundColor: 'transparent',
                    borderWidth: 1,
                    pointRadius: 0
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: {
                    labels: { color: '#94a3b8', font: { family: 'Fira Code', size: 9 } }
                }
            },
            scales: {
                x: {
                    grid: { color: 'rgba(255,255,255,0.02)' },
                    ticks: { color: '#94a3b8', font: { family: 'Fira Code', size: 9 } }
                },
                y: {
                    grid: { color: 'rgba(255,255,255,0.04)' },
                    ticks: { color: '#94a3b8', font: { family: 'Fira Code', size: 9 } }
                }
            }
        }
    });
}

function renderPairEquityChart(dates, equityCurve) {
    const sliceCount = 120;
    const labels = dates.slice(-sliceCount);
    const eqValues = equityCurve.slice(-sliceCount);
    
    if (pairEquityChartInstance) {
        pairEquityChartInstance.destroy();
    }
    
    const finalEq = eqValues[eqValues.length - 1];
    const isProfitable = finalEq >= 100.0;
    
    const ctx = document.getElementById("pairEquityChart").getContext("2d");
    pairEquityChartInstance = new Chart(ctx, {
        type: 'line',
        data: {
            labels: labels,
            datasets: [{
                label: 'Account Balance',
                data: eqValues,
                borderColor: isProfitable ? '#10b981' : '#f43f5e',
                backgroundColor: isProfitable ? 'rgba(16, 185, 129, 0.02)' : 'rgba(244, 63, 94, 0.02)',
                borderWidth: 2.5,
                fill: true,
                pointRadius: 0,
                tension: 0.1
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { display: false }
            },
            scales: {
                x: {
                    grid: { color: 'rgba(255,255,255,0.02)' },
                    ticks: { color: '#94a3b8', font: { family: 'Fira Code', size: 9 } }
                },
                y: {
                    grid: { color: 'rgba(255,255,255,0.04)' },
                    ticks: { 
                        color: '#94a3b8', 
                        font: { family: 'Fira Code', size: 9 },
                        callback: function(value) { return value.toFixed(1) + '%'; }
                    }
                }
            }
        }
    });
}

// ==========================
// Strategy Dashboard Logic
// ==========================

function initStrategies() {
    // Advance how-to step when strategy is changed
    const stratSelectEl = document.getElementById("strat-backtest-select");
    if (stratSelectEl) {
        stratSelectEl.addEventListener("change", () => {
            if (strategyStockLoaded) updateHowToStep(3);
        });
    }
    
    // Comparison grid row click handlers -> updates backtester select & runs backtest
    document.querySelectorAll(".strat-row").forEach(row => {
        row.addEventListener("click", () => {
            document.querySelectorAll(".strat-row").forEach(r => r.classList.remove("active-strat"));
            row.classList.add("active-strat");
            
            const stratCode = row.getAttribute("data-strat");
            const selectEl = document.getElementById("strat-backtest-select");
            if (selectEl) {
                selectEl.value = stratCode;
                runStrategyBacktest(activeSymbol, stratCode);
            }
        });
    });
    
    // Run backtest button handler
    const runBtn = document.getElementById("run-strat-backtest-btn");
    if (runBtn) {
        runBtn.addEventListener("click", () => {
            const selectEl = document.getElementById("strat-backtest-select");
            if (selectEl) {
                runStrategyBacktest(activeSymbol, selectEl.value);
            }
        });
    }
}

function applySignalClass(cardId, signal) {
    const card = document.getElementById(cardId);
    if (!card) return;
    card.classList.remove("signal-card--buy", "signal-card--sell", "signal-card--neutral");
    if (signal === "BUY") card.classList.add("signal-card--buy");
    else if (signal === "SELL") card.classList.add("signal-card--sell");
    else card.classList.add("signal-card--neutral");
}

async function loadStrategySignals(symbol) {
    try {
        const res = await fetch(`${API_BASE}/api/strategies/signal?symbol=${symbol}`);
        if (!res.ok) throw new Error("Failed to load strategy signals.");
        const data = await res.json();
        
        // Mark stock as loaded and update guidance state
        strategyStockLoaded = true;
        hideStrategyEmptyState();
        updateHowToStep(3);
        
        // Update Overall Consensus UI elements
        const consensusRating = document.getElementById("strat-consensus-rating");
        const agreementVal = document.getElementById("strat-agreement-val");
        const scoreVal = document.getElementById("strat-score-val");
        const consensusReason = document.getElementById("strat-consensus-reason");
        
        if (consensusRating) {
            consensusRating.textContent = data.consensus;
            
            // Color rating badge
            if (data.consensus === "BUY") {
                consensusRating.style.background = "var(--color-up)";
                consensusRating.style.color = "#000";
            } else if (data.consensus === "SELL") {
                consensusRating.style.background = "var(--color-down)";
                consensusRating.style.color = "#000";
            } else {
                consensusRating.style.background = "var(--text-secondary)";
                consensusRating.style.color = "#000";
            }
        }
        
        if (agreementVal) agreementVal.textContent = data.agreement_score.toFixed(2);
        if (scoreVal) scoreVal.textContent = data.consensus_score.toFixed(2);
        if (consensusReason) consensusReason.textContent = data.reason;
        
        // Update Comparison Table Grid
        const tms = data.strategies.TMS;
        const mrs = data.strategies.MRS;
        const sas = data.strategies.SAS;
        
        // TMS Row
        const tmsSigTd = document.getElementById("td-tms-signal");
        const tmsConfTd = document.getElementById("td-tms-conf");
        const tmsReasonTd = document.getElementById("td-tms-reason");
        
        if (tmsSigTd) {
            tmsSigTd.textContent = tms.signal;
            tmsSigTd.className = tms.signal === "BUY" ? "text-up" : (tms.signal === "SELL" ? "text-down" : "text-muted");
        }
        if (tmsConfTd) tmsConfTd.textContent = `${tms.confidence.toFixed(1)}%`;
        if (tmsReasonTd) tmsReasonTd.textContent = tms.reason;
        const tmsFill = document.getElementById("tms-conf-bar");
        if (tmsFill) tmsFill.style.width = (parseFloat(tms.confidence) || 0) + "%";
        applySignalClass("row-strat-tms", tms.signal);

        // MRS Row
        const mrsSigTd = document.getElementById("td-mrs-signal");
        const mrsConfTd = document.getElementById("td-mrs-conf");
        const mrsReasonTd = document.getElementById("td-mrs-reason");

        if (mrsSigTd) {
            mrsSigTd.textContent = mrs.signal;
            mrsSigTd.className = mrs.signal === "BUY" ? "text-up" : (mrs.signal === "SELL" ? "text-down" : "text-muted");
        }
        if (mrsConfTd) mrsConfTd.textContent = `${mrs.confidence.toFixed(1)}%`;
        if (mrsReasonTd) mrsReasonTd.textContent = mrs.reason;
        const mrsFill = document.getElementById("mrs-conf-bar");
        if (mrsFill) mrsFill.style.width = (parseFloat(mrs.confidence) || 0) + "%";
        applySignalClass("row-strat-mrs", mrs.signal);

        // SAS Row
        const sasSigTd = document.getElementById("td-sas-signal");
        const sasConfTd = document.getElementById("td-sas-conf");
        const sasReasonTd = document.getElementById("td-sas-reason");

        if (sasSigTd) {
            sasSigTd.textContent = sas.signal;
            sasSigTd.className = sas.signal.includes("BUY") ? "text-up" : (sas.signal.includes("SELL") ? "text-down" : "text-muted");
        }
        if (sasConfTd) sasConfTd.textContent = `${sas.confidence.toFixed(1)}%`;
        if (sasReasonTd) sasReasonTd.textContent = sas.reason;
        const sasFill = document.getElementById("sas-conf-bar");
        if (sasFill) sasFill.style.width = (parseFloat(sas.confidence) || 0) + "%";
        applySignalClass("row-strat-sas", sas.signal.includes("BUY") ? "BUY" : (sas.signal.includes("SELL") ? "SELL" : sas.signal));
        
    } catch (e) {
        console.error("Failed to load strategy consensus signals:", e);
    }
}

async function runStrategyBacktest(symbol, strategy) {
    // --- STEP 1: Validate inputs before running ---
    const errors = validateBacktestInputs(symbol, strategy);
    if (errors.length > 0) {
        showGuidanceModal(
            'Backtest Cannot Run',
            errors,
            `To run a successful backtest:<br>
            &bull; Select a stock from the search bar (e.g., <strong>NABIL, NICA, CHCL</strong>)<br>
            &bull; Wait for strategy signals to load after selecting a stock<br>
            &bull; At least 120 days of historical data is required<br>
            &bull; For <strong>SAS</strong> (Stat Arb), use the <strong>Pairs Trading</strong> view instead`
        );
        return;
    }
    
    const runBtn = document.getElementById("run-strat-backtest-btn");
    const icon = runBtn ? runBtn.querySelector("i") : null;
    
    if (runBtn && icon) {
        icon.className = "fa-solid fa-circle-notch fa-spin";
        runBtn.disabled = true;
    }
    
    updateHowToStep(4); // Step 4: running backtest
    
    try {
        const res = await fetch(`${API_BASE}/api/strategies/backtest?symbol=${symbol}&strategy=${strategy}`);
        if (!res.ok) throw new Error("Strategy backtest run failed.");
        const bt = await res.json();
        
        // Update metrics
        const returnEl = document.getElementById("strat-bt-return");
        const sharpeEl = document.getElementById("strat-bt-sharpe");
        const drawdownEl = document.getElementById("strat-bt-drawdown");
        const winrateEl = document.getElementById("strat-bt-winrate");
        const tradesEl = document.getElementById("strat-trades-badge");
        const subtitleEl = document.getElementById("strat-curve-subtitle");
        
        if (returnEl) {
            returnEl.textContent = `${bt.return >= 0 ? '+' : ''}${bt.return.toFixed(1)}%`;
            returnEl.style.color = bt.return >= 0 ? "var(--color-up)" : "var(--color-down)";
        }
        if (sharpeEl) sharpeEl.textContent = bt.sharpe.toFixed(2);
        if (drawdownEl) drawdownEl.textContent = `${bt.max_drawdown.toFixed(1)}%`;
        if (winrateEl) winrateEl.textContent = `${bt.win_rate.toFixed(1)}%`;
        if (tradesEl) tradesEl.textContent = bt.trade_count;
        if (subtitleEl) {
            subtitleEl.textContent = `Asset: ${symbol} | Strategy: ${strategy} | Slippage & 0.4% costs applied`;
        }
        
        // Synchronize comparison grid row highlight
        document.querySelectorAll(".strat-row").forEach(row => {
            if (row.getAttribute("data-strat") === strategy) {
                row.classList.add("active-strat");
            } else {
                row.classList.remove("active-strat");
            }
        });
        
        // Render equity curve chart
        const dummyDates = Array.from({ length: bt.equity_curve.length }, (_, i) => `Day ${i + 1}`);
        renderStrategyEquityChart(dummyDates, bt.equity_curve);
        
        // Step 5: analysis complete
        updateHowToStep(5);
        
        // Show interpretation note if performance is weak
        showWeakBacktestNote(bt, symbol, strategy);
        
    } catch (e) {
        console.error("Strategy backtesting run failed:", e);
        showGuidanceModal(
            'Backtest Execution Failed',
            [
                `Could not run backtest for <strong>${symbol}</strong> with strategy <strong>${strategy}</strong>.`,
                'The stock may not have enough price history in the local database.',
                'Server may be temporarily unavailable.'
            ],
            `&bull; Try well-cached stocks: <strong>NIFRA, NICA, HRL, AHPC, UPCL</strong><br>
            &bull; Run the seed script to populate more symbols<br>
            &bull; Restart the FastAPI server if it appears offline`
        );
    } finally {
        if (runBtn && icon) {
            icon.className = "fa-solid fa-play";
            runBtn.disabled = false;
        }
    }
}

function renderStrategyEquityChart(dates, equityCurve) {
    if (stratEquityChartInstance) {
        stratEquityChartInstance.destroy();
    }
    
    const finalEq = equityCurve[equityCurve.length - 1];
    const isProfitable = finalEq >= 100.0;
    
    const ctx = document.getElementById("stratEquityChart").getContext("2d");
    stratEquityChartInstance = new Chart(ctx, {
        type: 'line',
        data: {
            labels: dates,
            datasets: [{
                label: 'Account Equity',
                data: equityCurve,
                borderColor: isProfitable ? '#10b981' : '#f43f5e',
                backgroundColor: isProfitable ? 'rgba(16, 185, 129, 0.02)' : 'rgba(244, 63, 94, 0.02)',
                borderWidth: 2.5,
                fill: true,
                pointRadius: 0,
                tension: 0.1
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { display: false }
            },
            scales: {
                x: {
                    grid: { color: 'rgba(255,255,255,0.02)' },
                    ticks: { display: false } // Hide dense x axis labels for clean rendering
                },
                y: {
                    grid: { color: 'rgba(255,255,255,0.04)' },
                    ticks: { 
                        color: '#94a3b8', 
                        font: { family: 'Fira Code', size: 9 },
                        callback: function(value) { return value.toFixed(1) + '%'; }
                    }
                }
            }
        }
    });
}

// ==========================
// UX GUIDANCE SYSTEM
// ==========================

/** Show the reusable validation / guidance modal */
function showGuidanceModal(title, items, tips = null) {
    const overlay = document.getElementById('guidance-modal-overlay');
    const titleEl = document.getElementById('guidance-modal-title');
    const itemsEl = document.getElementById('guidance-modal-items');
    const tipsEl  = document.getElementById('guidance-modal-tips');
    const tipsContent = document.getElementById('guidance-modal-tips-content');
    if (!overlay) return;

    titleEl.textContent = title;
    itemsEl.innerHTML = items.map(item =>
        `<div class="guidance-item"><i class="fa-solid fa-circle-xmark"></i><span>${item}</span></div>`
    ).join('');

    if (tips) {
        tipsEl.style.display = 'block';
        tipsContent.innerHTML = tips;
    } else {
        tipsEl.style.display = 'none';
    }

    overlay.classList.add('visible');
}

function hideGuidanceModal() {
    const overlay = document.getElementById('guidance-modal-overlay');
    if (overlay) overlay.classList.remove('visible');
}

/** Show / hide the empty state panel in strategy view */
function showStrategyEmptyState() {
    const el = document.getElementById('strategy-empty-state');
    if (el) el.classList.remove('hidden');
}

function hideStrategyEmptyState() {
    const el = document.getElementById('strategy-empty-state');
    if (el) el.classList.add('hidden');
}

/** Show / hide data quality warning banner */
function showDataQualityBanner(message) {
    const banner = document.getElementById('data-quality-banner');
    const msgEl  = document.getElementById('dq-message');
    if (banner && msgEl) {
        msgEl.textContent = message;
        banner.classList.add('visible');
    }
}

function hideDataQualityBanner() {
    const banner = document.getElementById('data-quality-banner');
    if (banner) banner.classList.remove('visible');
}

/** Validate backtest inputs; returns array of error strings (empty = valid) */
function validateBacktestInputs(symbol, strategy) {
    const errors = [];
    if (!symbol || symbol.trim() === '') {
        errors.push('No stock selected. Please search for a stock in the sidebar first.');
    }
    if (!strategy || strategy.trim() === '') {
        errors.push('No strategy selected. Choose one from the Active Strategy dropdown.');
    }
    if (!strategyStockLoaded) {
        errors.push('Strategy signals not yet loaded. Select a stock first so signals can initialize.');
    }
    return errors;
}

/** Update the how-to step progress indicator (marks steps 1..n as active) */
function updateHowToStep(step) {
    for (let i = 1; i <= 5; i++) {
        const el = document.getElementById(`how-step-${i}`);
        if (el) {
            if (i <= step) el.classList.add('active-step');
            else el.classList.remove('active-step');
        }
    }
}

/** Check history data quality and surface a warning banner if needed */
function checkDataQuality(histData) {
    if (!histData) return;
    const prices   = histData.prices  || [];
    const warnings = [];

    if (prices.length < 120) {
        warnings.push(`Only ${prices.length} days of history available (120+ recommended).`);
    }

    const avgVol = (histData.signals || {}).avg_vol_30 || 0;
    if (avgVol > 0 && avgVol < 5000) {
        warnings.push(`Very low volume (30-day avg: ${Math.round(avgVol).toLocaleString()} shares). Results may be unreliable.`);
    }

    if (warnings.length > 0) {
        showDataQualityBanner(warnings.join('  |  '));
    } else {
        hideDataQualityBanner();
    }
}

/** Load a stock by symbol chip click (empty state / recommended panel) — navigates to Dashboard view */
function loadStockFromChip(symbol) {
    const searchInput = document.getElementById('symbol-search');
    if (searchInput) searchInput.value = symbol;
    // Navigate to dashboard so user can see data loaded
    const navDashboardBtn = document.getElementById('nav-dashboard-btn');
    if (navDashboardBtn) navDashboardBtn.click();
    hideStrategyEmptyState();
    loadStockData(symbol, true);
}

/** Load a pair from recommended panel and switch to Pairs view */
function loadPairFromChip(s1, s2) {
    const p1 = document.getElementById('pair-symbol-1');
    const p2 = document.getElementById('pair-symbol-2');
    if (p1) p1.value = s1;
    if (p2) p2.value = s2;

    const navPairsBtn = document.getElementById('nav-pairs-btn');
    if (navPairsBtn) navPairsBtn.click();

    setTimeout(() => loadPairAnalysis(s1, s2), 150);
}

/** Show contextual note when backtest performs poorly */
function showWeakBacktestNote(bt, symbol, strategy) {
    const returnVal  = bt.return      || 0;
    const sharpe     = bt.sharpe      || 0;
    const tradeCount = bt.trade_count || 0;

    const isWeak = returnVal < -5 || sharpe < 0.3 || tradeCount < 3;
    if (!isWeak) return;

    const reasons = [];
    if (returnVal < -5)  reasons.push(`Negative return of ${returnVal.toFixed(1)}% — no clear edge for this symbol.`);
    if (sharpe < 0.3)    reasons.push(`Low Sharpe ratio (${sharpe.toFixed(2)}) — poor risk-adjusted return.`);
    if (tradeCount < 3)  reasons.push(`Only ${tradeCount} trade(s) executed — insufficient signals for a meaningful test.`);

    showGuidanceModal(
        'Strategy Showed Weak Performance',
        reasons,
        `Possible reasons and what to try:<br>
        &bull; No strong trend or reversion regime for <strong>${symbol}</strong> in this period<br>
        &bull; Try <strong>TMS</strong> for trending stocks (CHCL, NIFRA, HIDCL)<br>
        &bull; Try <strong>MRS</strong> for range-bound stocks (NABIL, NICA)<br>
        &bull; Try <strong>SAS</strong> via the Pairs Trading view for market-neutral alpha`
    );
}

function initNavigation() {
    const navDashboardBtn = document.getElementById("nav-dashboard-btn");
    const navPairsBtn = document.getElementById("nav-pairs-btn");
    const navStratBtn = document.getElementById("nav-strategies-btn");
    const navFinancialsBtn = document.getElementById("nav-financials-btn");
    
    const dashboardView = document.getElementById("dashboard-view");
    const pairsView = document.getElementById("pairs-view");
    const stratView = document.getElementById("strategies-view");
    const financialsView = document.getElementById("financials-view");
    
    const navBtns = [navDashboardBtn, navPairsBtn, navStratBtn, navFinancialsBtn];
    const views = [dashboardView, pairsView, stratView, financialsView];
    
    function showView(viewToShow, btnToActivate) {
        views.forEach(v => { if (v) v.classList.add("hidden"); });
        navBtns.forEach(b => { if (b) b.classList.remove("active"); });
        if (viewToShow) viewToShow.classList.remove("hidden");
        if (btnToActivate) btnToActivate.classList.add("active");
    }
    
    if (navDashboardBtn) {
        navDashboardBtn.addEventListener("click", () => showView(dashboardView, navDashboardBtn));
    }
    if (navPairsBtn) {
        navPairsBtn.addEventListener("click", () => showView(pairsView, navPairsBtn));
    }
    if (navStratBtn) {
        navStratBtn.addEventListener("click", () => {
            showView(stratView, navStratBtn);
            if (!strategyStockLoaded || !activeSymbol) {
                showStrategyEmptyState();
                updateHowToStep(1);
            } else {
                hideStrategyEmptyState();
                updateHowToStep(3);
            }
        });
    }
    if (navFinancialsBtn) {
        navFinancialsBtn.addEventListener("click", () => showView(financialsView, navFinancialsBtn));
    }
}
