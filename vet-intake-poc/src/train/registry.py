"""Model registry guard. Stage 'candidate' is recorded as a tag and alias on the model version (MLflow stages are deprecated).

Promotion needs two tags: gates_passed = "true" and clinical_approval = <approver id>. `promote` is the only promotion path in the PoC; in
production the same rule is enforced by registry permissions in managed MLflow plus an approval workflow, because a client library cannot
stop someone who writes tags directly.
"""
from __future__ import annotations

from mlflow import MlflowClient

from .common import LABEL_SOURCE


class PromotionRefused(Exception):
    def __init__(self, reasons: list[str]):
        self.reasons = reasons
        super().__init__("promotion refused: " + "; ".join(reasons))


def client(uri: str) -> MlflowClient:
    return MlflowClient(tracking_uri=uri, registry_uri=uri)


def register_candidate(c: MlflowClient, name: str, run_id: str) -> str:
    try:
        c.create_registered_model(name)
    except Exception:
        pass                                                         # already exists
    src = c.get_run(run_id).info.artifact_uri
    mv = c.create_model_version(name, source=src, run_id=run_id, tags={"label_source": LABEL_SOURCE, "stage": "candidate"})
    c.set_registered_model_alias(name, "candidate", mv.version)
    return mv.version


def set_gate_tags(c: MlflowClient, name: str, version: str, tags: dict[str, str]) -> None:
    for k, v in tags.items():
        c.set_model_version_tag(name, version, k, v)


def promote(c: MlflowClient, name: str, version: str, to: str = "production") -> None:
    tags = c.get_model_version(name, version).tags
    reasons = []
    if tags.get("gates_passed") != "true":
        reasons.append("tag gates_passed is " + ("missing" if "gates_passed" not in tags else f"'{tags['gates_passed']}', not 'true'"))
    if not tags.get("clinical_approval", "").strip():
        reasons.append("tag clinical_approval is missing")
    if reasons:
        raise PromotionRefused(reasons)
    c.set_model_version_tag(name, version, "stage", to)
    c.set_registered_model_alias(name, to, version)
