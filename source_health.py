"""In-memory diagnostics for external source fetches.

No network calls, persistent writes, or Telegram integration.
"""
from __future__ import annotations

from collections import defaultdict
from urllib.parse import urlparse


class SourceHealthMonitor:
    def __init__(self) -> None:
        self._stats = defaultdict(lambda: {
            "attempts": 0, "successes": 0, "failures": 0,
            "total_ms": 0.0, "max_ms": 0.0, "last_error": None,
        })

    @staticmethod
    def _source(url: str) -> str:
        parsed = urlparse(url)
        return parsed.hostname or "unknown-source"

    def record(self, url: str, duration_ms: float, error: Exception | None = None) -> None:
        source = self._source(url)
        stat = self._stats[source]
        elapsed = max(0.0, float(duration_ms))
        stat["attempts"] += 1
        stat["total_ms"] += elapsed
        stat["max_ms"] = max(stat["max_ms"], elapsed)
        if error is None:
            stat["successes"] += 1
            stat["last_error"] = None
        else:
            stat["failures"] += 1
            stat["last_error"] = type(error).__name__

    def snapshot(self) -> dict[str, dict]:
        return {
            source: {
                **stat,
                "average_ms": round(stat["total_ms"] / stat["attempts"], 1)
                if stat["attempts"] else 0.0,
                "total_ms": round(stat["total_ms"], 1),
                "max_ms": round(stat["max_ms"], 1),
            }
            for source, stat in sorted(self._stats.items())
        }

    def report_lines(self) -> list[str]:
        lines = ["تقرير صحة المصادر الخارجية:"]
        if not self._stats:
            return lines + ["لم تُسجّل محاولات جلب خلال هذا التشغيل."]
        for source, stat in self.snapshot().items():
            lines.append(
                f"{source}: محاولات={stat['attempts']}، نجاح={stat['successes']}، "
                f"فشل={stat['failures']}، متوسط الاستجابة={stat['average_ms']}ms، "
                f"أعلى استجابة={stat['max_ms']}ms"
                + (f"، آخر خطأ={stat['last_error']}" if stat["last_error"] else "")
            )
        return lines
