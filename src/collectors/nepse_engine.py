import asyncio
import random
import threading
import time
from typing import Dict, Any, List, Optional
from playwright.async_api import async_playwright, Browser, BrowserContext, Page
import structlog

logger = structlog.get_logger()

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:123.0) Gecko/20100101 Firefox/123.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.3 Safari/605.1.15"
]

class NepsePlaywrightEngine:
    """
    Persistent async Playwright engine running on a dedicated background thread.
    Allows synchronous calling of Playwright tasks without repeatedly
    creating/destroying event loops.
    """
    BASE_URL = "https://www.nepalstock.com.np"

    def __init__(self):
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.thread: Optional[threading.Thread] = None
        self.playwright = None
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        
        self._lock = threading.Lock()
        self.consecutive_blocks = 0
        self.backoff_delay = 0.0

    def start(self) -> None:
        """Starts the background event loop thread and launches browser if not running."""
        with self._lock:
            if self.thread is not None:
                return

            logger.info("Starting background event loop thread for Playwright engine")
            self.loop = asyncio.new_event_loop()
            self.thread = threading.Thread(target=self._run_loop, daemon=True)
            self.thread.start()

            # Initialize browser synchronously by waiting for the coroutine result
            fut = asyncio.run_coroutine_threadsafe(self._startup_browser(), self.loop)
            fut.result()

    def _run_loop(self) -> None:
        """Runs the event loop indefinitely (run in background thread)."""
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    async def _startup_browser(self) -> None:
        """Launches Chromium and creates default context inside background event loop."""
        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(
            headless=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-infobars",
                "--window-position=0,0",
                "--ignore-certificate-errors",
            ]
        )
        await self._create_new_context()

    async def _create_new_context(self) -> None:
        """Recreates browser context with randomized User-Agent and viewport."""
        if self.context:
            await self.context.close()

        user_agent = random.choice(USER_AGENTS)
        width = random.randint(1280, 1920)
        height = random.randint(800, 1080)

        logger.debug("Creating browser context on worker thread", user_agent=user_agent, viewport=f"{width}x{height}")
        
        self.context = await self.browser.new_context(
            user_agent=user_agent,
            viewport={"width": width, "height": height},
            java_script_enabled=True,
            bypass_csp=True
        )

        # Inject webdriver-bypass script
        await self.context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )

    def fetch_market_snapshot(self) -> List[Dict[str, Any]]:
        """Synchronous bridge to trigger the scraper task on the background loop."""
        self.start()  # Ensure loop & browser are initialized
        
        # Submit scraping task to background thread event loop
        fut = asyncio.run_coroutine_threadsafe(self._fetch_market_snapshot_task(), self.loop)
        return fut.result()

    async def _fetch_market_snapshot_task(self) -> List[Dict[str, Any]]:
        """Asynchronous scraping logic running on the background thread."""
        if self.backoff_delay > 0:
            logger.info("Applying scraper progressive backoff delay", delay=self.backoff_delay)
            await asyncio.sleep(self.backoff_delay)

        page: Optional[Page] = None
        try:
            if self.consecutive_blocks > 0:
                await self._create_new_context()

            page = await self.context.new_page()
            captured_raw_payloads = []

            # Capture network JSON calls containing stock data
            async def handle_response(response):
                url = response.url
                if "/api/nots/" in url or "todaysheet" in url or "market" in url:
                    try:
                        content_type = response.headers.get("content-type", "")
                        if "application/json" in content_type:
                            json_data = await response.json()
                            captured_raw_payloads.append(json_data)
                            logger.debug("Captured JSON response from network", url=url)
                    except Exception:
                        pass

            page.on("response", handle_response)

            logger.info("Navigating browser to NEPSE", url=self.BASE_URL)
            await page.goto(self.BASE_URL, wait_until="networkidle", timeout=60000)

            # Wait for JS execution
            await asyncio.sleep(random.uniform(3.0, 6.0))

            # Detect anti-bot blocks
            html_content = await page.content()
            self._detect_blocks(html_content)

            # 1. Parse JSON packets if intercepted
            normalized_data = []
            if captured_raw_payloads:
                normalized_data = self._normalize_network_data(captured_raw_payloads)

            # 2. Fallback to DOM parsing if no JSON packets captured
            if not normalized_data:
                logger.warn("XHR interception empty, falling back to DOM scraping")
                normalized_data = await self._scrape_table(page)

            # Reset backoff counters on success
            if normalized_data:
                self.consecutive_blocks = 0
                self.backoff_delay = 0.0
                return normalized_data
            else:
                raise Exception("Failed to scrape any snapshots (data empty)")

        except Exception as e:
            self.consecutive_blocks += 1
            self.backoff_delay = min(60.0, 5.0 * (2 ** (self.consecutive_blocks - 1)))
            logger.error("Scraper engine task failed", error=str(e), consecutive_blocks=self.consecutive_blocks)
            raise e
        finally:
            if page:
                await page.close()

    def _detect_blocks(self, html: str) -> None:
        block_keywords = [
            "Access Denied", "captcha", "Cloudflare", "Forbidden", 
            "blocked", "Please verify you are a human"
        ]
        for kw in block_keywords:
            if kw.lower() in html.lower():
                logger.error("Anti-bot block signature matched", matched_keyword=kw)
                raise Exception(f"Request blocked by anti-bot verification page: {kw}")

    async def _scrape_table(self, page: Page) -> List[Dict[str, Any]]:
        rows = await page.query_selector_all("table tbody tr")
        data = []
        for row in rows:
            cols = await row.query_selector_all("td")
            values = [await c.inner_text() for c in cols]
            if len(values) >= 6:
                try:
                    symbol = values[0].strip().upper()
                    if not symbol:
                        continue
                    data.append({
                        "symbol": symbol,
                        "ltp": float(values[1].replace(",", "")),
                        "change": float(values[2].replace(",", "")),
                        "open": float(values[3].replace(",", "")),
                        "high": float(values[4].replace(",", "")),
                        "low": float(values[5].replace(",", "")),
                        "volume": int(values[6].replace(",", "")) if len(values) > 6 else 0
                    })
                except Exception as e:
                    logger.debug("DOM parsing error on row", values=values, error=str(e))
                    continue
        return data

    def _normalize_network_data(self, raw_payloads: List[Any]) -> List[Dict[str, Any]]:
        normalized = []
        for payload in raw_payloads:
            if isinstance(payload, list):
                for item in payload:
                    clean = self._clean_json_item(item)
                    if clean:
                        normalized.append(clean)
            elif isinstance(payload, dict):
                for key in ["content", "data", "liveData", "rows"]:
                    if key in payload and isinstance(payload[key], list):
                        for item in payload[key]:
                            clean = self._clean_json_item(item)
                            if clean:
                                normalized.append(clean)
                clean = self._clean_json_item(payload)
                if clean:
                    normalized.append(clean)
        return normalized

    def _clean_json_item(self, item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        symbol = item.get("symbol") or item.get("stockSymbol") or item.get("securityName")
        if not symbol or not isinstance(symbol, str):
            return None

        try:
            ltp = item.get("ltp") or item.get("lastTradedPrice") or item.get("closePrice") or item.get("close")
            change = item.get("change") or item.get("pointChange") or item.get("difference") or 0.0
            volume = item.get("volume") or item.get("totalTradedQuantity") or item.get("quantity") or 0
            
            return {
                "symbol": symbol.strip().upper(),
                "ltp": float(ltp) if ltp else 0.0,
                "change": float(change),
                "volume": int(volume)
            }
        except (ValueError, TypeError):
            return None

    def shutdown(self) -> None:
        """Closes browser session and stops background event loop cleanly."""
        with self._lock:
            if self.thread is None:
                return

            logger.info("Shutting down persistent Playwright engine and thread loop")
            fut = asyncio.run_coroutine_threadsafe(self._close_browser_resources(), self.loop)
            try:
                fut.result(timeout=10.0)
            except Exception as e:
                logger.error("Error waiting for browser resource closure", error=str(e))

            # Stop the loop and join thread
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.thread.join(timeout=5.0)
            
            self.thread = None
            self.loop = None
            logger.info("Playwright engine shutdown complete")

    async def _close_browser_resources(self) -> None:
        """Closes browser contexts and terminates Playwright context within event loop thread."""
        try:
            if self.context:
                await self.context.close()
            if self.browser:
                await self.browser.close()
            if self.playwright:
                await self.playwright.stop()
        except Exception as e:
            logger.error("Failed closing browser resources", error=str(e))
        finally:
            self.context = None
            self.browser = None
            self.playwright = None
