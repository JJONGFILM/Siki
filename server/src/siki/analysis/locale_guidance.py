"""User locale guidance shared by the Duet bridge, the analysis prompt and the research runner.

Shopping and research handoffs need to say where the user lives so external agents search
domestic stores and quote local prices. An empty `user_country` disables every line here,
leaving messages and prompts exactly as they were without locale settings.
"""

from __future__ import annotations

from siki.config import SikiSettings

SHOPPING_TOPIC = "shopping"


def _locale(settings: SikiSettings) -> tuple[str, str, str]:
    return (
        settings.user_country.strip(),
        settings.user_currency.strip(),
        settings.shopping_sites.strip(),
    )


def _general_sentence(country: str, currency: str, *, polite: bool) -> str:
    lives = f"사용자는 {country}에 살고 있습니다." if polite else f"사용자는 {country}에 살아."
    search = f"검색·추천은 {country}에서 이용할 수 있는 곳 기준으로 "
    if currency:
        tail = f"하고, 가격은 {currency} 기준으로 알려 {'주세요' if polite else '줘'}."
    else:
        tail = f"{'해 주세요' if polite else '해 줘'}."
    return f"{lives} {search}{tail}"


def _shopping_sentence(country: str, sites: str, *, polite: bool) -> str:
    ending = "주세요" if polite else "줘"
    prefix = f"{sites}처럼 " if sites else ""
    return (
        f"{prefix}{country}에서 바로 사고 배송받을 수 있는 곳을 우선해 {ending}. "
        f"해외 직구 후보는 {country} 배송 가능 여부와 배송비·관부가세를 포함한 총액을 함께 적어 {ending}. "
        f"발화에서 해외 사이트나 직구를 직접 말했다면 그 요청을 따라 {ending}."
    )


def duet_locale_lines(settings: SikiSettings, topic: str) -> list[str]:
    """Bullet lines for Claude Duet messages (casual tone, matching the bridge message)."""
    country, currency, sites = _locale(settings)
    if not country:
        return []
    lines = [f"• 기준: {_general_sentence(country, currency, polite=False)}"]
    if topic == SHOPPING_TOPIC:
        lines.append(f"• 쇼핑 기준: {_shopping_sentence(country, sites, polite=False)}")
    return lines


def research_prompt_guidance(settings: SikiSettings, topic: str) -> str:
    """Polite guidance block appended to the read-only CLI research prompt."""
    country, currency, sites = _locale(settings)
    if not country:
        return ""
    parts = [f"기준: {_general_sentence(country, currency, polite=True)}"]
    if topic == SHOPPING_TOPIC:
        parts.append(f"쇼핑 기준: {_shopping_sentence(country, sites, polite=True)}")
    return "\n".join(parts)


def analysis_prompt_rule(settings: SikiSettings) -> str:
    """Polite rule appended to the analysis system prompt so handoff instructions carry the locale."""
    country, currency, sites = _locale(settings)
    if not country:
        return ""
    lives = (
        f"사용자는 {country}에 살고 통화는 {currency}입니다."
        if currency
        else f"사용자는 {country}에 살고 있습니다."
    )
    where = f"{country}에서 구매·배송 가능한 곳" + (f"({sites} 등)" if sites else "") + " 우선"
    price = f", 가격은 {currency} 기준" if currency else ""
    return (
        f"{lives} handoffs의 instruction은 {country} 기준으로 쓰세요. "
        f"쇼핑·구매·가격 조사라면 instruction에 '{where}{price}'이라고 명시하고, "
        "사용자가 해외 사이트나 직구를 직접 말하지 않았다면 해외 쇼핑몰을 조사 대상으로 지시하지 마세요."
    )
