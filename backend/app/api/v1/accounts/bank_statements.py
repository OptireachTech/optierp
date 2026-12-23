"""Bank statement import endpoints (docs/PAYMENTS_AND_BANK_RECONCILIATION_COMPLETION_PLAN.md §3.1).

Preview a statement file (CSV, Excel .xlsx, MT940 or PDF, password protected or not), then import its lines with the
statement's period and opening/closing balance. The file travels base64-encoded in JSON,
like the data-migration uploads, so the parser sees its exact bytes:

    curl -X POST .../bank-statements/preview -H "Authorization: Bearer $T" \\
      -d "{\\"bank_account_id\\":\\"...\\",\\"file_name\\":\\"hdfc.csv\\",\\"content_base64\\":\\"$(base64 -w0 hdfc.csv)\\"}"
"""

import base64
import binascii
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.idempotency import IdempotentRoute
from app.core.exceptions import ValidationError
from app.core.permissions import require_permission
from app.core.security import CurrentUser, get_tenant_db
from app.schemas.accounts import BankTransactionResponse
from app.schemas.accounts.payments import (
    StatementBalanceIn,
    StatementImportIn,
    StatementImportOut,
    StatementImportResult,
    StatementPreview,
)
from app.services import bank_statement_service as service

router = APIRouter(prefix="/bank-statements", tags=["accounts: bank reconciliation"], route_class=IdempotentRoute)


class StatementFileIn(BaseModel):
    bank_account_id: uuid.UUID
    file_name: str = Field(min_length=1, max_length=255)
    content_base64: str = Field(min_length=1, max_length=28 * 1024 * 1024)
    # Field -> header, to override the detected column mapping (date, description,
    # reference_number, withdrawal, deposit, amount, dr_cr, balance).
    mapping: dict[str, str | None] | None = None
    # Only for a password-protected PDF. Used in memory to unlock the file; never stored or logged.
    password: str | None = Field(default=None, max_length=256, repr=False)


def _decode(payload: StatementFileIn) -> bytes:
    try:
        return base64.b64decode(payload.content_base64, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise ValidationError("The file could not be read (bad base64)", field="content_base64") from exc


@router.post(
    "/preview",
    response_model=StatementPreview,
    summary="Read a statement file without importing it",
    description="Finds the header row and columns (HDFC, ICICI, SBI, Axis, Kotak layouts and "
    "generic ones), reads every line, checks the running balance, and flags lines already "
    "imported. Nothing is saved.",
)
async def preview(
    payload: StatementFileIn,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "create"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> StatementPreview:
    return await service.preview(
        db, current_user, bank_account_id=payload.bank_account_id, data=_decode(payload),
        filename=payload.file_name, mapping=payload.mapping, password=payload.password,
    )


@router.post(
    "/import",
    response_model=StatementImportResult,
    status_code=201,
    summary="Import statement lines",
    description="Saves the statement (period, opening and closing balance) and its lines. Lines "
    "already imported are skipped unless skip_duplicates is false.",
)
async def import_statement(
    payload: StatementImportIn,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "create"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> StatementImportResult:
    statement, result = await service.import_statement(db, payload, current_user)
    return StatementImportResult(
        statement=StatementImportOut.model_validate(statement),
        imported=len(result.created), skipped=result.skipped,
        lines=[BankTransactionResponse.model_validate(t) for t in result.created],
    )


@router.post(
    "/balance",
    response_model=StatementImportOut,
    status_code=201,
    summary="Record a statement's closing balance",
    description="For a paper statement, or one imported without a balance column: the "
    "reconciliation statement checks the books against it.",
)
async def set_balance(
    payload: StatementBalanceIn,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "create"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> StatementImportOut:
    return StatementImportOut.model_validate(await service.set_balance(db, payload, current_user))


@router.get(
    "",
    response_model=list[StatementImportOut],
    summary="Statements imported for a bank account",
)
async def list_imports(
    bank_account_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> list[StatementImportOut]:
    return await service.list_imports(db, current_user.company_id, bank_account_id)


@router.delete(
    "/{statement_id}",
    status_code=204,
    summary="Delete an imported statement and its lines",
    description="Only while none of its lines is matched.",
)
async def delete_import(
    statement_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> None:
    await service.delete_import(db, current_user.company_id, statement_id, current_user)
