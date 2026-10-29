from fastapi import APIRouter

# A taxa anual não tem endpoints próprios: aparece em /me/movimentos e nos lotes.
router = APIRouter(tags=["faturacao"])
