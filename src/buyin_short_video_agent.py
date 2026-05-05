from __future__ import annotations

import argparse
import csv
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright


CDP_URL = "http://127.0.0.1:9223"
RUNS_DIR = Path(r"E:\opanAI\runs")
SELECTION_PREFIX = "https://buyin.jinritemai.com/dashboard/merch-picking-library?"
DETAIL_PATH = "/dashboard/merch-picking-library/merch-promoting"
CARD_SELECTOR = "div.index_module__wrapper___dadac"

KNOWN_CARD_TOKENS = {
    "流量扶持",
    "运费险",
    "现货",
    "包邮",
    "活动高佣",
    "团长高佣",
    "佣金",
    "券",
    "加选品车",
}

YOUNG_STYLE_KEYWORDS = {
    "法式",
    "温柔",
    "气质",
    "吊带",
    "碎花",
    "显瘦",
    "收腰",
    "少女",
    "辣妹",
    "甜美",
    "复古",
    "轻熟",
    "小个子",
    "设计感",
    "韩系",
    "高级感",
    "度假",
    "长裙",
    "连衣裙",
    "两件套",
    "套装",
}

ANTI_FIT_KEYWORDS = {
    "中老年",
    "妈妈",
    "婆婆",
    "奶奶",
    "老年",
    "秋衣秋裤",
}

DETAIL_METRIC_LABELS = (
    "总销售额",
    "总销量",
    "出单达人数",
    "出单内容数",
    "下单转化率",
    "浏览量",
)

DETAIL_SECTION_LABELS = {
    *DETAIL_METRIC_LABELS,
    "销售渠道",
    "达人带货方式",
    "带货数据",
    "受众数据",
    "带货内容",
    "商品评价",
    "商品详情",
    "近7天",
    "近30天",
    "近90天",
    "选品车",
    "合作消息",
    "客服",
    "廉洁举报",
}

DETAIL_PROMOTION_SELECTORS = (
    'div[class*="promotionData"]',
    'div[class*="dataItemContainer"]',
    'div[class*="tabsContainer"]',
)


@dataclass
class DetailProbe:
    attempted: bool = False
    status: str = "not_attempted"
    message: str = ""
    code: int | None = None
    popup_url: str = ""
    commodity_id: str = ""
    product_id: str = ""
    shop_id: str = ""
    page_text_length: int = 0
    detail_ready: bool = False
    detail_data: dict[str, Any] = field(default_factory=dict)
    request_payloads: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class CardRecord:
    card_index: int
    title: str
    raw_text: str
    image_url: str
    tags: list[str]
    coupon_text: str
    price: float | None
    monthly_sales_text: str
    monthly_sales_value: float | None
    commission_rate: float | None
    estimated_earnings: float | None
    shop_name: str
    shop_score: float | None
    ranking_tag: str
    score: int = 0
    decision: str = ""
    confidence: str = ""
    reasons: list[str] = field(default_factory=list)
    detail_probe: DetailProbe = field(default_factory=DetailProbe)
    selection_batch_index: int = 0


def now_stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def ensure_runs_dir() -> Path:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    run_dir = RUNS_DIR / f"buyin-short-video-test-{now_stamp()}"
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir


def compact_lines(raw_text: str) -> list[str]:
    return [line.strip() for line in raw_text.splitlines() if line.strip()]


def parse_float(text: str) -> float | None:
    cleaned = text.replace(",", "").replace("¥", "").replace("%", "").strip()
    if not cleaned:
        return None
    match = re.search(r"(\d+(?:\.\d+)?)", cleaned)
    if not match:
        return None
    value = float(match.group(1))
    if "万" in cleaned:
        value *= 10000
    return value


def parse_percent_from_sentence(text: str) -> float | None:
    match = re.search(r"占比\s*(\d+(?:\.\d+)?)%", text)
    return float(match.group(1)) if match else None


def parse_range_mid(text: str) -> float | None:
    cleaned = text.replace("¥", "").replace("%", "").replace(",", "").strip()
    if not cleaned:
        return None
    if "~" in cleaned:
        left, right = cleaned.split("~", 1)
        a = parse_float(left)
        b = parse_float(right)
        if a is None and b is None:
            return None
        if a is None:
            return b
        if b is None:
            return a
        return (a + b) / 2
    return parse_float(cleaned)


def parse_card(raw_text: str, card_index: int, image_url: str) -> CardRecord:
    lines = compact_lines(raw_text)
    title = lines[0] if lines else f"card-{card_index}"

    price = None
    monthly_sales_text = ""
    monthly_sales_value = None
    commission_rate = None
    estimated_earnings = None
    shop_name = ""
    shop_score = None
    ranking_tag = ""
    coupon_text = ""
    tags: list[str] = []

    for idx, line in enumerate(lines[1:], start=1):
        if line.startswith("到手价"):
            price = parse_float(line)
        elif line.startswith("月销"):
            monthly_sales_text = line.replace("月销", "").strip()
            monthly_sales_value = parse_float(monthly_sales_text)
        elif line.startswith("赚"):
            estimated_earnings = parse_float(line)
        elif line == "%" and idx > 1:
            commission_rate = parse_float(lines[idx - 1])
        elif line.startswith("减"):
            coupon_text = line
        elif line.endswith("分"):
            shop_score = parse_float(line)
            if idx > 1:
                shop_name = lines[idx - 1]
        elif "爆款榜" in line or "第" in line and "名" in line:
            ranking_tag = line
        elif line not in KNOWN_CARD_TOKENS:
            tags.append(line)

    tags = [tag for tag in tags if tag not in {shop_name, monthly_sales_text, ranking_tag}]
    return CardRecord(
        card_index=card_index,
        title=title,
        raw_text=raw_text,
        image_url=image_url,
        tags=tags,
        coupon_text=coupon_text,
        price=price,
        monthly_sales_text=monthly_sales_text,
        monthly_sales_value=monthly_sales_value,
        commission_rate=commission_rate,
        estimated_earnings=estimated_earnings,
        shop_name=shop_name,
        shop_score=shop_score,
        ranking_tag=ranking_tag,
    )


def card_signature(card: CardRecord) -> str:
    return " | ".join(
        [
            card.title,
            card.shop_name,
            card.monthly_sales_text,
            f"{card.price or ''}",
            card.image_url,
        ]
    )


def set_decision(card: CardRecord) -> None:
    score = max(0, min(100, card.score))
    card.score = score
    if score >= 78:
        card.decision = "适合"
        card.confidence = "中"
    elif score >= 63:
        card.decision = "可试"
        card.confidence = "中"
    else:
        card.decision = "谨慎"
        card.confidence = "中低"


def score_card(card: CardRecord) -> None:
    score = 45
    reasons: list[str] = []

    style_hits = [word for word in YOUNG_STYLE_KEYWORDS if word in card.title]
    anti_hits = [word for word in ANTI_FIT_KEYWORDS if word in card.title]

    if style_hits:
        score += min(14, len(style_hits) * 2)
        reasons.append("风格词命中: " + "、".join(style_hits[:5]))
    if anti_hits:
        score -= 18
        reasons.append("目标人群不匹配词: " + "、".join(anti_hits))

    if card.price is not None:
        if 59 <= card.price <= 169:
            score += 10
            reasons.append(f"价格带适合短视频冲动消费: {card.price:.1f}")
        elif 39 <= card.price <= 219:
            score += 5
            reasons.append(f"价格带可试: {card.price:.1f}")
        else:
            score -= 6
            reasons.append(f"价格带偏离主推区间: {card.price:.1f}")

    if card.monthly_sales_value is not None:
        if card.monthly_sales_value >= 3000:
            score += 10
            reasons.append(f"月销验证强: {card.monthly_sales_text or int(card.monthly_sales_value)}")
        elif card.monthly_sales_value >= 800:
            score += 7
            reasons.append(f"月销验证稳定: {card.monthly_sales_text or int(card.monthly_sales_value)}")
        elif card.monthly_sales_value >= 200:
            score += 3
            reasons.append(f"月销有基础: {card.monthly_sales_text or int(card.monthly_sales_value)}")
        else:
            score -= 6
            reasons.append(f"月销偏低: {card.monthly_sales_text or int(card.monthly_sales_value)}")

    if card.commission_rate is not None:
        if card.commission_rate >= 15:
            score += 10
            reasons.append(f"佣金率高: {card.commission_rate:.0f}%")
        elif card.commission_rate >= 10:
            score += 6
            reasons.append(f"佣金率可做: {card.commission_rate:.0f}%")
        elif card.commission_rate >= 8:
            score += 2
            reasons.append(f"佣金率一般: {card.commission_rate:.0f}%")
        else:
            score -= 6
            reasons.append(f"佣金率偏低: {card.commission_rate:.0f}%")

    if card.estimated_earnings is not None:
        if card.estimated_earnings >= 20:
            score += 6
            reasons.append(f"单件预估收益高: {card.estimated_earnings:.1f}")
        elif card.estimated_earnings >= 10:
            score += 4
            reasons.append(f"单件预估收益可接受: {card.estimated_earnings:.1f}")

    if card.shop_score is not None:
        if card.shop_score >= 88:
            score += 8
            reasons.append(f"店铺分高: {card.shop_score:.0f}分")
        elif card.shop_score >= 84:
            score += 5
            reasons.append(f"店铺分尚可: {card.shop_score:.0f}分")
        elif card.shop_score < 80:
            score -= 8
            reasons.append(f"店铺分偏低: {card.shop_score:.0f}分")

    if "流量扶持" in card.raw_text:
        score += 4
        reasons.append("带流量扶持")
    if "运费险" in card.raw_text:
        score += 2
        reasons.append("带运费险")
    if "包邮" in card.raw_text:
        score += 2
        reasons.append("包邮")
    if "现货" in card.raw_text:
        score += 2
        reasons.append("现货")
    if card.ranking_tag:
        score += 6
        reasons.append("榜单背书: " + card.ranking_tag)
    if "大码" in card.title:
        score -= 2
        reasons.append("大码款偏细分人群")

    card.score = score
    card.reasons = reasons
    set_decision(card)


def extract_metric_block(lines: list[str], label: str) -> dict[str, Any]:
    try:
        start = lines.index(label)
    except ValueError:
        return {}
    data: dict[str, Any] = {"overall": lines[start + 1] if start + 1 < len(lines) else ""}
    channels: dict[str, str] = {}
    pos = start + 2
    while pos < len(lines):
        key = lines[pos]
        if key in DETAIL_SECTION_LABELS:
            break
        if pos + 1 >= len(lines):
            break
        value = lines[pos + 1]
        if value in DETAIL_SECTION_LABELS:
            break
        channels[key] = value
        pos += 2
    data["channels"] = channels
    return data


def extract_detail_promotion_text(page: Page) -> str:
    try:
        return page.evaluate(
            """({ selectors, labels }) => {
                let bestText = "";
                let bestScore = -1;
                for (const selector of selectors) {
                    for (const el of document.querySelectorAll(selector)) {
                        const text = (el.innerText || "").trim();
                        if (!text) continue;
                        const score = labels.filter(label => text.includes(label)).length;
                        if (score > bestScore || (score === bestScore && text.length > bestText.length)) {
                            bestScore = score;
                            bestText = text;
                        }
                    }
                }
                return bestScore >= 4 ? bestText : "";
            }""",
            {
                "selectors": list(DETAIL_PROMOTION_SELECTORS),
                "labels": list(DETAIL_METRIC_LABELS),
            },
        )
    except Exception:
        return ""


def collect_detail_page_snapshot(page: Page) -> tuple[str, dict[str, Any]]:
    body_text = page.locator("body").inner_text(timeout=15000)
    promotion_text = extract_detail_promotion_text(page)
    combined_text = "\n".join(part for part in (body_text, promotion_text) if part)
    analyzed = analyze_detail_text(body_text, promotion_text)
    return combined_text, analyzed


def analyze_detail_text(text: str, promotion_text: str = "") -> dict[str, Any]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    metric_lines = [line.strip() for line in promotion_text.splitlines() if line.strip()] or lines
    data = {
        "ready": False,
        "title": "",
        "price_text": "",
        "commission_rate_text": "",
        "estimated_earnings_text": "",
        "shop_name": "",
        "shop_score_text": "",
        "sales_channel_text": "",
        "content_mode_text": "",
    }

    metrics = {
        "总销售额": extract_metric_block(metric_lines, "总销售额"),
        "总销量": extract_metric_block(metric_lines, "总销量"),
        "出单达人数": extract_metric_block(metric_lines, "出单达人数"),
        "出单内容数": extract_metric_block(metric_lines, "出单内容数"),
        "下单转化率": extract_metric_block(metric_lines, "下单转化率"),
        "浏览量": extract_metric_block(metric_lines, "浏览量"),
    }

    for idx, line in enumerate(lines):
        if line == "复制链接" and idx > 0:
            data["title"] = lines[idx - 1]
            break

    try:
        i = lines.index("到手价")
        data["price_text"] = lines[i + 1]
    except ValueError:
        pass
    except IndexError:
        pass

    for idx, line in enumerate(lines):
        if line.endswith("分") and idx > 0 and lines[idx - 1] == "进店":
            if idx >= 2:
                data["shop_name"] = lines[idx - 2]
            data["shop_score_text"] = line
            break
    if not data["shop_name"]:
        for idx, line in enumerate(lines):
            if line == "进店" and idx > 0:
                data["shop_name"] = lines[idx - 1]
                break

    for idx, line in enumerate(lines):
        if not data["commission_rate_text"] and line in {"佣金", "活动高佣", "团长高佣"} and idx + 1 < len(lines):
            next_line = lines[idx + 1]
            if "%" in next_line:
                data["commission_rate_text"] = next_line
            elif idx + 2 < len(lines):
                data["commission_rate_text"] = next_line + lines[idx + 2]
        if line.startswith("赚") and not data["estimated_earnings_text"]:
            data["estimated_earnings_text"] = line

    for idx, line in enumerate(metric_lines):
        if line == "销售渠道":
            for candidate in metric_lines[idx + 1 : idx + 8]:
                if candidate.startswith("以") and "占比" in candidate:
                    data["sales_channel_text"] = candidate
                    break
        if line == "达人带货方式":
            for candidate in metric_lines[idx + 1 : idx + 8]:
                if candidate.startswith("以") and "占比" in candidate:
                    data["content_mode_text"] = candidate
                    break

    data["metrics"] = metrics
    data["ready"] = bool(
        data["title"]
        and metrics["总销售额"].get("overall")
        and metrics["总销量"].get("overall")
        and metrics["浏览量"].get("overall")
    )
    return data


def apply_detail_adjustment(card: CardRecord) -> None:
    if not card.detail_probe.detail_ready:
        return

    detail = card.detail_probe.detail_data
    metrics = detail.get("metrics", {})
    reasons = card.reasons
    score = card.score

    video_mode_text = detail.get("content_mode_text", "")
    video_mode_share = parse_percent_from_sentence(video_mode_text or "")
    if video_mode_share is not None:
        if video_mode_share >= 70:
            score += 12
            reasons.append(f"详情页显示视频带货占比高: {video_mode_share:.2f}%")
        elif video_mode_share >= 50:
            score += 8
            reasons.append(f"详情页显示视频带货占比较高: {video_mode_share:.2f}%")
        elif video_mode_share < 35:
            score -= 8
            reasons.append(f"详情页显示视频带货占比偏低: {video_mode_share:.2f}%")

    sales = metrics.get("总销量", {})
    video_sales_text = sales.get("channels", {}).get("视频", "")
    video_sales_value = parse_range_mid(video_sales_text)
    if video_sales_value is not None:
        if video_sales_value >= 500:
            score += 6
            reasons.append(f"视频销量基础强: {video_sales_text}")
        elif video_sales_value >= 100:
            score += 3
            reasons.append(f"视频销量可做: {video_sales_text}")

    creators = metrics.get("出单达人数", {})
    video_creator_text = creators.get("channels", {}).get("视频", "")
    video_creator_value = parse_range_mid(video_creator_text)
    if video_creator_value is not None:
        if video_creator_value >= 30:
            score += 5
            reasons.append(f"视频出单达人多: {video_creator_text}")
        elif video_creator_value >= 10:
            score += 2
            reasons.append(f"视频出单达人有基础: {video_creator_text}")

    contents = metrics.get("出单内容数", {})
    video_content_text = contents.get("channels", {}).get("视频", "")
    video_content_value = parse_range_mid(video_content_text)
    if video_content_value is not None:
        if video_content_value >= 40:
            score += 4
            reasons.append(f"视频出单内容多: {video_content_text}")
        elif video_content_value >= 15:
            score += 2
            reasons.append(f"视频出单内容有基础: {video_content_text}")

    conversion = metrics.get("下单转化率", {})
    video_conversion_text = conversion.get("channels", {}).get("视频", "")
    video_conversion_value = parse_range_mid(video_conversion_text)
    if video_conversion_value is not None:
        if video_conversion_value >= 5:
            score += 4
            reasons.append(f"视频转化偏强: {video_conversion_text}")
        elif video_conversion_value < 2.5:
            score -= 3
            reasons.append(f"视频转化偏弱: {video_conversion_text}")

    views = metrics.get("浏览量", {})
    video_view_text = views.get("channels", {}).get("视频", "")
    video_view_value = parse_range_mid(video_view_text)
    if video_view_value is not None:
        if video_view_value >= 8000:
            score += 4
            reasons.append(f"视频浏览量高: {video_view_text}")
        elif video_view_value >= 2000:
            score += 2
            reasons.append(f"视频浏览量可做: {video_view_text}")

    card.score = score
    set_decision(card)


def detail_cache_key_map(page_url: str) -> tuple[str, str]:
    parsed = urlparse(page_url)
    query = parse_qs(parsed.query)
    return (
        (query.get("commodity_id") or query.get("id") or [""])[0],
        (query.get("product_id") or [""])[0],
    )


def build_detail_cache(context) -> dict[tuple[str, str], dict[str, Any]]:
    cache: dict[tuple[str, str], dict[str, Any]] = {}
    for page in context.pages:
        if DETAIL_PATH not in page.url:
            continue
        try:
            text, analyzed = collect_detail_page_snapshot(page)
        except Exception:
            continue
        if not analyzed.get("ready"):
            continue
        key = detail_cache_key_map(page.url)
        cache[key] = {
            "page_url": page.url,
            "page_text_length": len(text),
            "analysis": analyzed,
        }
    return cache


def stabilize_detail_page(page: Page, max_attempts: int = 4, wait_ms: int = 25000) -> tuple[str, dict[str, Any]]:
    last_text, last_analysis = collect_detail_page_snapshot(page)
    if last_analysis.get("ready"):
        return last_text, last_analysis

    for attempt in range(max_attempts - 1):
        page.wait_for_timeout(wait_ms)
        page.reload(wait_until="domcontentloaded", timeout=60000)
        last_text, last_analysis = collect_detail_page_snapshot(page)
        if last_analysis.get("ready"):
            return last_text, last_analysis
    return last_text, last_analysis


def find_selection_page(context) -> Page:
    for page in context.pages:
        if page.url.startswith(SELECTION_PREFIX):
            return page
    raise RuntimeError("未找到当前打开的选品页，请先把巨量百应选品广场页保持打开。")


def extract_cards(page: Page, limit: int) -> list[CardRecord]:
    page.wait_for_selector(CARD_SELECTOR, timeout=30000)
    payload = page.evaluate(
        f"""
() => {{
  const cards = Array.from(document.querySelectorAll('{CARD_SELECTOR}'))
    .map((card, index) => {{
      const rect = card.getBoundingClientRect();
      const text = (card.innerText || '').trim();
      const img = card.querySelector('img');
      return {{
        index,
        raw_text: text,
        image_url: img ? (img.currentSrc || img.src || '') : '',
        y: rect.y,
        x: rect.x,
        visible: rect.width > 100 && rect.height > 150 && rect.top < window.innerHeight + 300,
      }};
    }})
    .filter(item => item.visible && item.raw_text);
  cards.sort((a, b) => a.y - b.y || a.x - b.x);
  return cards.slice(0, {limit});
}}
"""
    )
    cards = [parse_card(item["raw_text"], item["index"], item["image_url"]) for item in payload]
    for card in cards:
        score_card(card)
    return cards


def refresh_selection_page(page: Page, wait_ms: int) -> None:
    page.bring_to_front()
    page.wait_for_timeout(wait_ms)
    page.reload(wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(wait_ms)
    page.evaluate("window.scrollTo(0, 0)")


def collect_qualified_cards(
    selection_page: Page,
    scan_limit: int,
    min_monthly_sales: float,
    batch_index: int,
    seen_signatures: set[str],
) -> list[CardRecord]:
    qualified: list[CardRecord] = []
    for card in extract_cards(selection_page, limit=scan_limit):
        if card.monthly_sales_value is None or card.monthly_sales_value < min_monthly_sales:
            continue
        signature = card_signature(card)
        if signature in seen_signatures:
            continue
        seen_signatures.add(signature)
        card.selection_batch_index = batch_index
        qualified.append(card)
    return qualified


def parse_detail_probe(
    page: Page,
    detail_cache: dict[tuple[str, str], dict[str, Any]] | None = None,
    detail_wait_ms: int = 25000,
    detail_max_attempts: int = 4,
) -> DetailProbe:
    probe = DetailProbe(attempted=True, popup_url=page.url)
    parsed = urlparse(page.url)
    query = parse_qs(parsed.query)
    probe.commodity_id = (query.get("commodity_id") or query.get("id") or [""])[0]
    probe.product_id = (query.get("product_id") or [""])[0]
    probe.shop_id = (query.get("shop_id") or [""])[0]
    cache_key = (probe.commodity_id, probe.product_id)

    if detail_cache and cache_key in detail_cache:
        cached = detail_cache[cache_key]
        probe.status = "success_from_existing_page"
        probe.message = "复用已打开的成功详情页数据"
        probe.code = 0
        probe.detail_ready = True
        probe.page_text_length = cached["page_text_length"]
        probe.detail_data = cached["analysis"]
        return probe

    responses: list[dict[str, Any]] = []

    def on_response(response) -> None:
        if "/pc/selection/decision/pack_detail" not in response.url:
            return
        try:
            payload = response.json()
        except Exception as exc:  # pragma: no cover - observational fallback
            responses.append({"status": response.status, "error": str(exc)})
            return
        responses.append(
            {
                "status": response.status,
                "post_data": response.request.post_data,
                "code": payload.get("code"),
                "msg": payload.get("msg", ""),
                "has_data": payload.get("data") is not None,
            }
        )

    page.on("response", on_response)
    try:
        text, analyzed = stabilize_detail_page(
            page,
            max_attempts=detail_max_attempts,
            wait_ms=detail_wait_ms,
        )
    finally:
        page.remove_listener("response", on_response)

    probe.page_text_length = len(text)
    probe.request_payloads = responses
    if analyzed.get("ready"):
        probe.status = "success"
        probe.message = "详情页已刷出可解析数据"
        probe.code = 0
        probe.detail_ready = True
        probe.detail_data = analyzed
        return probe

    if detail_cache and cache_key in detail_cache:
        cached = detail_cache[cache_key]
        probe.status = "success_from_existing_page"
        probe.message = "复用已打开的成功详情页数据"
        probe.code = 0
        probe.detail_ready = True
        probe.page_text_length = cached["page_text_length"]
        probe.detail_data = cached["analysis"]
        return probe

    if not responses:
        probe.status = "no_request_captured"
        probe.message = "未捕获到详情接口请求"
        return probe

    success = next((item for item in responses if item.get("code") == 0 and item.get("has_data")), None)
    if success:
        probe.status = "detail_api_success_unparsed"
        probe.message = "详情接口返回成功，但页面仍未刷出可解析数据"
        probe.code = 0
        return probe

    last = responses[-1]
    probe.code = last.get("code")
    probe.message = str(last.get("msg") or "")
    if probe.code == 11001:
        probe.status = "detail_api_unstable"
    else:
        probe.status = "detail_api_error"
    return probe


def probe_card_detail(
    selection_page: Page,
    card: CardRecord,
    detail_wait_ms: int,
    detail_max_attempts: int,
    keep_success_tab: bool = True,
) -> DetailProbe:
    locator = selection_page.locator(CARD_SELECTOR).nth(card.card_index)
    locator.scroll_into_view_if_needed(timeout=10000)
    with selection_page.expect_popup(timeout=10000) as popup_info:
        locator.click(timeout=10000)
    popup = popup_info.value
    try:
        popup.wait_for_load_state("domcontentloaded", timeout=30000)
    except PlaywrightTimeoutError:
        pass
    detail_cache = build_detail_cache(selection_page.context)
    probe = parse_detail_probe(
        popup,
        detail_cache=detail_cache,
        detail_wait_ms=detail_wait_ms,
        detail_max_attempts=detail_max_attempts,
    )
    if not (keep_success_tab and probe.detail_ready):
        popup.close()
    return probe


def summarize_run(cards: list[CardRecord], selection_batches_used: int, min_monthly_sales: float) -> dict[str, Any]:
    success_statuses = {"success", "success_from_existing_page"}
    return {
        "total_cards": len(cards),
        "selection_batches_used": selection_batches_used,
        "min_monthly_sales": min_monthly_sales,
        "fit_count": sum(1 for card in cards if card.decision == "适合"),
        "trial_count": sum(1 for card in cards if card.decision == "可试"),
        "cautious_count": sum(1 for card in cards if card.decision == "谨慎"),
        "detail_success_count": sum(1 for card in cards if card.detail_probe.status in success_statuses),
        "detail_partial_count": sum(1 for card in cards if card.detail_probe.status == "detail_api_success_unparsed"),
        "detail_unstable_count": sum(1 for card in cards if card.detail_probe.status == "detail_api_unstable"),
        "detail_not_attempted_count": sum(1 for card in cards if not card.detail_probe.attempted),
    }


def write_csv(cards: list[CardRecord], target: Path) -> None:
    rows = []
    for card in cards:
        rows.append(
            {
                "card_index": card.card_index,
                "selection_batch_index": card.selection_batch_index,
                "title": card.title,
                "decision": card.decision,
                "score": card.score,
                "confidence": card.confidence,
                "price": card.price,
                "monthly_sales_text": card.monthly_sales_text,
                "commission_rate": card.commission_rate,
                "estimated_earnings": card.estimated_earnings,
                "shop_name": card.shop_name,
                "shop_score": card.shop_score,
                "ranking_tag": card.ranking_tag,
                "tags": " | ".join(card.tags),
                "detail_probe_status": card.detail_probe.status,
                "detail_probe_message": card.detail_probe.message,
                "commodity_id": card.detail_probe.commodity_id,
                "product_id": card.detail_probe.product_id,
                "shop_id": card.detail_probe.shop_id,
                "detail_ready": card.detail_probe.detail_ready,
                "detail_video_mode": card.detail_probe.detail_data.get("content_mode_text", ""),
                "detail_sales_channel": card.detail_probe.detail_data.get("sales_channel_text", ""),
                "detail_video_sales": card.detail_probe.detail_data.get("metrics", {}).get("总销量", {}).get("channels", {}).get("视频", ""),
                "detail_video_creators": card.detail_probe.detail_data.get("metrics", {}).get("出单达人数", {}).get("channels", {}).get("视频", ""),
                "detail_video_contents": card.detail_probe.detail_data.get("metrics", {}).get("出单内容数", {}).get("channels", {}).get("视频", ""),
                "detail_video_conversion": card.detail_probe.detail_data.get("metrics", {}).get("下单转化率", {}).get("channels", {}).get("视频", ""),
                "detail_video_views": card.detail_probe.detail_data.get("metrics", {}).get("浏览量", {}).get("channels", {}).get("视频", ""),
            }
        )
    with target.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()) if rows else [])
        if rows:
            writer.writeheader()
            writer.writerows(rows)


def write_markdown(cards: list[CardRecord], summary: dict[str, Any], target: Path) -> None:
    lines = [
        "# Buyin Short Video Test",
        "",
        f"- Sample size: {summary['total_cards']}",
        f"- Selection batches used: {summary['selection_batches_used']}",
        f"- Min monthly sales filter: {summary['min_monthly_sales']}",
        f"- Suitable: {summary['fit_count']}",
        f"- Trial: {summary['trial_count']}",
        f"- Cautious: {summary['cautious_count']}",
        f"- Detail ready success: {summary['detail_success_count']}",
        f"- Detail API success but unparsed: {summary['detail_partial_count']}",
        f"- Detail API unstable: {summary['detail_unstable_count']}",
        "",
    ]
    for card in cards:
        lines.extend(
            [
                f"## {card.card_index}. {card.title}",
                f"- Selection batch: {card.selection_batch_index + 1}",
                f"- Decision: {card.decision} ({card.score})",
                f"- Price: {card.price if card.price is not None else 'n/a'}",
                f"- Monthly sales: {card.monthly_sales_text or 'n/a'}",
                f"- Commission: {card.commission_rate if card.commission_rate is not None else 'n/a'}%",
                f"- Estimated earnings: {card.estimated_earnings if card.estimated_earnings is not None else 'n/a'}",
                f"- Shop: {card.shop_name or 'n/a'} / {card.shop_score if card.shop_score is not None else 'n/a'}",
                f"- IDs: commodity={card.detail_probe.commodity_id or 'n/a'} product={card.detail_probe.product_id or 'n/a'} shop={card.detail_probe.shop_id or 'n/a'}",
                f"- Detail probe: {card.detail_probe.status} {card.detail_probe.message}".strip(),
                f"- Detail video mode: {card.detail_probe.detail_data.get('content_mode_text', 'n/a')}",
                f"- Detail video sales: {card.detail_probe.detail_data.get('metrics', {}).get('总销量', {}).get('channels', {}).get('视频', 'n/a')}",
                f"- Reasons: {'; '.join(card.reasons)}",
                "",
            ]
        )
    target.write_text("\n".join(lines), encoding="utf-8")


def run(
    limit: int,
    detail_probe_limit: int,
    stop_after_unstable: int,
    detail_wait_ms: int,
    detail_max_attempts: int,
    min_monthly_sales: float,
    selection_batches: int,
    selection_refresh_wait_ms: int,
    detail_between_items_wait_ms: int,
) -> Path:
    run_dir = ensure_runs_dir()
    cards: list[CardRecord] = []
    seen_signatures: set[str] = set()
    selection_batches_used = 0

    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(CDP_URL)
        context = browser.contexts[0]
        selection_page = find_selection_page(context)
        unstable_count = 0
        detail_probes_used = 0
        effective_detail_probe_limit = limit if detail_probe_limit <= 0 else detail_probe_limit
        scan_limit = max(limit * 3, max(effective_detail_probe_limit, 1) * 3, 20)

        selection_page.wait_for_timeout(selection_refresh_wait_ms)
        for batch_index in range(selection_batches):
            selection_batches_used = batch_index + 1
            qualified_cards = collect_qualified_cards(
                selection_page,
                scan_limit=scan_limit,
                min_monthly_sales=min_monthly_sales,
                batch_index=batch_index,
                seen_signatures=seen_signatures,
            )

            for card in qualified_cards:
                if len(cards) >= limit:
                    break
                if detail_probes_used < effective_detail_probe_limit:
                    if detail_probes_used > 0 and detail_between_items_wait_ms > 0:
                        selection_page.wait_for_timeout(detail_between_items_wait_ms)
                    card.detail_probe = probe_card_detail(
                        selection_page,
                        card,
                        detail_wait_ms=detail_wait_ms,
                        detail_max_attempts=detail_max_attempts,
                        keep_success_tab=True,
                    )
                    detail_probes_used += 1
                    apply_detail_adjustment(card)
                    if card.detail_probe.status == "detail_api_unstable":
                        unstable_count += 1
                        if unstable_count >= stop_after_unstable:
                            selection_page.wait_for_timeout(max(detail_wait_ms, detail_between_items_wait_ms))
                            unstable_count = 0
                    else:
                        unstable_count = 0
                cards.append(card)

            if len(cards) >= limit:
                break
            if batch_index + 1 < selection_batches:
                refresh_selection_page(selection_page, selection_refresh_wait_ms)
        browser.close()

    summary = summarize_run(cards, selection_batches_used=selection_batches_used, min_monthly_sales=min_monthly_sales)
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "summary": summary,
        "cards": [asdict(card) for card in cards],
    }

    (run_dir / "buyin_short_video_test.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    write_csv(cards, run_dir / "buyin_short_video_test.csv")
    write_markdown(cards, summary, run_dir / "buyin_short_video_test.md")
    return run_dir


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a first-pass Buyin short-video selection test.")
    parser.add_argument("--limit", type=int, default=10, help="Maximum number of qualified cards to collect across all selection batches.")
    parser.add_argument(
        "--min-monthly-sales",
        type=float,
        default=1000,
        help="Only collect products whose selection-page monthly sales are at least this value.",
    )
    parser.add_argument(
        "--selection-batches",
        type=int,
        default=1,
        help="Maximum number of selection-page batches to inspect, counting the current page as the first batch.",
    )
    parser.add_argument(
        "--selection-refresh-wait-ms",
        type=int,
        default=4000,
        help="Wait time before and after refreshing the selection page for the next batch.",
    )
    parser.add_argument(
        "--detail-probe-limit",
        type=int,
        default=0,
        help="Maximum number of collected cards to probe via the detail page across all selection batches. Use 0 to probe all collected cards.",
    )
    parser.add_argument(
        "--stop-after-unstable",
        type=int,
        default=3,
        help="After this many consecutive 11001 errors, pause before continuing with later products.",
    )
    parser.add_argument(
        "--detail-between-items-wait-ms",
        type=int,
        default=5000,
        help="Wait time between detail-page attempts for different products.",
    )
    parser.add_argument(
        "--detail-wait-ms",
        type=int,
        default=25000,
        help="Wait time before each detail-page refresh attempt.",
    )
    parser.add_argument(
        "--detail-max-attempts",
        type=int,
        default=4,
        help="Maximum attempts per detail page, including the initial check.",
    )
    args = parser.parse_args()

    run_dir = run(
        limit=max(1, args.limit),
        detail_probe_limit=max(0, args.detail_probe_limit),
        stop_after_unstable=max(1, args.stop_after_unstable),
        detail_wait_ms=max(1000, args.detail_wait_ms),
        detail_max_attempts=max(1, args.detail_max_attempts),
        min_monthly_sales=max(0, args.min_monthly_sales),
        selection_batches=max(1, args.selection_batches),
        selection_refresh_wait_ms=max(0, args.selection_refresh_wait_ms),
        detail_between_items_wait_ms=max(0, args.detail_between_items_wait_ms),
    )
    print(run_dir)


if __name__ == "__main__":
    main()
