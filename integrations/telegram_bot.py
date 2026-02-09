# integrations/telegram_bot.py
import aiohttp
import json
import logging
from typing import Optional, Dict, Any
from datetime import datetime

from config.settings import telegram_config
from models.test_result import TestReport, BatchTestReport

logger = logging.getLogger(__name__)


class TelegramReporter:
    """Telegram бот для отправки отчетов о тестировании"""

    TELEGRAM_API_URL = "https://api.telegram.org/bot{token}/{method}"

    # Эмодзи для статусов
    STATUS_EMOJI = {
        "ok": "✅",
        "warning": "⚠️",
        "critical": "🔴",
        "unknown": "❓"
    }

    def __init__(
        self,
        token: Optional[str] = None,
        chat_id: Optional[str] = None,
        enabled: Optional[bool] = None
    ):
        self.token = token or telegram_config.bot_token
        self.chat_id = chat_id or telegram_config.chat_id

        if enabled is not None:
            self.enabled = enabled
        else:
            self.enabled = telegram_config.enabled

        self.session: Optional[aiohttp.ClientSession] = None

    async def __aenter__(self):
        await self._ensure_session()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()

    async def _ensure_session(self) -> None:
        """Создание сессии если нужно"""
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession()

    async def close(self) -> None:
        """Закрытие сессии"""
        if self.session and not self.session.closed:
            await self.session.close()

    def _get_url(self, method: str) -> str:
        """Получение URL для метода API"""
        return self.TELEGRAM_API_URL.format(token=self.token, method=method)

    async def send_message(
        self,
        text: str,
        parse_mode: str = "Markdown",
        disable_notification: bool = False
    ) -> bool:
        """Отправка текстового сообщения"""
        if not self.enabled:
            logger.debug("Telegram отключен, сообщение не отправлено")
            return False

        if not self.token or not self.chat_id:
            logger.warning("Telegram не настроен (отсутствует token или chat_id)")
            return False

        await self._ensure_session()

        try:
            url = self._get_url("sendMessage")
            payload = {
                "chat_id": self.chat_id,
                "text": text,
                "parse_mode": parse_mode,
                "disable_notification": disable_notification
            }

            async with self.session.post(url, json=payload) as response:
                if response.status == 200:
                    logger.info("Сообщение отправлено в Telegram")
                    return True
                else:
                    error = await response.text()
                    logger.error(f"Ошибка отправки в Telegram: {error}")
                    return False

        except Exception as e:
            logger.error(f"Ошибка отправки в Telegram: {e}")
            return False

    async def send_file(
        self,
        file_path: str,
        caption: Optional[str] = None,
        parse_mode: Optional[str] = "Markdown"
    ) -> bool:
        """Отправка файла с диска (PDF, JSON и др.)"""
        if not self.enabled:
            logger.debug("Telegram отключен, файл не отправлен")
            return False

        if not self.token or not self.chat_id:
            logger.warning("Telegram не настроен (отсутствует token или chat_id)")
            return False

        import os
        if not os.path.isfile(file_path):
            logger.error(f"Файл не найден: {file_path}")
            return False

        await self._ensure_session()

        try:
            url = self._get_url("sendDocument")
            filename = os.path.basename(file_path)

            with open(file_path, "rb") as f:
                file_data = f.read()

            form = aiohttp.FormData()
            form.add_field("chat_id", self.chat_id)
            form.add_field(
                "document",
                file_data,
                filename=filename,
                content_type="application/octet-stream"
            )
            if caption:
                form.add_field("caption", caption)
                if parse_mode:
                    form.add_field("parse_mode", parse_mode)

            async with self.session.post(url, data=form) as response:
                if response.status == 200:
                    logger.info(f"Файл {filename} отправлен в Telegram")
                    return True
                else:
                    error = await response.text()
                    logger.error(f"Ошибка отправки файла в Telegram: {error}")
                    return False

        except Exception as e:
            logger.error(f"Ошибка отправки файла в Telegram: {e}")
            return False

    async def send_document(
        self,
        content: str,
        filename: str,
        caption: Optional[str] = None
    ) -> bool:
        """Отправка документа (JSON отчет)"""
        if not self.enabled:
            return False

        if not self.token or not self.chat_id:
            return False

        await self._ensure_session()

        try:
            url = self._get_url("sendDocument")

            # Создаем form data с файлом
            form = aiohttp.FormData()
            form.add_field("chat_id", self.chat_id)
            form.add_field(
                "document",
                content.encode("utf-8"),
                filename=filename,
                content_type="application/json"
            )
            if caption:
                form.add_field("caption", caption)

            async with self.session.post(url, data=form) as response:
                if response.status == 200:
                    logger.info(f"Документ {filename} отправлен в Telegram")
                    return True
                else:
                    error = await response.text()
                    logger.error(f"Ошибка отправки документа: {error}")
                    return False

        except Exception as e:
            logger.error(f"Ошибка отправки документа: {e}")
            return False

    async def send_report(self, report: TestReport) -> bool:
        """Отправка отчета о тестировании"""
        message = self.format_report(report)
        success = await self.send_message(message)

        # Если критические проблемы - отправляем полный JSON отчет
        if report.has_critical_issues:
            await self.send_document(
                content=report.to_json(),
                filename=f"report_{report.method_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
                caption="Детальный отчет (критические проблемы)"
            )

        return success

    async def send_batch_report(self, report: BatchTestReport) -> bool:
        """Отправка отчета о пакетном тестировании"""
        message = self.format_batch_report(report)
        success = await self.send_message(message)

        # Полный отчет как документ
        await self.send_document(
            content=json.dumps(report.to_dict(), indent=2, ensure_ascii=False),
            filename=f"batch_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
            caption="Полный отчет пакетного тестирования"
        )

        return success

    async def send_alert(
        self,
        message: str,
        severity: str = "warning"
    ) -> bool:
        """Отправка алерта"""
        emoji = self.STATUS_EMOJI.get(severity, "❗")
        alert_message = f"{emoji} *ALERT*\n\n{message}"
        return await self.send_message(alert_message, disable_notification=False)

    def format_report(self, report: TestReport) -> str:
        """Форматирование отчета в Markdown"""
        emoji = self.STATUS_EMOJI.get(report.overall_status, "❓")

        lines = [
            f"{emoji} *Отчет тестирования платежного метода*",
            "",
            f"*Метод:* {report.method_name}",
            f"*Тип:* {report.method_type}",
            f"*Провайдер:* {report.provider or 'N/A'}",
            "",
            "📊 *Результаты:*",
            f"• Всего тестов: {report.total_tests}",
            f"• Успешных: {report.passed} ✅",
            f"• Неудачных: {report.failed} ❌",
            f"• Успешность: {report.success_rate:.1f}%",
            f"• Среднее время: {report.avg_response_time_ms:.0f}ms",
            "",
        ]

        if report.ai_summary:
            lines.extend([
                "📝 *Резюме:*",
                report.ai_summary,
                ""
            ])

        if report.recommendations:
            lines.append("💡 *Рекомендации:*")
            for rec in report.recommendations[:3]:
                lines.append(f"• {rec}")
            lines.append("")

        lines.append(f"🕐 _{report.created_at.strftime('%Y-%m-%d %H:%M:%S')}_")

        return "\n".join(lines)

    def format_batch_report(self, report: BatchTestReport) -> str:
        """Форматирование пакетного отчета"""
        emoji = self.STATUS_EMOJI.get(report.overall_status, "❓")

        lines = [
            f"{emoji} *Пакетный отчет тестирования*",
            "",
            f"*Всего методов:* {report.total_methods}",
            f"*Успешных:* {report.successful_methods} ✅",
            f"*С проблемами:* {report.failed_methods} ❌",
            "",
            "📋 *Детализация:*"
        ]

        for r in report.reports:
            status_emoji = self.STATUS_EMOJI.get(r.overall_status, "❓")
            lines.append(
                f"• {status_emoji} {r.method_name}: {r.success_rate:.0f}% ({r.passed}/{r.total_tests})"
            )

        lines.extend([
            "",
            f"🕐 _{report.created_at.strftime('%Y-%m-%d %H:%M:%S')}_"
        ])

        return "\n".join(lines)


# Для обратной совместимости с существующим кодом
class TelegramBot(TelegramReporter):
    """Алиас для обратной совместимости"""

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        if config:
            super().__init__(
                token=config.get("bot_token"),
                chat_id=config.get("chat_id"),
                enabled=config.get("enabled", False)
            )
        else:
            super().__init__()
