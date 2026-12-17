"""Routes de l'enregistreur pump.fun (étape 1 — données seulement, aucun ordre)."""
from fastapi import APIRouter

router = APIRouter(prefix="/trading/pf", tags=["pumpfun"])


@router.get("/status")
def get_pf_status():
    from features.pumpfun.recorder import pf_status
    return pf_status()


@router.post("/start")
def post_pf_start():
    from features.pumpfun.recorder import set_enabled
    return set_enabled(True)


@router.post("/stop")
def post_pf_stop():
    from features.pumpfun.recorder import set_enabled
    return set_enabled(False)
