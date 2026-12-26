"""2027 public annual product: deterministic calendar, API inputs, cache and prompt."""
import os
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from app.engines.annual_calendar import ANNUAL_FORTUNE_YEAR, monthly_pillars, year_pillar
from app.engines.monthly_engine import get_monthly_chart_data
from app.engines.mbti_engine import calculate_period_score
from app.routers import saju as routes
from app.services.gpt_service import _build_prompt
from app.routers import payment

SCORES = {"EI": 55, "SN": 57, "TF": 51, "JP": 44}
MONTHS_2027 = "辛丑 壬寅 癸卯 甲辰 乙巳 丙午 丁未 戊申 己酉 庚戌 辛亥 壬子".split()
OLD_DW = {"ganzi": "甲子", "startDate": "2017-08-01T00:00:00Z", "age": 22}
NEW_DW = {"ganzi": "乙丑", "startDate": "2027-08-01T00:00:00Z", "age": 32}
NEXT_DW = {"ganzi": "丙寅", "startDate": "2037-08-01T00:00:00Z", "age": 42}
CACHE = SimpleNamespace(pillars=[], daewoon=[NEXT_DW, NEW_DW, OLD_DW],
                        mbti_origin_scores=SCORES, mbti_origin_type="ENFJ")


class CalendarTests(unittest.TestCase):
    def test_2027_sewoon_and_all_month_pillars(self):
        self.assertEqual(ANNUAL_FORTUNE_YEAR, 2027)
        self.assertEqual(year_pillar(2027), {"stem": "丁", "branch": "未"})
        self.assertEqual(year_pillar(2026), {"stem": "丙", "branch": "午"})
        self.assertEqual([p["stem"] + p["branch"] for p in monthly_pillars(2027).values()], MONTHS_2027)
        self.assertEqual(monthly_pillars(2028)[1], {"stem": "癸", "branch": "丑"})
        self.assertNotEqual(monthly_pillars(2026), monthly_pillars(2027))

    def test_chart_does_not_fall_back_to_2026(self):
        chart = get_monthly_chart_data(SCORES, "ENFJ", year=2027)
        self.assertEqual([row["wolju"] for row in chart], MONTHS_2027)
        self.assertEqual({row["year"] for row in chart}, {2027})
        self.assertEqual([row["month_num"] for row in chart], list(range(1, 13)))
        self.assertNotEqual(chart, get_monthly_chart_data(SCORES, "ENFJ", year=2026))

    def test_payment_product_label(self):
        self.assertEqual(payment.SERVICE_NAMES["year_full"], "2027년 운세 FULL")


class AnnualRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_free_and_paid_use_2027_even_if_old_browser_requests_2026(self):
        for service, requested in (("year", 2026), ("year_full", None), ("year_full", 2028)):
            with self.subTest(service=service, requested=requested), \
                 patch.object(routes, "get_saju_cache", AsyncMock(return_value=CACHE)), \
                 patch.object(routes, "get_reading_cache", AsyncMock(return_value=None)) as read_cache, \
                 patch.object(routes, "set_reading_cache", AsyncMock()) as save_cache, \
                 patch.object(routes, "generate_reading", AsyncMock(return_value="2027년 해석")) as generate:
                req = routes.SajuRequest(year=1995, month=5, day=1, gender="M",
                                         service_type=service, target_year=requested)
                result = await routes.calculate_saju(req, db=None)
                self.assertEqual(result["target_year"], 2027)
                self.assertEqual(result["annual_pillar"], {"stem": "丁", "branch": "未"})
                self.assertEqual(result["mbti"]["current_daewoon"], NEW_DW)
                self.assertEqual(result["mbti"]["current_period_scores"],
                                 calculate_period_score(SCORES, {"stem": "乙", "branch": "丑"},
                                                        {"stem": "丁", "branch": "未"}))
                args = generate.await_args.kwargs
                self.assertEqual(args["target_year"], 2027)
                self.assertEqual(args["monthly_chart"], result["monthly_chart"])
                self.assertEqual([row["wolju"] for row in args["monthly_chart"]], MONTHS_2027)
                self.assertEqual(read_cache.await_args.args[3], 2027)
                self.assertTrue(read_cache.await_args.args[1].endswith(":annual-v2"))
                self.assertEqual(save_cache.await_args.args[1], read_cache.await_args.args[1])
                self.assertEqual(save_cache.await_args.args[4], 2027)
                prompt = _build_prompt(service, args["saju_data"], args["mbti_data"],
                                       args["gender"], args["target_year"], args["monthly_chart"])
                self.assertIn("해석 대상: 2027년 양력 1월~12월", prompt)
                self.assertIn("입춘 이후 세운: 丁未", prompt)
                self.assertIn("2027-08-01", prompt)
                for month, pillar in enumerate(MONTHS_2027, 1):
                    self.assertIn(f"{month}월: {pillar}", prompt)
                self.assertNotIn("2026년", prompt)

    async def test_nonannual_service_keeps_explicit_year(self):
        with patch.object(routes, "get_saju_cache", AsyncMock(return_value=CACHE)), \
             patch.object(routes, "get_reading_cache", AsyncMock(return_value=SimpleNamespace(reading="life"))) as lookup:
            result = await routes.calculate_saju(
                routes.SajuRequest(year=1995, month=5, day=1, gender="M", service_type="life", target_year=2026),
                db=None)
            self.assertEqual(result["target_year"], 2026)
            self.assertIsNone(result["annual_pillar"])
            self.assertFalse(lookup.await_args.args[1].endswith(":annual-v2"))

    async def test_missing_daewoon_still_applies_annual_pillar_without_score_collapse(self):
        cache = SimpleNamespace(**{**vars(CACHE), "daewoon": []})
        with patch.object(routes, "get_saju_cache", AsyncMock(return_value=cache)), \
             patch.object(routes, "get_reading_cache", AsyncMock(return_value=SimpleNamespace(reading="test"))):
            result = await routes.calculate_saju(routes.SajuRequest(year=1995, month=5, day=1, gender="M"), db=None)
            scores = result["mbti"]["current_period_scores"]
            self.assertIsNone(result["mbti"]["current_daewoon"])
            self.assertNotEqual(scores, SCORES)
            self.assertTrue(all(abs(scores[axis] - SCORES[axis]) < 5 for axis in SCORES))
