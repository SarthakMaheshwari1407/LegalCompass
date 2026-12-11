from fastapi import APIRouter, Depends

from app.deps import verify_internal_key
from app.schemas.request_schemas import SimilarCasesRequest
from app.schemas.response_schemas import SimilarCasesResponse
from app.services.ai_guard import ai_guard
from app.services.similarity import find_similar_cases

router = APIRouter(tags=["agent"], dependencies=[Depends(verify_internal_key), Depends(ai_guard)])


@router.post("/similar-cases", response_model=SimilarCasesResponse)
async def similar_cases(payload: SimilarCasesRequest) -> SimilarCasesResponse:
    # The SQL retrieval functions only return approved posts; every candidate
    # is then re-checked against this requester's visibility (access.py), so
    # registered/verified_org/restricted posts never leak to the wrong caller.
    result = await find_similar_cases(
        query=payload.query,
        match_count=payload.match_count,
        filter_sector=payload.filter_sector,
        exclude_post_id=payload.exclude_post_id,
        requester_id=payload.requester_id,
        # The ranked precedents are the useful output in this compact side
        # panel. A second Claude call for a prose briefing doubled latency and
        # made a successful search look broken to the user.
        with_briefing=False,
    )
    return SimilarCasesResponse(**result)
