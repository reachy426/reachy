"""Date/time from this Mac, weather via fixed Open-Meteo endpoints."""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import Callable
from datetime import datetime

import httpx

_GEO = "https://geocoding-api.open-meteo.com/v1/search"
_FORECAST = "https://api.open-meteo.com/v1/forecast"
_DATE_ZH = re.compile(r"(今天|现在|現在|今日).{0,7}(几号|幾號|日期|星期[几幾]|礼拜几|几点|幾點|什么时间|什麼時間)")
_DATE_EN = re.compile(r"\b(what(?:'s| is) (?:today's date|the (?:date|time))|what (?:day|time) is it|today's date)\b", re.IGNORECASE)
_WEATHER_ZH = re.compile(r"天气|天氣")
_WEATHER_EN = re.compile(r"\bweather\b", re.IGNORECASE)
_ZH_PARTS = re.compile(r"^(?:请问|請問|帮我查(?:一下)?|幫我查(?:一下)?|查一下|我想知道|告诉我|告訴我)+|[的，,。？?!！\s]+$")
_CHINESE = re.compile(r"[\u3400-\u9fff]")
_WEEKDAY = "一二三四五六日"


def _city(text: str, zh: bool) -> str:
    if zh:
        text = _ZH_PARTS.sub("", text.strip())
        text = re.sub(r"^(?:我在|我住在|在)", "", text)
    return text.strip(" .?!。？！，,：:")


def _valid_city(city: str) -> bool:
    if city.lower() in {"这儿", "这里", "当地", "我家", "我这边", "这边", "那边", "here", "my city"}:
        return False
    if _CHINESE.search(city):
        return 1 < len(city) <= 10 and all(_CHINESE.fullmatch(ch) for ch in city)
    return 1 < len(city) <= 40 and len(city.split()) <= 4 and all(ch.isalpha() or ch in " .'-" for ch in city)


def _conditions(code: int, zh: bool) -> str:
    if code == 0:
        return "晴" if zh else "clear"
    if code < 4:
        return "多云" if zh else "cloudy"
    if code < 50:
        return "有雾" if zh else "foggy"
    if 70 <= code <= 78 or code in (85, 86):
        return "有雪" if zh else "snow"
    if code >= 95:
        return "雷雨" if zh else "thunderstorms"
    return "有雨" if zh else "rain"


async def forecast(city: str, day: int, zh: bool) -> str:
    async with asyncio.timeout(4), httpx.AsyncClient() as client:
        geo = await client.get(_GEO, params={"name": city, "count": 5, "language": "zh" if zh else "en"})
        geo.raise_for_status()
        matches = geo.json().get("results") or []
        if not matches:
            return f"没找到{city}。可以说一下完整城市名吗？" if zh else f"I couldn't find {city}. What's the full city name?"
        top = matches[0]
        same = [p for p in matches if p["name"] == top["name"] and p.get("country") != top.get("country")]
        if same:
            return f"有多个{city}。你说的是哪个国家的？" if zh else f"Which country is {city} in?"
        response = await client.get(_FORECAST, params={"latitude": top["latitude"], "longitude": top["longitude"],
            "daily": "weather_code,temperature_2m_min,temperature_2m_max", "forecast_days": 2, "timezone": "auto"})
        response.raise_for_status()
        data = response.json()["daily"]
    low, high = (round(data[key][day]) for key in ("temperature_2m_min", "temperature_2m_max"))
    condition = _conditions(data["weather_code"][day], zh)
    name = top["name"]
    if zh:
        return f"{name}{'明天' if day else '今天'}{condition}，最低{low}度，最高{high}度。"
    return f"{'Tomorrow' if day else 'Today'} in {name}: {condition}, {low} to {high} degrees Celsius."


class FactQueries:
    def __init__(self) -> None:
        self.pending: tuple[int, bool] | None = None
        self.delegate: Callable[[str], str | None] | None = None

    async def answer(self, text: str, *, now: datetime | None = None) -> str | None:
        if self.delegate is not None and (offer := self.delegate(text)) is not None:
            self.pending = None
            return offer
        zh = bool(_CHINESE.search(text))
        if _DATE_ZH.search(text) or _DATE_EN.search(text):
            self.pending = None
            now = now or datetime.now().astimezone()
            if zh:
                if re.search(r"几点|幾點|什么时间|什麼時間", text):
                    return f"现在是{now.hour}点{now.minute:02d}分。"
                return f"今天是{now.year}年{now.month}月{now.day}日，星期{_WEEKDAY[now.weekday()]}。"
            if re.search(r"\btime\b", text, re.IGNORECASE):
                return now.strftime("It's %-I:%M %p, local time.")
            return now.strftime("Today is %A, %B %-d, %Y.")
        marker = (_WEATHER_ZH if zh else _WEATHER_EN).search(text)
        if marker and re.search(r"昨天|下周|後天|后天|yesterday|next week", text, re.IGNORECASE):
            return "我目前只查今天和明天的天气。" if zh else "I can look up today's or tomorrow's weather."
        if marker:
            day = int(bool(re.search(r"明天|\btomorrow\b", text, re.IGNORECASE)))
            if zh:
                raw = re.sub(r"今天|今日|明天|现在|現在", "", text[:marker.start()])
                city = _city(raw, zh)
            else:
                match = re.search(r"\b(?:in|for) ([\w .'’-]+?)(?: today| tomorrow|[?!.,]|$)", text, re.IGNORECASE)
                city = _city(match[1] if match else "", zh)
        elif self.pending is not None:
            day, zh = self.pending
            city = _city(text, zh)
            if not _valid_city(city) or re.search(r"算了|不用了|^no$|^cancel$|[吗嗎呢吧]$", city, re.IGNORECASE):
                self.pending = None
                return None
        else:
            return None
        if os.getenv("REACHY_OFFLINE") == "1":
            self.pending = None
            return "离线时不能查询实时天气。" if zh else "Live weather isn't available offline."
        if os.getenv("WEB_SEARCH_ENABLED", "1").strip().lower() not in {"1", "true", "yes", "on"}:
            self.pending = None
            return "联网查询已关闭。" if zh else "Online lookups are disabled."
        if not _valid_city(city):
            self.pending = day, zh
            return "你想查哪个城市？" if zh else "Which city should I check?"
        self.pending = None
        try:
            return await forecast(city, day, zh)
        except (TimeoutError, httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
            return f"暂时查不到{city}的天气。" if zh else f"I couldn't verify the weather in {city} right now."
