import argparse
import base64
import hashlib
from http.client import HTTPException
import json
import math
import os
from pathlib import Path
import re
import sys
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parent
API_URL = "https://openrouter.ai/api/v1/responses"


def parse_model_json(text: str) -> tuple[object, str]:
    fenced = re.fullmatch(r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```", text.strip(), re.DOTALL | re.IGNORECASE)
    return json.loads(fenced.group(1) if fenced else text), "markdown_fence" if fenced else "strict"


def parse_response(result: dict) -> None:
    """Keep the original response even when the envelope or model JSON is invalid."""
    result["error"] = None
    result["parsed_json"] = None
    result["json_parse_mode"] = None
    try:
        response = json.loads(result["raw_response"])
        if not isinstance(response, dict):
            raise ValueError("API response must be an object")
        result["response"] = response
        result["metadata"]["returned_model"] = response.get("model")
        result["metadata"]["returned_provider"] = response.get("provider")
        usage = response.get("usage")
        result["metadata"]["usage"] = usage
        result["metadata"]["cost_usd"] = (
            usage.get("cost") if isinstance(usage, dict) else None
        )
        texts = []
        for item in response.get("output", []):
            if item.get("type") == "message" and item.get("role") == "assistant":
                for part in item.get("content", []):
                    if part.get("type") == "output_text":
                        texts.append(part["text"])
        result["raw_model_text"] = "".join(texts)
        if result["http_status"] >= 400 or response.get("error"):
            raise ValueError("OpenRouter returned an API error")
        if response.get("status") != "completed":
            raise ValueError("Response is not completed; inspect status and incomplete_details")
        if not result["raw_model_text"]:
            raise ValueError("No assistant output_text in API response")
        result["parsed_json"], result["json_parse_mode"] = parse_model_json(result["raw_model_text"])
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        result["error"] = f"Response parsing failed: {exc}"


def run_request(payload: dict, api_key: str, timeout: float, metadata: dict) -> dict:
    request = Request(
        API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    result = {
        "metadata": metadata,
        "http_status": None,
        "raw_response": None,
        "response": None,
        "raw_model_text": None,
        "parsed_json": None,
        "error": None,
    }
    started = time.perf_counter()
    try:
        try:
            with urlopen(request, timeout=timeout) as response:
                result["http_status"] = response.status
                result["raw_response"] = response.read().decode("utf-8", errors="replace")
        except HTTPError as exc:
            result["http_status"] = exc.code
            result["raw_response"] = exc.read().decode("utf-8", errors="replace")
        parse_response(result)
    except (URLError, OSError, HTTPException) as exc:
        result["error"] = f"Network request failed: {exc}"
    finally:
        metadata["elapsed_seconds"] = time.perf_counter() - started
    return result


def main(argv: list[str] | None = None) -> int:
    load_dotenv(ROOT / ".env")  # Environment variables take precedence.
    parser = argparse.ArgumentParser(description="Анализ локального MP4 через OpenRouter")
    parser.add_argument("video", type=Path, help="Разрешённый для отправки MP4-файл")
    parser.add_argument("--model", default=os.getenv("OPENROUTER_MODEL"))
    parser.add_argument("--provider", default=os.getenv("OPENROUTER_PROVIDER"),
                        help="Slug провайдера; пустая строка — автоматический выбор")
    parser.add_argument("--output", type=Path, help="Новый JSON-файл (по умолчанию results/<время>.json)")
    parser.add_argument("--timeout", type=float, default=300, help="Сетевой таймаут в секундах")
    parser.add_argument("--dry-run", action="store_true", help="Проверить вход без сети и записи результата")
    args = parser.parse_args(argv)
    if not args.model or not args.model.strip():
        parser.error("Задайте OPENROUTER_MODEL в .env/окружении или --model")
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout должен быть положительным конечным числом")
    if args.video.suffix.lower() != ".mp4" or not args.video.is_file():
        parser.error("Укажите существующий локальный MP4-файл")
    try:
        video = args.video.read_bytes()
        if not video:
            parser.error("Видео пустое")
        prompt_bytes = (ROOT / "prompts/video_analysis.txt").read_bytes()
        prompt = prompt_bytes.decode("utf-8")
        if not prompt.strip():
            parser.error("Промпт пустой")
    except (OSError, UnicodeError) as exc:
        parser.error(f"Не удалось прочитать входные файлы: {exc}")
    provider = (args.provider or "").strip() or None
    metadata = {
        "requested_model": args.model,
        "requested_provider": provider,
        "returned_model": None,
        "returned_provider": None,
        "prompt_sha256": hashlib.sha256(prompt_bytes).hexdigest(),
        "video_filename": args.video.name,
        "video_sha256": hashlib.sha256(video).hexdigest(),
        "video_size_bytes": len(video),
        "started_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": None,
        "usage": None,
        "cost_usd": None,
        "audio_processing_confirmed": None,
    }
    if args.dry_run:
        print(json.dumps(metadata, ensure_ascii=False, indent=2))
        print("Проверка завершена. Сетевые запросы не выполнялись.")
        return 0
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        parser.error("Задайте OPENROUTER_API_KEY в .env или окружении")
    payload = {
        "model": args.model,
        "stream": False,
        "input": [{"role": "user", "content": [
            {"type": "input_text", "text": prompt},
            {"type": "input_video", "video_url": "data:video/mp4;base64," +
             base64.b64encode(video).decode("ascii")},
        ]}],
    }
    if provider:
        payload["provider"] = {"only": [provider], "allow_fallbacks": False}
    output = args.output or ROOT / "results" / (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ") + ".json"
    )
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        # Reserve a writable file before spending money; never overwrite a prior run.
        with output.open("x", encoding="utf-8") as file:
            print(f"Отправляю {args.video.name} в {args.model}…", file=sys.stderr)
            result = run_request(payload, api_key, args.timeout, metadata)
            json.dump(result, file, ensure_ascii=False, indent=2)
            file.write("\n")
    except OSError as exc:
        print(f"Ошибка сохранения {output}: {exc}", file=sys.stderr)
        return 1
    print(f"Результат сохранён: {output}")
    if result["error"]:
        print(f"Ошибка анализа: {result['error']}", file=sys.stderr)
        return 1
    print(f"Время запроса: {metadata['elapsed_seconds']:.2f} с; стоимость (USD): {metadata['cost_usd']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
