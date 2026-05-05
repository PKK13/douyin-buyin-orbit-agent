from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib import request


DEFAULT_PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "review_system.txt"


def load_input(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict) and isinstance(payload.get("cards"), list):
        cards = payload["cards"]
        normalized: list[dict[str, Any]] = []
        for card in cards:
            detail_probe = card.get("detail_probe") or {}
            normalized.append(
                {
                    "title": card.get("title"),
                    "price": card.get("price"),
                    "monthly_sales": card.get("monthly_sales_value"),
                    "commission_rate": card.get("commission_rate"),
                    "estimated_earnings": card.get("estimated_earnings"),
                    "shop_score": card.get("shop_score"),
                    "decision": card.get("decision"),
                    "score": card.get("score"),
                    "detail_status": detail_probe.get("status"),
                    "reasons": card.get("reasons", []),
                }
            )
        return normalized
    raise SystemExit("Unsupported input format. Expected a list or a top-level 'cards' field.")


def build_user_prompt(cards: list[dict[str, Any]]) -> str:
    compact_cards = []
    for idx, card in enumerate(cards, start=1):
        compact_cards.append(
            {
                "rank_hint": idx,
                "title": card.get("title"),
                "price": card.get("price"),
                "monthly_sales": card.get("monthly_sales"),
                "commission_rate": card.get("commission_rate"),
                "estimated_earnings": card.get("estimated_earnings"),
                "shop_score": card.get("shop_score"),
                "decision": card.get("decision"),
                "score": card.get("score"),
                "detail_status": card.get("detail_status"),
                "reasons": card.get("reasons", []),
            }
        )
    return (
        "Review the following shortlisted product candidates for a Douyin short-video workflow.\n\n"
        + json.dumps(compact_cards, ensure_ascii=False, indent=2)
    )


def read_system_prompt(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


def chat_completion(
    *,
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    temperature: float,
) -> str:
    endpoint = base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "temperature": temperature,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    body = json.dumps(payload).encode("utf-8")
    req = request.Request(
        endpoint,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with request.urlopen(req, timeout=120) as response:
        raw = response.read().decode("utf-8")
    data = json.loads(raw)
    return data["choices"][0]["message"]["content"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Run an LLM second-pass review on shortlisted product candidates.")
    parser.add_argument("--input", required=True, help="Path to a review input JSON file.")
    parser.add_argument("--output", help="Optional output Markdown path.")
    parser.add_argument("--prompt", default=str(DEFAULT_PROMPT_PATH), help="Path to the system prompt.")
    parser.add_argument("--base-url", default=os.environ.get("LLM_BASE_URL", ""), help="OpenAI-compatible base URL ending in /v1.")
    parser.add_argument("--api-key", default=os.environ.get("LLM_API_KEY", ""), help="API key for the target LLM endpoint.")
    parser.add_argument("--model", default=os.environ.get("LLM_MODEL", ""), help="Model name.")
    parser.add_argument("--temperature", type=float, default=0.2, help="Sampling temperature.")
    parser.add_argument("--dry-run", action="store_true", help="Print the generated prompt without calling the API.")
    args = parser.parse_args()

    input_path = Path(args.input).resolve()
    prompt_path = Path(args.prompt).resolve()
    cards = load_input(input_path)
    system_prompt = read_system_prompt(prompt_path)
    user_prompt = build_user_prompt(cards)

    if args.dry_run:
        print("# System Prompt\n")
        print(system_prompt)
        print("\n# User Prompt\n")
        print(user_prompt)
        return

    if not args.base_url or not args.api_key or not args.model:
        raise SystemExit("Missing LLM_BASE_URL, LLM_API_KEY, or LLM_MODEL. Use env vars or CLI flags.")

    content = chat_completion(
        base_url=args.base_url,
        api_key=args.api_key,
        model=args.model,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        temperature=args.temperature,
    )

    output = (
        f"# LLM Review\n\n"
        f"- Generated at: `{datetime.now().isoformat(timespec='seconds')}`\n"
        f"- Model: `{args.model}`\n"
        f"- Input: `{input_path}`\n\n"
        f"{content.strip()}\n"
    )

    if args.output:
        output_path = Path(args.output).resolve()
        output_path.write_text(output, encoding="utf-8")
        sidecar = output_path.with_suffix(".json")
        sidecar.write_text(
            json.dumps(
                {
                    "generated_at": datetime.now().isoformat(timespec="seconds"),
                    "model": args.model,
                    "input": str(input_path),
                    "output_markdown": str(output_path),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    else:
        print(output)


if __name__ == "__main__":
    main()
