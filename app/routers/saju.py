from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional
from datetime import datetime
import httpx
import os
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.engines.mbti_engine import (
    calculate_origin_score, score_to_mbti,
    get_mbti_label, calculate_period_score
)
from app.services.gpt_service import generate_reading
from app.engines.annual_calendar import (
    ANNUAL_FORTUNE_YEAR, ANNUAL_SERVICES, ANNUAL_READING_VERSION, year_pillar
)
from app.engines.mbti_engine import DAEWOON_RATIO, get_vector
from app.engines.monthly_engine import (
    get_monthly_chart_data,
    get_daewoon_chart_data
)
from app.services.cache_service import (
    make_cache_key, get_saju_cache, set_saju_cache,
    get_reading_cache, set_reading_cache
)

router = APIRouter()

class SajuRequest(BaseModel):
    year: int
    month: int
    day: int
    hour: Optional[int] = None
    minute: Optional[int] = 0
    gender: str
    service_type: str = "year"
    target_year: Optional[int] = None
    calendar: str = "solar"
    is_leap: bool = False

@router.post("/calculate")
async def calculate_saju(req: SajuRequest, db: AsyncSession = Depends(get_db)):
    node_url = os.getenv("NODE_SERVICE_URL", "http://localhost:3001")
    is_annual = req.service_type in ANNUAL_SERVICES
    # 공개 연간운세 상품은 오래된 브라우저가 2026을 보내도 2027년으로 고정.
    target_year = ANNUAL_FORTUNE_YEAR if is_annual else (req.target_year or datetime.now().year)
    annual_pillar = year_pillar(target_year) if is_annual else None
    cache_key = make_cache_key(req.year, req.month, req.day, req.hour, req.gender)

    # 1. 사주 캐시 확인
    saju_cached = await get_saju_cache(db, cache_key)

    if saju_cached:
        pillars = saju_cached.pillars
        daewoon = saju_cached.daewoon
        origin_scores = saju_cached.mbti_origin_scores
        mbti_type = saju_cached.mbti_origin_type
        cached = True
    else:
        # 2. orrery/core 사주 계산
        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    f"{node_url}/calculate",
                    json={
                        "year": req.year, "month": req.month,
                        "day": req.day, "hour": req.hour,
                        "minute": req.minute, "gender": req.gender,
                        "calendar": req.calendar,
                        "isLeap": req.is_leap,
                    },
                    timeout=10.0
                )
                result = response.json()
                if not result.get("success"):
                    raise HTTPException(status_code=500, detail=result.get("error"))
        except httpx.RequestError as e:
            raise HTTPException(status_code=503, detail=f"Node 서비스 연결 실패: {str(e)}")

        saju_data = result["data"]
        pillars = saju_data["pillars"]
        daewoon = saju_data["daewoon"]

        # 3. MBTI 계산
        origin_scores = calculate_origin_score(pillars)
        mbti_type = score_to_mbti(origin_scores)

        # 4. 사주 캐시 저장
        await set_saju_cache(
            db, cache_key,
            req.year, req.month, req.day, req.hour, req.gender,
            pillars, daewoon, mbti_type, origin_scores
        )
        cached = False

    # 5. MBTI 상세 계산
    mbti_labels = get_mbti_label(origin_scores)
    current_daewoon = None
    current_period_scores = origin_scores

    if daewoon:
        # 연간 상품의 대운은 대상 연도 말 기준. 연중 전환은 프롬프트에 별도 제공.
        reference_year = target_year if is_annual else datetime.now().year
        started = []
        for dw in daewoon:
            start = datetime.fromisoformat(
                dw["startDate"].replace("Z", "+00:00")
            ).replace(tzinfo=None)
            if start.year <= reference_year:
                started.append((start, dw))
        if started:
            current_daewoon = max(started, key=lambda x: x[0])[1]
            ganzi = current_daewoon["ganzi"]
            stem = ganzi[0] if len(ganzi) > 0 else ""
            branch = ganzi[1] if len(ganzi) > 1 else ""
            current_period_scores = calculate_period_score(
                origin_scores, {"stem": stem, "branch": branch}, annual_pillar
            )
    if is_annual and not current_daewoon:
        # 대운 미확정 시 기존 원국 가중치로 보충하되 세운은 실제 반영한다.
        current_period_scores = {
            axis: round(
                value * (1 - DAEWOON_RATIO["sewoon_stem"] - DAEWOON_RATIO["sewoon_branch"])
                + get_vector(annual_pillar["stem"])[axis] * DAEWOON_RATIO["sewoon_stem"]
                + get_vector(annual_pillar["branch"])[axis] * DAEWOON_RATIO["sewoon_branch"], 1
            ) for axis, value in origin_scores.items()
        }

    daewoon_chart = get_daewoon_chart_data(origin_scores, mbti_type, daewoon_list=daewoon or [])
    mbti_data = {
        "origin_scores": origin_scores,
        "origin_type": mbti_type,
        "labels": mbti_labels,
        "current_daewoon": current_daewoon,
        "current_period_scores": current_period_scores,
        "current_period_type": score_to_mbti(current_period_scores),
        "daewoon_chart": daewoon_chart,
    }

    # 차트와 AI 풀이가 반드시 동일 연도/동일 월주 데이터를 사용한다.
    monthly_chart = get_monthly_chart_data(origin_scores, mbti_type, year=target_year)
    # 과거 잘못된 2027년 캐시도 재사용하지 않도록 연간 풀이만 버전 분리.
    reading_key = f"{cache_key}:{ANNUAL_READING_VERSION}" if is_annual else cache_key
    reading_cached = await get_reading_cache(db, reading_key, req.service_type, target_year)

    if reading_cached:
        reading = reading_cached.reading
    else:
        # 7. 풀이 생성 후 캐시 저장
        reading = await generate_reading(
            service_type=req.service_type,
            saju_data={"pillars": pillars, "daewoon": daewoon},
            mbti_data=mbti_data,
            gender=req.gender,
            target_year=target_year,
            monthly_chart=monthly_chart,
            daewoon_chart=daewoon_chart
        )
        await set_reading_cache(db, reading_key, req.service_type, reading, target_year)

    return {
        "success": True,
        "target_year": target_year,
        "annual_pillar": annual_pillar,
        "cached": cached,
        "saju": {"pillars": pillars, "daewoon": daewoon},
        "mbti": mbti_data,
        "reading": reading,
        "monthly_chart": monthly_chart,
        "daewoon_chart": daewoon_chart,
    }
