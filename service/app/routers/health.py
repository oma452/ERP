"""Liveness and readiness."""
from __future__ import annotations

import erp_validation
from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import Settings
from ..db import Database
from ..dependencies import get_database, get_session, get_settings
from ..loader import table_counts
from ..models import Dataset
from ..schemas import HealthResponse, SeedStatus

router = APIRouter(tags=["health"])

DOCUMENT_MODELS = {
    "quotation": "Quotation",
    "sales_order": "SalesOrder",
    "material_request": "MaterialRequest",
    "work_order": "WorkOrder",
    "quality_checkpoint": "QualityCheckpoint",
    "delivery_note": "DeliveryNote",
}


def document_counts(session: Session) -> dict:
    from .. import models

    return {
        name: session.execute(select(func.count()).select_from(getattr(models, model))).scalar_one()
        for name, model in DOCUMENT_MODELS.items()
    }


@router.get("/health", response_model=HealthResponse, summary="Service and database health")
def health(
    session: Session = Depends(get_session),
    database: Database = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> HealthResponse:
    database_ok = database.ping()
    dataset = session.execute(select(Dataset).limit(1)).scalar_one_or_none()
    documents = document_counts(session)
    return HealthResponse(
        status="ok" if database_ok else "degraded",
        database="ok" if database_ok else "unavailable",
        engine_version=erp_validation.__version__,
        seed=SeedStatus(
            path=str(settings.seed_path),
            loaded=dataset is not None and sum(documents.values()) > 0,
            dataset=dataset.name if dataset else None,
            documents=documents,
            tables=table_counts(session),
        ),
    )
