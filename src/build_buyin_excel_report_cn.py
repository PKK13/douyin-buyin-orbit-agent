from __future__ import annotations

import argparse
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pandas as pd
from openpyxl.utils import get_column_letter


STATUS_MAP = {
    "success": "新打开详情页抓取成功",
    "success_from_existing_page": "复用已打开成功详情页",
    "detail_api_success_unparsed": "接口成功但页面未解析完成",
    "detail_api_unstable": "详情页不稳定/返回11001",
    "detail_api_error": "详情接口报错",
    "no_request_captured": "未捕获到详情请求",
    "not_attempted": "未尝试抓取详情",
    "skipped_after_repeated_unstable_errors": "连续不稳定后跳过",
}

SUMMARY_RENAME = {
    "run_name": "采集轮次",
    "run_dir": "结果目录",
    "generated_at": "生成时间",
    "total_cards": "商品数量",
    "selection_batches_used": "选品页批次数",
    "min_monthly_sales": "月销筛选下限",
    "fit_count": "适合数量",
    "trial_count": "可试数量",
    "cautious_count": "谨慎数量",
    "detail_success_count": "详情成功数量",
    "detail_partial_count": "接口成功但未解析数量",
    "detail_unstable_count": "详情不稳定数量",
    "detail_not_attempted_count": "未抓详情数量",
}

DETAIL_COLS_RENAME = {
    "run_name": "采集轮次",
    "run_dir": "结果目录",
    "generated_at": "生成时间",
    "selection_batch": "选品页批次",
    "card_index": "页面卡片序号",
    "title": "商品标题",
    "decision": "脚本判断",
    "score": "脚本评分",
    "confidence": "置信度",
    "price": "价格",
    "monthly_sales_text": "月销量",
    "monthly_sales_value": "月销量数值",
    "commission_rate": "佣金率(%)",
    "estimated_earnings": "预估单件收益",
    "shop_name": "店铺名",
    "shop_score": "店铺评分",
    "ranking_tag": "榜单标签",
    "commodity_id": "商品ID",
    "product_id": "产品ID",
    "shop_id": "店铺ID",
    "detail_probe_status": "详情状态代码",
    "detail_probe_message": "详情状态说明",
    "detail_ready": "是否抓到完整详情",
    "sales_channel_text": "销售渠道结论",
    "content_mode_text": "达人带货方式结论",
    "detail_total_sales": "总销售额",
    "detail_live_sales": "直播销售额",
    "detail_video_sales": "视频销售额",
    "detail_image_text_sales": "图文销售额",
    "detail_window_sales": "橱窗销售额",
    "detail_total_volume": "总销量",
    "detail_live_volume": "直播销量",
    "detail_video_volume": "视频销量",
    "detail_image_text_volume": "图文销量",
    "detail_window_volume": "橱窗销量",
    "detail_total_creators": "出单达人数",
    "detail_live_creators": "直播出单达人数",
    "detail_video_creators": "视频出单达人数",
    "detail_image_text_creators": "图文出单达人数",
    "detail_window_creators": "橱窗出单达人数",
    "detail_total_contents": "出单内容数",
    "detail_live_contents": "直播出单内容数",
    "detail_video_contents": "视频出单内容数",
    "detail_image_text_contents": "图文出单内容数",
    "detail_window_contents": "橱窗出单内容数",
    "detail_total_conversion": "下单转化率",
    "detail_live_conversion": "直播转化率",
    "detail_video_conversion": "视频转化率",
    "detail_image_text_conversion": "图文转化率",
    "detail_window_conversion": "橱窗转化率",
    "detail_total_views": "浏览量",
    "detail_live_views": "直播浏览量",
    "detail_video_views": "视频浏览量",
    "detail_image_text_views": "图文浏览量",
    "detail_window_views": "橱窗浏览量",
    "tags": "标签",
    "reasons": "选品理由",
    "image_url": "图片地址",
    "popup_url": "详情页地址",
    "source_row_count": "出现次数",
}


def normalize_id(value) -> str:
    if pd.isna(value) or value == "":
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return str(value)
    text = str(value).strip()
    if not text:
        return ""
    try:
        if "e+" in text.lower():
            return format(Decimal(text), "f").rstrip("0").rstrip(".")
    except InvalidOperation:
        return text
    return text


def autosize_sheet(writer: pd.ExcelWriter, sheet_name: str, frame: pd.DataFrame) -> None:
    sheet = writer.sheets[sheet_name]
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for idx, column in enumerate(frame.columns, start=1):
        values = [str(column)]
        values.extend(str(value) for value in frame[column].head(200).fillna(""))
        width = min(max(len(value) for value in values) + 2, 48)
        sheet.column_dimensions[get_column_letter(idx)].width = width


def build_readme_sheet() -> pd.DataFrame:
    return pd.DataFrame(
        [
            ["文件说明", "这是整理后的中文版本，适合直接筛商品和看详情结果。"],
            ["候选商品汇总", "去重后的候选商品池，优先保留抓到完整详情的同款商品。"],
            ["详情成功商品", "只保留真正抓到完整详情页数据的商品，最适合重点看。"],
            ["全部采集明细", "所有采集记录，不去重，适合回溯是哪一轮抓到的。"],
            ["详情状态", "复用已打开成功详情页 / 新打开详情页抓取成功 = 比较可信。"],
            ["详情状态", "详情页不稳定/返回11001 = 网站限制或页面异常，暂时没拿到完整详情。"],
            ["详情状态", "未尝试抓取详情 = 只做了选品页候选采集，还没进详情页。"],
            ["怎么看", "先看“详情成功商品”，再看“候选商品汇总”。"],
        ],
        columns=["项目", "说明"],
    )


def translate_common(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    if "detail_probe_status" in out.columns:
        out["detail_probe_status"] = out["detail_probe_status"].map(lambda x: STATUS_MAP.get(x, x))
    if "detail_ready" in out.columns:
        out["detail_ready"] = out["detail_ready"].map(lambda x: "是" if bool(x) else "否")
    for col in ("commodity_id", "product_id", "shop_id"):
        if col in out.columns:
            out[col] = out[col].map(normalize_id)
    return out


def build_cn_workbook(source_path: Path, output_path: Path) -> Path:
    summary_df = pd.read_excel(source_path, sheet_name="run_summary")
    all_cards_df = pd.read_excel(source_path, sheet_name="all_cards")
    unique_df = pd.read_excel(source_path, sheet_name="unique_products")
    detail_df = pd.read_excel(source_path, sheet_name="detail_ready")

    summary_df = summary_df.rename(columns=SUMMARY_RENAME)
    all_cards_df = translate_common(all_cards_df).rename(columns=DETAIL_COLS_RENAME)
    unique_df = translate_common(unique_df).rename(columns=DETAIL_COLS_RENAME)
    detail_df = translate_common(detail_df).rename(columns=DETAIL_COLS_RENAME)

    summary_cols = [
        "采集轮次",
        "生成时间",
        "商品数量",
        "选品页批次数",
        "月销筛选下限",
        "适合数量",
        "可试数量",
        "谨慎数量",
        "详情成功数量",
        "接口成功但未解析数量",
        "详情不稳定数量",
        "未抓详情数量",
        "结果目录",
    ]
    summary_df = summary_df[[col for col in summary_cols if col in summary_df.columns]]

    candidate_cols = [
        "商品标题",
        "脚本判断",
        "脚本评分",
        "价格",
        "月销量",
        "佣金率(%)",
        "预估单件收益",
        "店铺名",
        "店铺评分",
        "榜单标签",
        "商品ID",
        "产品ID",
        "店铺ID",
        "详情状态代码",
        "详情状态说明",
        "是否抓到完整详情",
        "销售渠道结论",
        "达人带货方式结论",
        "总销售额",
        "总销量",
        "出单达人数",
        "出单内容数",
        "下单转化率",
        "浏览量",
        "视频销售额",
        "视频销量",
        "视频出单达人数",
        "视频出单内容数",
        "视频转化率",
        "视频浏览量",
        "标签",
        "选品理由",
        "采集轮次",
        "选品页批次",
        "结果目录",
    ]

    detail_cols = [
        "商品标题",
        "商品ID",
        "产品ID",
        "店铺ID",
        "价格",
        "月销量",
        "佣金率(%)",
        "预估单件收益",
        "店铺名",
        "店铺评分",
        "销售渠道结论",
        "达人带货方式结论",
        "总销售额",
        "直播销售额",
        "视频销售额",
        "图文销售额",
        "橱窗销售额",
        "总销量",
        "直播销量",
        "视频销量",
        "图文销量",
        "橱窗销量",
        "出单达人数",
        "直播出单达人数",
        "视频出单达人数",
        "图文出单达人数",
        "橱窗出单达人数",
        "出单内容数",
        "直播出单内容数",
        "视频出单内容数",
        "图文出单内容数",
        "下单转化率",
        "直播转化率",
        "视频转化率",
        "图文转化率",
        "橱窗转化率",
        "浏览量",
        "直播浏览量",
        "视频浏览量",
        "图文浏览量",
        "橱窗浏览量",
        "脚本判断",
        "脚本评分",
        "选品理由",
        "采集轮次",
        "详情状态代码",
        "详情状态说明",
        "详情页地址",
    ]

    candidate_df = unique_df[[col for col in candidate_cols if col in unique_df.columns]].copy()
    detail_cn_df = detail_df[[col for col in detail_cols if col in detail_df.columns]].copy()
    all_cards_cn_df = all_cards_df[[col for col in candidate_cols if col in all_cards_df.columns]].copy()

    if "月销量数值" in unique_df.columns:
        candidate_df["_月销量排序"] = unique_df["月销量数值"]
        candidate_df = candidate_df.sort_values(by=["是否抓到完整详情", "_月销量排序", "脚本评分"], ascending=[False, False, False], na_position="last")
        candidate_df = candidate_df.drop(columns=["_月销量排序"])

    if "月销量数值" in all_cards_df.columns:
        all_cards_cn_df["_月销量排序"] = all_cards_df["月销量数值"]
        all_cards_cn_df = all_cards_cn_df.sort_values(by=["是否抓到完整详情", "_月销量排序", "脚本评分"], ascending=[False, False, False], na_position="last")
        all_cards_cn_df = all_cards_cn_df.drop(columns=["_月销量排序"])

    if not detail_cn_df.empty:
        detail_cn_df = detail_cn_df.drop_duplicates(subset=["商品ID", "商品标题"], keep="first")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        failed_df = candidate_df[candidate_df["是否抓到完整详情"] == "否"].copy() if "是否抓到完整详情" in candidate_df.columns else candidate_df.iloc[0:0].copy()
        build_readme_sheet().to_excel(writer, index=False, sheet_name="阅读说明")
        summary_df.to_excel(writer, index=False, sheet_name="采集汇总")
        candidate_df.to_excel(writer, index=False, sheet_name="候选商品汇总")
        detail_cn_df.to_excel(writer, index=False, sheet_name="详情成功商品")
        failed_df.to_excel(writer, index=False, sheet_name="详情未成功商品")
        all_cards_cn_df.to_excel(writer, index=False, sheet_name="全部采集明细")
        for sheet_name, frame in [
            ("阅读说明", build_readme_sheet()),
            ("采集汇总", summary_df),
            ("候选商品汇总", candidate_df),
            ("详情成功商品", detail_cn_df),
            ("详情未成功商品", failed_df),
            ("全部采集明细", all_cards_cn_df),
        ]:
            autosize_sheet(writer, sheet_name, frame)
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a Chinese-friendly Buyin Excel workbook.")
    parser.add_argument("source", help="Existing compiled workbook path")
    parser.add_argument("--output", help="Output workbook path")
    args = parser.parse_args()

    source_path = Path(args.source)
    output_path = Path(args.output) if args.output else source_path.with_name(source_path.stem + "-中文整理.xlsx")
    result = build_cn_workbook(source_path, output_path)
    print(result)


if __name__ == "__main__":
    main()
