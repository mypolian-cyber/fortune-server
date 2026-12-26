"""후아모 연간운세 기준 및 절기 기준 대표 월주."""
ANNUAL_FORTUNE_YEAR = 2027
ANNUAL_SERVICES = frozenset(("year", "year_full"))
ANNUAL_READING_VERSION = "annual-v2"
STEMS = "甲乙丙丁戊己庚辛壬癸"
BRANCHES = "子丑寅卯辰巳午未申酉戌亥"


def year_pillar(year: int) -> dict:
    """입춘 이후의 해당 연도 세운. (1984년 갑자 기준)"""
    return {"stem": STEMS[(year - 1984) % 10], "branch": BRANCHES[(year - 1984) % 12]}


def monthly_pillars(year: int) -> dict:
    """양력 1~12월 각각의 월초 절입 이후 대표 월주.

    1월 소한은 전년도 세운에 속한다. 2월 입춘부터 새 세운을 적용.
    날짜별 정밀 월주 계산이 아니라 연간 파동 차트용 대표값이다.
    """
    result = {}
    for month in range(1, 13):
        solar_year = year - 1 if month == 1 else year
        tiger_stem = ((solar_year - 1984) % 10 % 5) * 2 + 2
        offset = 11 if month == 1 else month - 2
        result[month] = {
            "stem": STEMS[(tiger_stem + offset) % 10],
            "branch": BRANCHES[(offset + 2) % 12],
        }
    return result
