"""
ProtocolShield AI Clinical Protocol Optimizer API Routes
"""
import logging
from typing import Optional
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from app.models.protocol import ClinicalTrialProtocol
from app.models.amendment import ProtocolAmendmentProposal
from app.engine.optimizer_engine import (
    AmendmentNotFoundError,
    AmendmentValidationError,
    protocol_optimizer,
)
from app.core.security import require_role, AuthenticatedUser
from app.db.duckdb_client import db_client

router = APIRouter(prefix="/optimizer", tags=["AI Protocol Optimizer"])
logger = logging.getLogger(__name__)


class ApplyAmendmentRequest(BaseModel):
    protocol: ClinicalTrialProtocol
    amendment_id: str
    approved_proposal: Optional[ProtocolAmendmentProposal] = None
    human_approved: bool = False


@router.post("/propose-amendments", response_model=list[ProtocolAmendmentProposal])
async def propose_protocol_amendments(
    protocol: ClinicalTrialProtocol,
    _user: AuthenticatedUser = Depends(require_role(["doctor", "admin"]))
):
    """
    Analyzes the loaded clinical trial protocol and synthesizes FDA-aligned
    protocol amendments that maximize patient recruitment yield, reduce Tufts CSDD
    patient burden, and fulfill FDA Diversity Action Plan standards.
    Requires doctor or administrator role.
    """
    try:
        proposals = protocol_optimizer.generate_amendments(protocol)
        return proposals
    except Exception:
        logger.exception("Failed to generate optimization proposals")
        raise HTTPException(status_code=500, detail="An unexpected error occurred generating protocol amendments.")


@router.post("/apply-amendment", response_model=ClinicalTrialProtocol)
async def apply_protocol_amendment(
    payload: ApplyAmendmentRequest,
    _user: AuthenticatedUser = Depends(require_role(["doctor", "admin"]))
):
    """
    Applies the specified amendment proposal directly to the protocol, mutating
    eligibility criteria clauses, structured filters, Schedule of Assessments, and
    re-scoring composite Tufts CSDD Patient Burden Index.
    Requires doctor or administrator role.
    """
    try:
        applicant_identity = _user.email or _user.name
        updated_protocol = protocol_optimizer.apply_amendment_to_protocol(
            payload.protocol,
            payload.amendment_id,
            approved_proposal=payload.approved_proposal,
            applied_by=applicant_identity,
            applied_by_role=_user.role,
            human_approved=payload.human_approved,
            reviewer_id=_user.id if payload.human_approved else None,
            reviewer_name=applicant_identity if payload.human_approved else None,
            reviewer_role=_user.role if payload.human_approved else None,
        )
        try:
            with db_client.transaction() as conn:
                exists = conn.execute(
                    "SELECT 1 FROM uploaded_protocols WHERE protocol_id = ?",
                    (updated_protocol.protocol_id,),
                ).fetchone()
                if exists:
                    updated_protocol.persistence_status = "persisted"
                    updated_protocol.persisted_to_db = True
                    conn.execute(
                        "UPDATE uploaded_protocols SET data_json = ? WHERE protocol_id = ?",
                        (updated_protocol.model_dump_json(), updated_protocol.protocol_id),
                    )
                else:
                    updated_protocol.persistence_status = "session_only_template"
                    updated_protocol.persisted_to_db = False

                from app.api.routes_audit import record_audit_event
                latest_entry = (updated_protocol.amendment_history or [{}])[-1]
                record_audit_event(
                    user_id=_user.id,
                    user_name=_user.name,
                    user_role=_user.role,
                    action="PROTOCOL_AMENDMENT_APPLIED",
                    resource_type="PROTOCOL",
                    resource_id=updated_protocol.protocol_id,
                    details=(
                        f"Applied amendment proposal '{payload.amendment_id}' "
                        f"(source={latest_entry.get('proposal_source')}, "
                        f"review_status={latest_entry.get('review_status')}, "
                        f"persistence_status={updated_protocol.persistence_status}) "
                        f"to protocol {updated_protocol.protocol_id} ({updated_protocol.title})."
                    ),
                    conn=conn,
                )
        except Exception as db_exc:
            logger.exception(
                "Transactional failure applying amendment '%s' for protocol %s",
                payload.amendment_id,
                updated_protocol.protocol_id,
            )
            raise HTTPException(
                status_code=500,
                detail="Failed to persist amendment and audit event to DuckDB; transaction rolled back.",
            ) from db_exc
        return updated_protocol
    except AmendmentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except AmendmentValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except HTTPException:
        raise
    except Exception:
        logger.exception("Failed to apply protocol amendment")
        raise HTTPException(status_code=500, detail="An unexpected error occurred applying the protocol amendment.")

