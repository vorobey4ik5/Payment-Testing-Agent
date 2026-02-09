# models/test_result.py
from dataclasses import dataclass, field
from typing import Dict, Any, Optional, List
from datetime import datetime
import uuid
import json


@dataclass
class TestResult:
    """Результат одного тестового сценария"""

    method_id: int
    scenario_name: str
    request_body: Dict[str, Any]
    response_body: Dict[str, Any]
    status_code: int
    response_time_ms: float
    is_success: bool
    error_message: Optional[str] = None
    ai_analysis: Optional[Dict[str, Any]] = None
    redirect_validation: Optional[Dict[str, Any]] = None
    created_at: datetime = field(default_factory=datetime.now)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def to_dict(self) -> Dict[str, Any]:
        """Преобразование в словарь для сериализации"""
        return {
            "id": self.id,
            "method_id": self.method_id,
            "scenario_name": self.scenario_name,
            "request_body": self.request_body,
            "response_body": self.response_body,
            "status_code": self.status_code,
            "response_time_ms": self.response_time_ms,
            "is_success": self.is_success,
            "error_message": self.error_message,
            "ai_analysis": self.ai_analysis,
            "redirect_validation": self.redirect_validation,
            "created_at": self.created_at.isoformat()
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'TestResult':
        """Создание из словаря"""
        created_at = data.get('created_at')
        if isinstance(created_at, str):
            created_at = datetime.fromisoformat(created_at)

        return cls(
            id=data.get('id', str(uuid.uuid4())),
            method_id=data['method_id'],
            scenario_name=data['scenario_name'],
            request_body=data['request_body'],
            response_body=data['response_body'],
            status_code=data['status_code'],
            response_time_ms=data['response_time_ms'],
            is_success=data['is_success'],
            error_message=data.get('error_message'),
            ai_analysis=data.get('ai_analysis'),
            redirect_validation=data.get('redirect_validation'),
            created_at=created_at or datetime.now()
        )

    @property
    def severity(self) -> str:
        """Определение серьезности результата"""
        if self.is_success:
            return "ok"
        if self.status_code >= 500:
            return "critical"
        if self.status_code >= 400:
            return "warning"
        if self.response_time_ms > 5000:
            return "warning"
        return "error"


@dataclass
class TestReport:
    """Отчет о тестировании платежного метода"""

    method_id: int
    method_name: str
    method_type: str
    provider: Optional[str]
    total_tests: int
    passed: int
    failed: int
    avg_response_time_ms: float
    warnings: int = 0
    results: List[TestResult] = field(default_factory=list)
    # Дополнительная информация о методе
    method_alias: Optional[str] = None
    merchant_id: Optional[int] = None
    amount_min: Optional[float] = None
    amount_max: Optional[float] = None
    currency: Optional[str] = None
    fields: Optional[List[Dict[str, Any]]] = None
    field_validation: Optional[Dict[str, Any]] = None  # Результат валидации полей
    ai_summary: str = ""
    recommendations: List[str] = field(default_factory=list)
    overall_status: str = "unknown"  # ok, warning, critical
    created_at: datetime = field(default_factory=datetime.now)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))

    @property
    def success_rate(self) -> float:
        """Процент успешных тестов"""
        if self.total_tests == 0:
            return 0.0
        return (self.passed / self.total_tests) * 100

    @property
    def has_critical_issues(self) -> bool:
        """Есть ли критические проблемы"""
        return any(r.severity == "critical" for r in self.results)

    def to_dict(self) -> Dict[str, Any]:
        """Преобразование в словарь для сериализации"""
        return {
            "id": self.id,
            "method_id": self.method_id,
            "method_name": self.method_name,
            "method_alias": self.method_alias,
            "method_type": self.method_type,
            "provider": self.provider,
            "merchant_id": self.merchant_id,
            "amount_min": self.amount_min,
            "amount_max": self.amount_max,
            "currency": self.currency,
            "fields": self.fields,
            "field_validation": self.field_validation,
            "total_tests": self.total_tests,
            "passed": self.passed,
            "failed": self.failed,
            "success_rate": self.success_rate,
            "avg_response_time_ms": self.avg_response_time_ms,
            "overall_status": self.overall_status,
            "ai_summary": self.ai_summary,
            "recommendations": self.recommendations,
            "results": [r.to_dict() for r in self.results],
            "created_at": self.created_at.isoformat()
        }

    def to_json(self, indent: int = 2) -> str:
        """Преобразование в JSON строку"""
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)

    @classmethod
    def from_results(
        cls,
        method_id: int,
        method_name: str,
        method_type: str,
        provider: Optional[str],
        results: List[TestResult],
        ai_summary: str = "",
        recommendations: List[str] = None,
        method_alias: Optional[str] = None,
        merchant_id: Optional[int] = None,
        amount_min: Optional[float] = None,
        amount_max: Optional[float] = None,
        currency: Optional[str] = None,
        fields: Optional[List[Dict[str, Any]]] = None,
        field_validation: Optional[Dict[str, Any]] = None
    ) -> 'TestReport':
        """Создание отчета из списка результатов"""
        passed = sum(1 for r in results if r.is_success)
        failed = len(results) - passed
        avg_time = sum(float(r.response_time_ms) for r in results) / len(results) if results else 0

        # Определяем общий статус
        if any(r.severity == "critical" for r in results):
            overall_status = "critical"
        elif failed > 0 or any(r.severity == "warning" for r in results):
            overall_status = "warning"
        else:
            overall_status = "ok"

        return cls(
            method_id=method_id,
            method_name=method_name,
            method_type=method_type,
            provider=provider,
            total_tests=len(results),
            passed=passed,
            failed=failed,
            avg_response_time_ms=avg_time,
            results=results,
            method_alias=method_alias,
            merchant_id=merchant_id,
            amount_min=amount_min,
            amount_max=amount_max,
            currency=currency,
            fields=fields,
            field_validation=field_validation,
            ai_summary=ai_summary,
            recommendations=recommendations or [],
            overall_status=overall_status
        )


@dataclass
class BatchTestReport:
    """Отчет о тестировании нескольких платежных методов"""

    reports: List[TestReport]
    total_methods: int
    successful_methods: int
    created_at: datetime = field(default_factory=datetime.now)

    @property
    def failed_methods(self) -> int:
        return self.total_methods - self.successful_methods

    @property
    def overall_status(self) -> str:
        if any(r.overall_status == "critical" for r in self.reports):
            return "critical"
        if any(r.overall_status == "warning" for r in self.reports):
            return "warning"
        return "ok"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_methods": self.total_methods,
            "successful_methods": self.successful_methods,
            "failed_methods": self.failed_methods,
            "overall_status": self.overall_status,
            "reports": [r.to_dict() for r in self.reports],
            "created_at": self.created_at.isoformat()
        }
