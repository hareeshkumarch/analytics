from dataclasses import dataclass
from datetime import datetime

from app.domain.errors import BudgetExhaustedError


@dataclass(frozen=True, slots=True)
class RunSlots:
    since: datetime
    workspace_daily: int | None
    global_daily: int | None
    queue_limit: int

    def check_queue(self, queued: int) -> None:
        if queued >= self.queue_limit:
            raise BudgetExhaustedError(
                f"Global queue limit ({self.queue_limit} queued runs) reached."
            )

    def check_daily(self, workspace: int, total: int) -> None:
        if self.workspace_daily is not None and workspace >= self.workspace_daily:
            raise BudgetExhaustedError(
                f"This workspace reached its daily limit of {self.workspace_daily} questions.",
                remediation="Try again tomorrow or raise WORKSPACE_DAILY_RUN_LIMIT.",
            )
        if self.global_daily is not None and total >= self.global_daily:
            raise BudgetExhaustedError(
                f"All workspaces together reached the daily limit of {self.global_daily} questions.",
                remediation="Try again tomorrow or raise GLOBAL_DAILY_RUN_LIMIT.",
            )
