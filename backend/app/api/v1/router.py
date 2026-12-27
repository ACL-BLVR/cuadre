from fastapi import APIRouter

from app.api.v1 import accounts, auth, exports, extractions, imports, ledger, recon

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(accounts.router)
api_router.include_router(imports.router)
api_router.include_router(ledger.router)
api_router.include_router(recon.router)
api_router.include_router(exports.router)
api_router.include_router(extractions.router)
