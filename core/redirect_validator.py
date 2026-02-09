# core/redirect_validator.py
import asyncio
import os
import re
import time
import logging
from dataclasses import dataclass, field
from typing import Dict, Any, Optional, List

from config.settings import redirect_config, reports_config, claude_config

logger = logging.getLogger(__name__)

# Error detection patterns (case-insensitive)
GENERAL_ERROR_PATTERNS = [
    r'\berror\b', r'\bfailed\b', r'\bfailure\b', r'\bunavailable\b',
    r'something went wrong', r'\boops\b',
]
PAYMENT_ERROR_PATTERNS = [
    r'payment failed', r'transaction failed', r'\bdeclined\b',
    r'\brejected\b', r'\bexpired\b',
]
TECHNICAL_ERROR_PATTERNS = [
    r'500 internal server error', r'502 bad gateway', r'503 service unavailable',
    r'\b404\b.*not found', r'\b403\b.*forbidden', r'nginx error',
]
STACK_TRACE_PATTERNS = [
    r'Traceback \(most recent', r'Exception', r'NullPointerException',
    r'Fatal error', r'\bTypeError\b', r'\bReferenceError\b',
    r'at\s+\S+\s+\(.*:\d+:\d+\)',  # JS stack trace lines
]


@dataclass
class RedirectValidationResult:
    """Result of redirect page validation"""
    url: str
    was_validated: bool = False
    http_status: Optional[int] = None
    page_title: Optional[str] = None
    final_url: Optional[str] = None
    screenshot_path: Optional[str] = None
    has_errors: bool = False
    detected_errors: List[str] = field(default_factory=list)
    is_empty_page: bool = False
    has_stack_trace: bool = False
    ai_analysis: Optional[Dict[str, Any]] = None
    load_time_ms: float = 0.0

    @property
    def is_page_ok(self) -> bool:
        """Page is OK if no errors detected, not empty, and no stack trace"""
        return (
            self.was_validated
            and not self.has_errors
            and not self.is_empty_page
            and not self.has_stack_trace
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "url": self.url,
            "was_validated": self.was_validated,
            "http_status": self.http_status,
            "page_title": self.page_title,
            "final_url": self.final_url,
            "screenshot_path": self.screenshot_path,
            "has_errors": self.has_errors,
            "detected_errors": self.detected_errors,
            "is_empty_page": self.is_empty_page,
            "has_stack_trace": self.has_stack_trace,
            "ai_analysis": self.ai_analysis,
            "load_time_ms": self.load_time_ms,
            "is_page_ok": self.is_page_ok,
        }


class RedirectValidator:
    """Validates redirect payment pages using headless browser (Playwright)"""

    def __init__(self):
        self._playwright = None
        self._browser = None
        self._available = False

        # Ensure screenshot directory exists
        self._screenshot_dir = os.path.join(
            reports_config.reports_dir, redirect_config.screenshot_dir
        )
        os.makedirs(self._screenshot_dir, exist_ok=True)

    @staticmethod
    def extract_redirect_url(ps_response: Any) -> Optional[str]:
        """
        Extract redirect URL from payment system response or transaction result.

        Supports known PS response formats (checked in order):
        - Format 1: cobranto — details.payment_form
        - Format 2: flashpay/eaglepay — data.payData (when payDataType == 'url')
        - Format 2b: macpay — data.trade_url
        - Format 2c: tgpay and similar — data.url, data.redirectUrl, data.pay_url, etc.
        - Format 2d: solvex and similar — result.redirectUrl, result.url, etc.
        - Format 3: settlepay — response.result.pay_url
        - Format 4: 911pay and generic — direct keys: redirectUrl, pay_url, payment_link, etc.

        Also used as fallback for transactions.result (e.g. data.redirectUrl via Format 2c).
        """
        if not ps_response or not isinstance(ps_response, dict):
            return None

        url = None

        # Format 1: cobranto — details.payment_form
        details = ps_response.get('details')
        if isinstance(details, dict):
            payment_form = details.get('payment_form')
            if payment_form and isinstance(payment_form, str):
                url = payment_form

        # Format 2: flashpay — data.payData when payDataType == 'url'
        if not url:
            data = ps_response.get('data')
            if isinstance(data, dict):
                pay_data_type = data.get('payDataType')
                pay_data = data.get('payData')
                if pay_data_type == 'url' and pay_data and isinstance(pay_data, str):
                    url = pay_data

        # Format 2b: macpay — data.trade_url
        if not url:
            data = ps_response.get('data')
            if isinstance(data, dict):
                trade_url = data.get('trade_url')
                if trade_url and isinstance(trade_url, str) and trade_url.startswith(('http://', 'https://')):
                    url = trade_url

        # Format 2c: tgpay and similar — data.url, data.redirect_url, data.pay_url, etc.
        if not url:
            data = ps_response.get('data')
            if isinstance(data, dict):
                for key in ('url', 'redirect_url', 'redirectUrl', 'pay_url', 'payUrl', 'payment_url'):
                    val = data.get(key)
                    if val and isinstance(val, str) and val.startswith(('http://', 'https://')):
                        url = val
                        break

        # Format 2d: solvex and similar — result.redirectUrl, result.url, etc.
        if not url:
            result_obj = ps_response.get('result')
            if isinstance(result_obj, dict):
                for key in ('redirectUrl', 'redirect_url', 'payUrl', 'pay_url', 'url'):
                    val = result_obj.get(key)
                    if val and isinstance(val, str) and val.startswith(('http://', 'https://')):
                        url = val
                        break

        # Format 3: settlepay — response.result.pay_url
        if not url:
            response_obj = ps_response.get('response')
            if isinstance(response_obj, dict):
                result_obj = response_obj.get('result')
                if isinstance(result_obj, dict):
                    for key in ('pay_url', 'payUrl', 'redirect_url', 'redirectUrl', 'url'):
                        val = result_obj.get(key)
                        if val and isinstance(val, str) and val.startswith(('http://', 'https://')):
                            url = val
                            break

        # Format 4: direct keys
        if not url:
            for key in ('redirectUrl', 'redirect_url', 'payUrl', 'pay_url', 'payment_link', 'trade_url', 'url'):
                val = ps_response.get(key)
                if val and isinstance(val, str) and val.startswith(('http://', 'https://')):
                    url = val
                    break

        # Validate URL
        if url and isinstance(url, str) and url.startswith(('http://', 'https://')):
            return url

        return None

    async def start(self) -> None:
        """Start Playwright browser instance"""
        try:
            from playwright.async_api import async_playwright
            self._playwright = await async_playwright().start()
            # Launch without proxy - proxy will be set per-context if needed
            self._browser = await self._playwright.chromium.launch(
                headless=True,
                timeout=redirect_config.browser_timeout
            )
            self._available = True
            mode = "mobile" if redirect_config.is_mobile else "desktop"
            viewport = f"{redirect_config.viewport_width}x{redirect_config.viewport_height}"
            logger.info(f"Playwright browser started for redirect validation (mode={mode}, viewport={viewport})")
        except ImportError:
            logger.warning(
                "Playwright not installed. Redirect validation disabled. "
                "Install with: pip install playwright && playwright install chromium"
            )
            self._available = False
        except Exception as e:
            logger.warning(f"Failed to start Playwright browser: {e}")
            self._available = False

    async def stop(self) -> None:
        """Stop Playwright browser instance"""
        try:
            if self._browser:
                await self._browser.close()
                self._browser = None
            if self._playwright:
                await self._playwright.stop()
                self._playwright = None
            self._available = False
            logger.info("Playwright browser stopped")
        except Exception as e:
            logger.warning(f"Error stopping Playwright browser: {e}")

    async def validate_url(
        self,
        url: str,
        proxy_url: Optional[str] = None,
        method_id: Optional[int] = None
    ) -> RedirectValidationResult:
        """
        Navigate to URL, analyze the page, take a screenshot.

        Args:
            url: The redirect URL to validate
            proxy_url: Optional SOAX proxy URL
            method_id: Payment method ID (for screenshot naming)

        Returns:
            RedirectValidationResult with all findings
        """
        result = RedirectValidationResult(url=url)

        if not self._available or not self._browser:
            logger.warning("Playwright browser not available, skipping redirect validation")
            return result

        if not url or not url.startswith(('http://', 'https://')):
            logger.warning(f"Invalid redirect URL: {url}")
            return result

        context = None
        try:
            # Build context options with mobile emulation by default
            context_opts = {
                "viewport": {
                    "width": redirect_config.viewport_width,
                    "height": redirect_config.viewport_height,
                },
                "ignore_https_errors": True,
            }

            # Add mobile emulation settings
            if redirect_config.is_mobile:
                context_opts["user_agent"] = redirect_config.mobile_user_agent
                context_opts["is_mobile"] = True
                context_opts["has_touch"] = True
                context_opts["device_scale_factor"] = 3

            # Add proxy if provided
            if proxy_url:
                context_opts["proxy"] = {"server": proxy_url}

            context = await self._browser.new_context(**context_opts)
            page = await context.new_page()

            # Track HTTP status
            http_status = None

            def _on_response(response):
                nonlocal http_status
                # Capture status of the main navigation request
                if http_status is None and response.url == url:
                    http_status = response.status

            page.on("response", _on_response)

            # Navigate to URL
            start_time = time.time()
            try:
                response = await page.goto(
                    url,
                    wait_until="networkidle",
                    timeout=redirect_config.page_timeout,
                )
                if response:
                    http_status = response.status
            except Exception as nav_error:
                logger.warning(f"Navigation error for {url}: {nav_error}")
                # Continue anyway — take screenshot of partially loaded page
                result.detected_errors.append(f"Navigation error: {str(nav_error)[:200]}")
                result.has_errors = True

            # Wait for JS rendering
            await asyncio.sleep(redirect_config.page_settle_delay / 1000.0)

            load_time_ms = (time.time() - start_time) * 1000

            # Gather page info
            page_title = await page.title()
            final_url = page.url
            body_text = ""
            try:
                body_text = await page.inner_text('body')
            except Exception:
                pass

            # Take screenshot
            timestamp = int(time.time())
            method_suffix = f"_{method_id}" if method_id else ""
            screenshot_filename = f"redirect{method_suffix}_{timestamp}.png"
            screenshot_path = os.path.join(self._screenshot_dir, screenshot_filename)
            try:
                await page.screenshot(path=screenshot_path, full_page=False)
            except Exception as ss_err:
                logger.warning(f"Screenshot failed: {ss_err}")
                screenshot_path = None

            # Detect errors
            errors, has_stack, is_empty = self._detect_errors(body_text, page_title)

            result.was_validated = True
            result.http_status = http_status
            result.page_title = page_title
            result.final_url = final_url
            result.screenshot_path = screenshot_path
            result.load_time_ms = load_time_ms
            result.is_empty_page = is_empty
            result.has_stack_trace = has_stack
            result.detected_errors.extend(errors)
            result.has_errors = result.has_errors or len(errors) > 0

            # AI analysis (optional)
            if redirect_config.use_ai_analysis and claude_config.api_key:
                ai_result = await self._ai_analyze_page(body_text, page_title, url)
                result.ai_analysis = ai_result
                # If AI found issues, mark as errors
                if ai_result and not ai_result.get('is_valid_page', True):
                    ai_issues = ai_result.get('issues', [])
                    if ai_issues:
                        result.detected_errors.extend(
                            [f"AI: {issue}" for issue in ai_issues]
                        )
                        result.has_errors = True

            logger.info(
                f"Redirect validation: url={url[:80]}, status={http_status}, "
                f"title='{page_title[:50] if page_title else ''}', "
                f"ok={result.is_page_ok}, errors={len(result.detected_errors)}, "
                f"load={load_time_ms:.0f}ms"
            )

        except Exception as e:
            logger.error(f"Redirect validation failed for {url}: {e}")
            result.detected_errors.append(f"Validation error: {str(e)[:200]}")
            result.has_errors = True
        finally:
            if context:
                try:
                    await context.close()
                except Exception:
                    pass

        return result

    @staticmethod
    def _detect_errors(body_text: str, page_title: str) -> tuple:
        """
        Detect errors on the page using regex patterns.

        Returns:
            (errors: List[str], has_stack_trace: bool, is_empty: bool)
        """
        errors = []
        has_stack_trace = False
        is_empty = False

        # Check for empty page
        clean_text = body_text.strip() if body_text else ""
        if len(clean_text) < 50:
            is_empty = True
            errors.append("Page appears empty or has very little content")

        if not page_title or not page_title.strip():
            if is_empty:
                errors.append("Page has no title")

        text_to_check = f"{page_title or ''}\n{body_text or ''}".lower()

        # General errors
        for pattern in GENERAL_ERROR_PATTERNS:
            if re.search(pattern, text_to_check, re.IGNORECASE):
                match = re.search(pattern, text_to_check, re.IGNORECASE)
                # Get surrounding context (up to 60 chars)
                start = max(0, match.start() - 30)
                end = min(len(text_to_check), match.end() + 30)
                context_str = text_to_check[start:end].strip()
                errors.append(f"General error detected: ...{context_str}...")
                break  # One general error is enough

        # Payment-specific errors
        for pattern in PAYMENT_ERROR_PATTERNS:
            if re.search(pattern, text_to_check, re.IGNORECASE):
                match = re.search(pattern, text_to_check, re.IGNORECASE)
                start = max(0, match.start() - 30)
                end = min(len(text_to_check), match.end() + 30)
                context_str = text_to_check[start:end].strip()
                errors.append(f"Payment error detected: ...{context_str}...")
                break

        # Technical errors
        for pattern in TECHNICAL_ERROR_PATTERNS:
            if re.search(pattern, text_to_check, re.IGNORECASE):
                match = re.search(pattern, text_to_check, re.IGNORECASE)
                start = max(0, match.start() - 30)
                end = min(len(text_to_check), match.end() + 30)
                context_str = text_to_check[start:end].strip()
                errors.append(f"Technical error detected: ...{context_str}...")
                break

        # Stack trace detection (check original text, not lowered)
        original_text = f"{page_title or ''}\n{body_text or ''}"
        for pattern in STACK_TRACE_PATTERNS:
            if re.search(pattern, original_text):
                has_stack_trace = True
                errors.append("Stack trace detected on page")
                break

        return errors, has_stack_trace, is_empty

    @staticmethod
    async def _ai_analyze_page(
        body_text: str,
        page_title: str,
        url: str
    ) -> Optional[Dict[str, Any]]:
        """Use Claude AI to analyze the page content"""
        try:
            import anthropic

            # Truncate text to ~2000 chars
            truncated_text = body_text[:2000] if body_text else "(empty)"

            prompt = (
                "Analyze this payment page and respond in JSON format only.\n\n"
                f"URL: {url}\n"
                f"Page Title: {page_title or '(no title)'}\n"
                f"Page Text (truncated):\n{truncated_text}\n\n"
                "Respond ONLY with a JSON object (no markdown, no explanation):\n"
                '{"is_valid_page": true/false, "issues": ["issue1", ...], '
                '"page_type": "payment_form/error_page/redirect/other", '
                '"summary": "brief description"}\n\n'
                "Consider:\n"
                "1. Is this a valid payment form/page?\n"
                "2. Are there any error messages?\n"
                "3. Is the page functional or broken?"
            )

            client_kwargs = {"api_key": claude_config.api_key}
            if claude_config.base_url:
                client_kwargs["base_url"] = claude_config.base_url
            client = anthropic.Anthropic(**client_kwargs)
            response = await asyncio.to_thread(
                client.messages.create,
                model=claude_config.model,
                max_tokens=500,
                temperature=0.0,
                messages=[{"role": "user", "content": prompt}],
            )

            response_text = response.content[0].text.strip()
            # Try to parse JSON from response
            # Handle case where model wraps in ```json ... ```
            if response_text.startswith('```'):
                lines = response_text.split('\n')
                json_lines = [l for l in lines if not l.startswith('```')]
                response_text = '\n'.join(json_lines).strip()

            import json
            return json.loads(response_text)

        except Exception as e:
            logger.warning(f"AI page analysis failed: {e}")
            return None
