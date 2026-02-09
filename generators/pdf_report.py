# generators/pdf_report.py
import os
import logging
from datetime import datetime
from typing import Optional

from fpdf import FPDF

from models.test_result import TestReport

logger = logging.getLogger(__name__)


class PDFReportGenerator:
    """Генератор PDF отчетов о тестировании платежных методов"""

    HEADER_TEXT = "Payment Testing Agent - Test Report"

    # Цвета
    COLOR_OK = (40, 167, 69)        # Зеленый
    COLOR_FAIL = (220, 53, 69)      # Красный
    COLOR_HEADER_BG = (230, 230, 230)  # Светло-серый фон секций
    COLOR_TEXT = (51, 51, 51)       # Темно-серый текст
    COLOR_LABEL = (80, 80, 80)      # Серый для меток
    COLOR_WARNING = (255, 165, 0)   # Оранжевый для предупреждений

    # Имя шрифта (после регистрации)
    FONT_NAME = "DejaVu"

    def __init__(self, output_dir: str = "."):
        self.output_dir = output_dir

    def _setup_fonts(self, pdf: FPDF) -> None:
        """Настройка Unicode шрифтов с поддержкой кириллицы"""
        font_registered = False

        # Пути к системным шрифтам Windows (regular, bold)
        win_fonts = os.path.join(os.environ.get('WINDIR', 'C:\\Windows'), 'Fonts')
        font_candidates = [
            ("DejaVu", "DejaVuSans.ttf", "DejaVuSans-Bold.ttf"),
            ("Arial", "arial.ttf", "arialbd.ttf"),
            ("SegoeUI", "segoeui.ttf", "segoeuib.ttf"),
        ]

        for font_name, regular_file, bold_file in font_candidates:
            regular_path = os.path.join(win_fonts, regular_file)
            bold_path = os.path.join(win_fonts, bold_file)
            if os.path.isfile(regular_path):
                try:
                    pdf.add_font(font_name, "", regular_path)
                    # Bold: используем bold файл если есть, иначе тот же regular
                    if os.path.isfile(bold_path):
                        pdf.add_font(font_name, "B", bold_path)
                    else:
                        pdf.add_font(font_name, "B", regular_path)
                    self.FONT_NAME = font_name
                    font_registered = True
                    break
                except Exception:
                    continue

        if not font_registered:
            # Fallback: используем встроенный Helvetica (без кириллицы)
            self.FONT_NAME = "Helvetica"
            logger.warning("Unicode шрифт не найден, используется Helvetica (без кириллицы)")

    def generate(self, report: TestReport, user_id: Optional[str] = None,
                 geo_profile: Optional[str] = None,
                 transaction_type: Optional[str] = None) -> str:
        """Генерация PDF отчета. Возвращает путь к файлу.

        Args:
            report: Отчет о тестировании
            user_id: ID пользователя
            geo_profile: Гео-профиль пользователя
            transaction_type: Тип транзакции ("payment" или "withdraw")
        """
        pdf = FPDF()
        pdf.set_auto_page_break(auto=True, margin=20)
        self._setup_fonts(pdf)
        pdf.add_page()

        self._add_header(pdf)
        self._add_title(pdf, report)
        self._add_method_info(pdf, report, user_id, geo_profile)
        self._add_results_summary(pdf, report)
        self._add_transaction_details(pdf, report)
        self._add_conclusion(pdf, report)

        # Сохраняем файл с указанием типа транзакции
        type_suffix = f"_{transaction_type}" if transaction_type else ""
        filename = f"test_report{type_suffix}_{report.method_id}.pdf"
        filepath = os.path.join(self.output_dir, filename)
        pdf.output(filepath)

        logger.info(f"PDF отчет сгенерирован: {filepath}")
        return filepath

    def _add_header(self, pdf: FPDF) -> None:
        """Заголовок страницы (повторяется на каждой странице через header)"""
        pdf.set_font(self.FONT_NAME, "B", 14)
        pdf.set_text_color(*self.COLOR_TEXT)
        pdf.cell(0, 10, self.HEADER_TEXT, align="C", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(5)

    def _add_title(self, pdf: FPDF, report: TestReport) -> None:
        """Заголовок отчета"""
        pdf.set_font(self.FONT_NAME, "B", 18)
        pdf.set_text_color(0, 0, 0)
        pdf.cell(0, 12, f"Test Report: Payment Method ID {report.method_id}",
                 align="C", new_x="LMARGIN", new_y="NEXT")

        pdf.set_font(self.FONT_NAME, "", 10)
        pdf.set_text_color(*self.COLOR_LABEL)
        pdf.cell(0, 6, f"Generated: {report.created_at.strftime('%Y-%m-%d %H:%M:%S')}",
                 align="C", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(10)

    def _add_section_header(self, pdf: FPDF, title: str) -> None:
        """Заголовок секции с серым фоном"""
        pdf.set_fill_color(*self.COLOR_HEADER_BG)
        pdf.set_font(self.FONT_NAME, "B", 12)
        pdf.set_text_color(0, 0, 0)
        pdf.cell(0, 8, f"  {title}", fill=True, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(4)

    def _add_info_row(self, pdf: FPDF, label: str, value: str,
                      indent: float = 10, label_width: float = 45) -> None:
        """Строка с меткой и значением"""
        pdf.set_font(self.FONT_NAME, "B", 10)
        pdf.set_text_color(*self.COLOR_LABEL)
        pdf.set_x(indent)
        pdf.cell(label_width, 6, f"{label}:", new_x="END")

        pdf.set_font(self.FONT_NAME, "", 10)
        pdf.set_text_color(*self.COLOR_TEXT)
        # Используем multi_cell для длинных значений с переносом
        remaining_width = pdf.w - pdf.get_x() - pdf.r_margin
        pdf.multi_cell(remaining_width, 6, value)

    def _add_ps_message_row(self, pdf: FPDF, message: str,
                            indent: float = 20, label_width: float = 40) -> None:
        """Строка PS Message с поддержкой переноса длинных сообщений"""
        self._add_info_row(pdf, "PS Message", message,
                           indent=indent, label_width=label_width)

    def _add_method_info(self, pdf: FPDF, report: TestReport,
                         user_id: Optional[str], geo_profile: Optional[str]) -> None:
        """Секция информации о методе"""
        self._add_section_header(pdf, "METHOD INFORMATION")

        self._add_info_row(pdf, "ID", str(report.method_id))
        self._add_info_row(pdf, "Name", report.method_name)
        self._add_info_row(pdf, "Alias", report.method_alias or "N/A")
        self._add_info_row(pdf, "Merchant ID", str(report.merchant_id) if report.merchant_id else "N/A")

        # Валюта
        currency_display = report.currency or "N/A"
        currency_names = {
            "PHP": "Philippine Peso", "INR": "Indian Rupee", "BRL": "Brazilian Real",
            "SGD": "Singapore Dollar", "MYR": "Malaysian Ringgit", "ARS": "Argentine Peso",
            "KRW": "South Korean Won", "JPY": "Japanese Yen", "VES": "Venezuelan Bolivar",
            "BDT": "Bangladeshi Taka", "COP": "Colombian Peso", "RUB": "Russian Ruble",
            "USD": "US Dollar", "EUR": "Euro",
        }
        if report.currency and report.currency in currency_names:
            currency_display = f"{report.currency} ({currency_names[report.currency]})"
        self._add_info_row(pdf, "Currency", currency_display)

        # Лимиты
        if report.amount_min is not None or report.amount_max is not None:
            min_str = f"{report.amount_min:,.2f}" if report.amount_min else "N/A"
            max_str = f"{report.amount_max:,.2f}" if report.amount_max else "N/A"
            self._add_info_row(pdf, "Limits", f"{min_str} - {max_str} {report.currency or ''}")

        # Fields
        fields_display = "None"
        if report.fields:
            field_names = []
            for f in report.fields:
                if isinstance(f, dict):
                    field_names.append(f.get('name', f.get('key', 'unknown')))
            fields_display = ", ".join(field_names) if field_names else "None"
        self._add_info_row(pdf, "Fields", fields_display)

        # User ID
        if user_id:
            user_display = user_id
            if geo_profile:
                user_display = f"{user_id} ({geo_profile} profile)"
            self._add_info_row(pdf, "User ID", user_display)

        pdf.ln(6)

    def _add_results_summary(self, pdf: FPDF, report: TestReport) -> None:
        """Секция сводки результатов"""
        self._add_section_header(pdf, "TEST RESULTS SUMMARY")

        self._add_info_row(pdf, "Total Tests", str(report.total_tests))
        self._add_info_row(pdf, "Passed", str(report.passed))
        self._add_info_row(pdf, "Failed", str(report.failed))

        # Warnings (для withdrawal отчетов)
        warnings_count = getattr(report, 'warnings', 0)
        if warnings_count > 0:
            self._add_info_row(pdf, "Warnings", str(warnings_count))

        self._add_info_row(pdf, "Success Rate", f"{report.success_rate:.1f}%")
        self._add_info_row(pdf, "Avg Response Time", f"{report.avg_response_time_ms:.0f}ms")

        # Overall Status с цветом
        status_text = report.overall_status.upper()
        pdf.set_font(self.FONT_NAME, "B", 10)
        pdf.set_text_color(*self.COLOR_LABEL)
        pdf.set_x(10)
        pdf.cell(45, 6, "Overall Status:", new_x="END")

        if report.overall_status == "ok":
            pdf.set_text_color(*self.COLOR_OK)
        elif report.overall_status == "critical":
            pdf.set_text_color(*self.COLOR_FAIL)
        else:
            pdf.set_text_color(255, 165, 0)  # Orange for warning

        pdf.set_font(self.FONT_NAME, "B", 10)
        pdf.cell(0, 6, status_text, new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(*self.COLOR_TEXT)
        pdf.ln(6)

    def _add_transaction_details(self, pdf: FPDF, report: TestReport) -> None:
        """Секция деталей транзакций"""
        self._add_section_header(pdf, "TRANSACTION DETAILS")

        for i, result in enumerate(report.results, 1):
            # Проверяем нужна ли новая страница
            if pdf.get_y() > 230:
                pdf.add_page()
                self._add_header(pdf)

            # Заголовок теста
            scenario_display = result.scenario_name
            amount = result.request_body.get('amount', '')
            currency = report.currency or ''
            if amount:
                scenario_display = f"{result.scenario_name} ({amount} {currency})"

            pdf.set_font(self.FONT_NAME, "B", 11)
            pdf.set_text_color(0, 0, 0)
            pdf.cell(0, 7, f"{i}. {scenario_display}", new_x="LMARGIN", new_y="NEXT")

            # Статус [OK] / [WARNING] / [FAIL]
            is_warning = getattr(result, 'is_warning', False)
            warning_message = getattr(result, 'warning_message', None)

            if is_warning:
                pdf.set_text_color(255, 165, 0)  # Orange for warning
                status_label = "[WARNING]"
                status_msg = warning_message or "Transaction completed with warning"
            elif result.is_success:
                pdf.set_text_color(*self.COLOR_OK)
                status_label = "[OK]"
                status_msg = "Transaction created successfully"
            else:
                pdf.set_text_color(*self.COLOR_FAIL)
                status_label = "[FAIL]"
                status_msg = result.error_message or "Transaction failed"

            pdf.set_font(self.FONT_NAME, "B", 10)
            pdf.set_x(10)
            pdf.cell(15, 6, status_label, new_x="END")
            pdf.set_font(self.FONT_NAME, "", 10)
            remaining_width = pdf.w - pdf.get_x() - pdf.r_margin
            pdf.multi_cell(remaining_width, 6, status_msg)
            pdf.set_text_color(*self.COLOR_TEXT)

            # Детали транзакции
            detail_indent = 20
            detail_label_width = 40

            self._add_info_row(pdf, "Amount", f"{amount} {currency}",
                               indent=detail_indent, label_width=detail_label_width)
            self._add_info_row(pdf, "HTTP Status", str(result.status_code),
                               indent=detail_indent, label_width=detail_label_width)
            self._add_info_row(pdf, "Response Time", f"{result.response_time_ms:.0f}ms",
                               indent=detail_indent, label_width=detail_label_width)

            # Данные из transaction_requests
            tr_data = result.response_body.get('_transaction_request', {})
            if tr_data:
                endpoint = tr_data.get('endpoint', '')
                if endpoint:
                    self._add_info_row(pdf, "Endpoint", endpoint,
                                       indent=detail_indent, label_width=detail_label_width)

                ps_response = tr_data.get('response', {})
                if ps_response and isinstance(ps_response, dict):
                    self._add_ps_details(pdf, ps_response, detail_indent, detail_label_width)

                tx_status = tr_data.get('transaction_status')
                if tx_status:
                    self._add_info_row(pdf, "Transaction Status", str(tx_status),
                                       indent=detail_indent, label_width=detail_label_width)

            # Redirect page validation
            redirect_data = result.redirect_validation if hasattr(result, 'redirect_validation') else None
            if redirect_data and isinstance(redirect_data, dict) and redirect_data.get('was_validated'):
                self._add_redirect_validation(pdf, redirect_data, detail_indent, detail_label_width)

            pdf.ln(4)

    def _add_ps_details(self, pdf: FPDF, ps_response: dict,
                        indent: float, label_width: float) -> None:
        """Детали ответа платежной системы"""
        # Формат 1: cobranto/p2p
        if 'status' in ps_response and 'status_code' in ps_response:
            self._add_info_row(pdf, "PS Status", str(ps_response.get('status', 'N/A')),
                               indent=indent, label_width=label_width)
            self._add_info_row(pdf, "PS Status Code", str(ps_response.get('status_code', 'N/A')),
                               indent=indent, label_width=label_width)
            ps_id = ps_response.get('id')
            if ps_id:
                self._add_info_row(pdf, "PS Transaction ID", str(ps_id),
                                   indent=indent, label_width=label_width)

        # Формат 2: epicpay — {"status": N, "msg": "...", "d": {...}} (числовой status + msg, без code)
        elif 'status' in ps_response and 'msg' in ps_response and 'code' not in ps_response:
            status = ps_response.get('status')
            msg = ps_response.get('msg', 'N/A')
            status_display = "SUCCESS" if status == 0 else f"ERROR (status={status})"
            self._add_info_row(pdf, "PS Status", status_display,
                               indent=indent, label_width=label_width)
            self._add_info_row(pdf, "PS Message", str(msg),
                               indent=indent, label_width=label_width)

        # Формат 3: flashpay/eaglepay
        elif 'code' in ps_response and 'msg' in ps_response:
            code = ps_response.get('code')
            msg = ps_response.get('msg', 'N/A')
            status = "SUCCESS" if code == 0 else f"ERROR (code={code})"
            self._add_info_row(pdf, "PS Status", status,
                               indent=indent, label_width=label_width)
            self._add_info_row(pdf, "PS Message", str(msg),
                               indent=indent, label_width=label_width)

            data = ps_response.get('data', {})
            if data and isinstance(data, dict):
                order_id = data.get('payOrderId') or data.get('mchOrderNo')
                if order_id:
                    self._add_info_row(pdf, "PS Order ID", str(order_id),
                                       indent=indent, label_width=label_width)
                order_state = data.get('orderState')
                if order_state is not None:
                    state_map = {0: 'created', 1: 'pending', 2: 'success', 3: 'failed'}
                    self._add_info_row(pdf, "PS Order State",
                                       state_map.get(order_state, str(order_state)),
                                       indent=indent, label_width=label_width)
                pay_type = data.get('payDataType')
                if pay_type:
                    self._add_info_row(pdf, "Pay Type", str(pay_type),
                                       indent=indent, label_width=label_width)

        # Формат 3: универсальный (generic)
        else:
            for key in ['transactionId', 'transaction_id', 'orderId', 'order_id', 'id']:
                if key in ps_response:
                    self._add_info_row(pdf, "PS ID", str(ps_response[key]),
                                       indent=indent, label_width=label_width)
                    break

            for key in ['status', 'state', 'result']:
                if key in ps_response:
                    self._add_info_row(pdf, "PS Status", str(ps_response[key]),
                                       indent=indent, label_width=label_width)
                    break

            for key in ['message', 'msg', 'error', 'errorMessage', 'error_message']:
                if key in ps_response and ps_response[key]:
                    self._add_ps_message_row(pdf, str(ps_response[key]),
                                             indent=indent, label_width=label_width)
                    break

    def _add_redirect_validation(self, pdf: FPDF, rd: dict,
                                    indent: float, label_width: float) -> None:
        """Section for redirect page validation results"""
        pdf.ln(2)
        pdf.set_font(self.FONT_NAME, "B", 10)
        pdf.set_text_color(0, 0, 0)
        pdf.set_x(indent)
        pdf.cell(0, 6, "Redirect Page Validation:", new_x="LMARGIN", new_y="NEXT")

        # URL
        url = rd.get('url', '')
        if url:
            display_url = url[:80] + "..." if len(url) > 80 else url
            self._add_info_row(pdf, "URL", display_url, indent=indent, label_width=label_width)

        # HTTP Status
        http_status = rd.get('http_status')
        if http_status is not None:
            self._add_info_row(pdf, "HTTP Status", str(http_status),
                               indent=indent, label_width=label_width)

        # Page Title
        title = rd.get('page_title')
        if title:
            self._add_info_row(pdf, "Page Title", title[:80],
                               indent=indent, label_width=label_width)

        # Load Time
        load_time = rd.get('load_time_ms', 0)
        if load_time:
            self._add_info_row(pdf, "Load Time", f"{load_time:.0f}ms",
                               indent=indent, label_width=label_width)

        # Status: OK or errors
        is_ok = rd.get('is_page_ok', False)
        pdf.set_font(self.FONT_NAME, "B", 10)
        pdf.set_text_color(*self.COLOR_LABEL)
        pdf.set_x(indent)
        pdf.cell(label_width, 6, "Page Status:", new_x="END")

        if is_ok:
            pdf.set_text_color(*self.COLOR_OK)
            pdf.set_font(self.FONT_NAME, "B", 10)
            pdf.cell(0, 6, "OK", new_x="LMARGIN", new_y="NEXT")
        else:
            pdf.set_text_color(*self.COLOR_FAIL)
            pdf.set_font(self.FONT_NAME, "B", 10)
            pdf.cell(0, 6, "ISSUES DETECTED", new_x="LMARGIN", new_y="NEXT")

            # List detected errors
            errors = rd.get('detected_errors', [])
            pdf.set_font(self.FONT_NAME, "", 9)
            pdf.set_text_color(*self.COLOR_TEXT)
            for error in errors[:5]:
                pdf.set_x(indent + 5)
                pdf.multi_cell(pdf.w - indent - 5 - pdf.r_margin, 5,
                               f"- {error[:120]}")

        pdf.set_text_color(*self.COLOR_TEXT)

        # AI analysis summary (full text with word wrap)
        ai = rd.get('ai_analysis')
        if ai and isinstance(ai, dict):
            summary = ai.get('summary', '')
            page_type = ai.get('page_type', '')
            if summary:
                pdf.set_font(self.FONT_NAME, "B", 10)
                pdf.set_text_color(*self.COLOR_LABEL)
                pdf.set_x(indent)
                pdf.cell(label_width, 6, "AI Analysis:", new_x="LMARGIN", new_y="NEXT")

                pdf.set_font(self.FONT_NAME, "", 9)
                pdf.set_text_color(*self.COLOR_TEXT)
                pdf.set_x(indent)
                full_summary = f"[{page_type}] {summary}"
                pdf.multi_cell(pdf.w - indent - pdf.r_margin, 5, full_summary)

        # Embed screenshot (optimized size for mobile screenshots)
        screenshot_path = rd.get('screenshot_path')
        if screenshot_path and os.path.isfile(screenshot_path):
            # Check if we need a new page for the screenshot
            if pdf.get_y() > 160:
                pdf.add_page()
                self._add_header(pdf)

            pdf.set_font(self.FONT_NAME, "", 9)
            pdf.set_text_color(*self.COLOR_LABEL)
            pdf.set_x(indent)
            pdf.cell(0, 5, "Screenshot:", new_x="LMARGIN", new_y="NEXT")

            try:
                # Mobile screenshot: use fixed width ~45% of page, centered
                # This provides optimal readability for mobile screenshots
                page_content_width = pdf.w - pdf.l_margin - pdf.r_margin
                img_width = page_content_width * 0.45  # 45% of content width
                # Center the image
                x_pos = pdf.l_margin + (page_content_width - img_width) / 2
                pdf.image(screenshot_path, x=x_pos, w=img_width)
            except Exception as img_err:
                pdf.set_x(indent)
                pdf.cell(0, 5, f"(screenshot not available: {img_err})",
                         new_x="LMARGIN", new_y="NEXT")

        pdf.set_text_color(*self.COLOR_TEXT)

    def _add_conclusion(self, pdf: FPDF, report: TestReport) -> None:
        """Секция заключения"""
        if pdf.get_y() > 240:
            pdf.add_page()
            self._add_header(pdf)

        self._add_section_header(pdf, "CONCLUSION")

        # AI Summary или автогенерация
        if report.ai_summary:
            conclusion_text = report.ai_summary
        else:
            conclusion_text = self._generate_conclusion(report)

        pdf.set_font(self.FONT_NAME, "", 10)
        pdf.set_text_color(*self.COLOR_TEXT)
        pdf.set_x(10)
        pdf.multi_cell(0, 5, conclusion_text)

        # Детальное описание результатов тестов (только если нет AI summary,
        # т.к. AI summary уже содержит анализ по каждому тесту)
        if not report.ai_summary:
            self._add_test_analysis(pdf, report)

        # Рекомендации
        if report.recommendations:
            pdf.ln(4)
            for rec in report.recommendations:
                pdf.set_x(10)
                pdf.multi_cell(0, 5, f"- {rec}")

    def _add_test_analysis(self, pdf: FPDF, report: TestReport) -> None:
        """Детальный анализ каждого теста с PS Message"""
        if not report.results:
            return

        pdf.ln(4)
        pdf.set_font(self.FONT_NAME, "B", 10)
        pdf.set_text_color(*self.COLOR_TEXT)
        pdf.set_x(10)
        pdf.cell(0, 6, "Результаты по тестам:", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)

        for i, result in enumerate(report.results, 1):
            if pdf.get_y() > 260:
                pdf.add_page()
                self._add_header(pdf)

            amount = result.request_body.get('amount', 'N/A')
            currency = report.currency or ''

            # Извлекаем PS Message из transaction_request
            ps_message = self._extract_ps_message(result)
            tx_status = self._extract_tx_status(result)

            # Формируем описание
            analysis = self._build_test_analysis(
                i, result, amount, currency, ps_message, tx_status, report
            )

            pdf.set_font(self.FONT_NAME, "", 10)
            pdf.set_text_color(*self.COLOR_TEXT)
            pdf.set_x(10)
            pdf.multi_cell(0, 5, analysis)
            pdf.ln(1)

    def _extract_ps_message(self, result) -> str:
        """Извлечение PS Message из ответа транзакции"""
        tr_data = result.response_body.get('_transaction_request', {})
        ps_response = tr_data.get('response', {})

        if not ps_response or not isinstance(ps_response, dict):
            return ""

        # Формат 2: flashpay/eaglepay
        if 'code' in ps_response and 'msg' in ps_response:
            return str(ps_response.get('msg', ''))

        # Формат 1: cobranto/p2p
        if 'status' in ps_response and 'status_code' in ps_response:
            return str(ps_response.get('status', ''))

        # Generic
        for key in ['message', 'msg', 'error', 'errorMessage', 'error_message']:
            if key in ps_response and ps_response[key]:
                return str(ps_response[key])

        return ""

    def _extract_tx_status(self, result) -> str:
        """Извлечение статуса транзакции"""
        tr_data = result.response_body.get('_transaction_request', {})
        return str(tr_data.get('transaction_status', ''))

    def _build_test_analysis(self, num: int, result, amount, currency: str,
                             ps_message: str, tx_status: str, report) -> str:
        """Построение текстового описания результата теста"""
        scenario = result.scenario_name

        if result.is_success:
            line = f"Тест {num} ({scenario}, {amount} {currency}): "
            line += "Транзакция успешно создана."
            if ps_message:
                line += f" PS: {ps_message}."
            return line

        # Для failed тестов -- более детальный анализ
        line = f"Тест {num} ({scenario}, {amount} {currency}): "

        if tx_status == 'declined' and ps_message:
            line += f"ПС отклонила — {ps_message}."

            # Анализ расхождения лимитов
            ps_msg_lower = ps_message.lower()
            if 'minimum' in ps_msg_lower or 'less than' in ps_msg_lower:
                if report.amount_min is not None:
                    line += (f" Расхождение лимитов: "
                             f"БД разрешает от {report.amount_min} {currency}, "
                             f"но ПС требует больше.")
            elif 'maximum' in ps_msg_lower or 'greater than' in ps_msg_lower or 'exceed' in ps_msg_lower:
                if report.amount_max is not None:
                    line += (f" Расхождение лимитов: "
                             f"БД разрешает до {report.amount_max} {currency}, "
                             f"но ПС требует меньше.")
            elif 'busy' in ps_msg_lower or 'failure' in ps_msg_lower or 'unavailable' in ps_msg_lower:
                line += " Шлюз недоступен или перегружен."
            elif 'insufficient' in ps_msg_lower or 'balance' in ps_msg_lower:
                line += " Недостаточно средств на счете."

        elif tx_status == 'declined':
            line += "ПС отклонила транзакцию."
            if result.error_message:
                line += f" Ошибка: {result.error_message}"
        elif result.error_message:
            line += f"Ошибка: {result.error_message}"
        else:
            line += "Транзакция не выполнена."

        return line

    def _generate_conclusion(self, report: TestReport) -> str:
        """Генерация заключения если AI summary недоступен"""
        method_desc = f"{report.method_id} ({report.method_name})"

        if report.overall_status == "ok":
            status_text = "is working correctly"
        elif report.overall_status == "warning":
            status_text = "has minor issues"
        else:
            status_text = "has critical issues"

        lines = [f"Payment method {method_desc} {status_text}:"]

        for result in report.results:
            amount = result.request_body.get('amount', 'N/A')
            currency = report.currency or ''
            if result.is_success:
                lines.append(f"- {result.scenario_name} ({amount} {currency}) - transaction created successfully")
            else:
                error = result.error_message or "failed"
                lines.append(f"- {result.scenario_name} ({amount} {currency}) - {error}")

        avg_time = report.avg_response_time_ms
        if avg_time < 1000:
            lines.append(f"- Response time within normal range (~{avg_time:.0f}ms)")
        elif avg_time < 3000:
            lines.append(f"- Response time acceptable (~{avg_time:.0f}ms)")
        else:
            lines.append(f"- Response time elevated (~{avg_time:.0f}ms) - needs investigation")

        return "\n".join(lines)
