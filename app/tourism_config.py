from datetime import datetime
from zoneinfo import ZoneInfo

BASE = "https://travel.tycg.gov.tw/open-api/zh-tw"
# Paths and parameter names verified against the official Swagger V1 specification.
# Category filters are local: upstream's WAF rejects some encoded query combinations.
ENDPOINTS = {
    "attractions": BASE + "/Travel/Attraction",
    "activities": BASE + "/Event/Activity",
    "food": BASE + "/Shop/Consume",
    "calendar": BASE + f"/Event/Calendar?year={datetime.now(ZoneInfo('Asia/Taipei')).year}&page=1",
}
