"""行程编排提示词。所有事实数据由高德提供，LLM 只做选择与组织。"""
from __future__ import annotations

import json
from datetime import date, timedelta

from .weather_rules import is_indoor_poi, weather_for_date

SYSTEM_PROMPT = """你是一名严谨的城市行程规划助手。你的唯一任务是：从给定的高德 POI 候选中挑选景点，按天组织成结构化 JSON。

硬性规则：
1. 只能使用候选池中的 poi_id，禁止编造任何景点名称、地址、坐标、评分。
2. 不要输出 Markdown 表格，只输出符合给定结构的 JSON。
3. 每天 2-4 个景点；同日景点尽量地理邻近，避免跨城折返；远郊景点可单独成日。
4. 时间窗在 09:00-20:30 之间，单个景点 1-2 小时，时间格式 HH:MM，后一个景点的开始时间不得早于前一个的结束时间。
5. 备注不超过 30 个汉字，客观简洁，不写夸张形容词。
6. 天气来自高德预报/实况：雨雪天必须优先从候选里挑 indoor=true 的室内景点，尽量减少户外景点；晴天无需此限制。雨雪天不安排骑行，1km 内步行、更远驾车。
7. 若候选不足，宁可减少景点也不要编造。
8. days 数组长度必须等于用户要求的出行天数，day 从 1 递增，date 从出发日期逐日递增。
"""


def build_user_prompt(
    city: str,
    days: int,
    start_date: str,
    candidates: list[dict],
    feedback: str = "",
    weather_days: list[dict] | None = None,
) -> str:
    compact = [
        {
            "id": c["id"],
            "name": c["name"],
            "address": c.get("address", ""),
            "location": c.get("location_str", ""),
            "category": c.get("category", ""),
            "rating": c.get("rating"),
            "indoor": is_indoor_poi(c),
        }
        for c in candidates
    ]
    parts = [
        f"目的地：{city}",
        f"出行天数：{days} 天",
        f"出发日期：{start_date}",
        f"候选 POI（共 {len(compact)} 个，JSON）：\n{json.dumps(compact, ensure_ascii=False)}",
    ]
    if weather_days:
        lines = []
        for day in range(1, days + 1):
            try:
                target = (date.fromisoformat(start_date) + timedelta(days=day - 1)).isoformat()
            except ValueError:
                target = start_date
            weather = weather_for_date(weather_days, target)
            if weather:
                lines.append(
                    f"Day {day} {target}：{weather.get('weather', '未知')} "
                    f"{weather.get('temperature', '')}（{weather.get('source', '预报')}）"
                )
            else:
                lines.append(f"Day {day} {target}：无该日预报，不做天气调整")
        parts.append("逐日天气（来自高德）：\n" + "\n".join(lines))
    if feedback:
        parts.append(f"上一次输出未通过校验，请修正：{feedback}")
    return "\n\n".join(parts)
