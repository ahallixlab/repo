"""G8 — Porte humaine (D9). L'humain approuve ou rejette l'ordre EXACT du Risk ; il ne peut ni créer, ni modifier, ni augmenter un ordre."""
from __future__ import annotations

from .messages import HumanDecision, HumanReviewRequest


class ApprovalProvider:
    def review(self, request: HumanReviewRequest) -> HumanDecision | None:  # None = en attente
        raise NotImplementedError


class AutoApprove(ApprovalProvider):
    """Mode AUTO : approbation automatique (traçable), la porte n'est de toute façon pas appelée."""
    def review(self, request):
        return HumanDecision(request.cycle_id, True, "AUTO", "auto-approbation", request.order_hash)


class CallbackApprovalProvider(ApprovalProvider):
    """Notebook/tests : fn(request) -> (approved: bool, comment: str). Le hachage de l'ordre examiné est repris de la requête."""
    def __init__(self, fn, reviewer: str = "etudiant"):
        self.fn, self.reviewer = fn, reviewer

    def review(self, request):
        approved, comment = self.fn(request)
        return HumanDecision(request.cycle_id, bool(approved), self.reviewer, comment, request.order_hash)


class QueueApprovalProvider(ApprovalProvider):
    """Le cycle reste en attente jusqu'à approve()/reject()."""
    def __init__(self, reviewer: str = "etudiant"):
        self.reviewer = reviewer
        self.pending: dict = {}

    def review(self, request):
        self.pending[request.cycle_id] = request
        return None

    def approve(self, cycle_id, comment=""):
        r = self.pending.pop(cycle_id); return HumanDecision(cycle_id, True, self.reviewer, comment, r.order_hash)

    def reject(self, cycle_id, comment=""):
        r = self.pending.pop(cycle_id); return HumanDecision(cycle_id, False, self.reviewer, comment, r.order_hash)
