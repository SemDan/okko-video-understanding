"""Export a static, public report without credentials or raw API envelopes."""

import argparse
import json
from pathlib import Path
import shutil

from build_report import load_experiment, render_html


def public_result(result):
    metadata = result.get("metadata", {})
    keys = ["requested_model", "requested_provider", "returned_model", "returned_provider",
            "prompt_sha256", "video_filename", "video_sha256", "video_size_bytes", "started_at",
            "elapsed_seconds", "cost_usd", "audio_processing_confirmed"]
    usage = metadata.get("usage")
    safe_usage = None if not isinstance(usage, dict) else {
        key: usage[key] for key in ["input_tokens", "output_tokens", "total_tokens", "cost"] if key in usage}
    response = result.get("response") or {}
    error = response.get("error")
    return {
        "metadata": {**{key: metadata.get(key) for key in keys}, "usage": safe_usage},
        "http_status": result.get("http_status"),
        "response": {"status": response.get("status"),
                     "error": {"message": error.get("message")} if isinstance(error, dict) else None},
        "raw_response": None,
        "raw_model_text": result.get("raw_model_text"),
        "parsed_json": result.get("parsed_json"),
        "json_parse_mode": result.get("json_parse_mode"),
        "error": result.get("error"),
        "postprocessing": ({key: result["postprocessing"].get(key) for key in ["operation", "original_error"]}
                           if isinstance(result.get("postprocessing"), dict) else None),
    }


def export_site(collection, output):
    config = json.loads(collection.read_text(encoding="utf-8"))
    media = output / "media"
    media.mkdir(parents=True, exist_ok=True)
    experiments = []
    for entry in config["experiments"]:
        video = collection.parent / entry["video"]
        data = load_experiment(collection.parent / entry["result"], video, entry["id"],
                               [collection.parent / p for p in entry.get("previous_results", [])],
                               embed_video=False)
        # IDs become filenames; reject paths and duplicate destinations.
        if not entry["id"].isascii() or not entry["id"].isalnum():
            raise ValueError("Experiment IDs must be ASCII letters or digits")
        if any(e["id"] == entry["id"] for e in experiments):
            raise ValueError("Duplicate experiment ID")
        filename = f"{entry['id']}.mp4"
        shutil.copyfile(video, media / filename)
        data["video_url"] = "media/" + filename
        data["result"] = public_result(data["result"])
        data["original_result"] = public_result(data["original_result"])
        data["previous_attempts"] = [public_result(r) for r in data["previous_attempts"]]
        if data["source"]:
            data["source"] = {key: data["source"].get(key) for key in [
                "kind", "film", "title", "credit", "license", "license_url", "rights_url",
                "source_url", "source_start_sec", "source_end_sec", "changes"]}
        experiments.append(data)
    html = render_html(experiments)
    html = html.replace('<details><summary>Полный исходный ответ API</summary><pre id="raw"></pre></details>',
                        '<div hidden><pre id="raw"></pre></div>')
    html = html.replace("download('Оригинальный результат',", "download('Данные прогона JSON',")
    html = html.replace("Локальный автономный отчёт", "Открытый исследовательский отчёт")
    html = html.replace("Все видео и данные встроены", "Видео загружаются по выбору")
    html = html.replace("Все видео встроены в HTML.", "Видео загружается только для выбранного ролика.")
    html = html.replace("Видео встроено в HTML.", "Видео загружается с сайта.")
    html = html.replace("← Предыдущий", "Предыдущий").replace("Следующий →", "Следующий")
    html = html.replace("${time(item.start_sec)} → ${time(item.end_sec)}", "${time(item.start_sec)} – ${time(item.end_sec)}")
    html = html.replace("</style>", """.label{font-size:.875rem;letter-spacing:.07em}.brand{font-size:.875rem}select{appearance:none;padding-right:38px!important;background-image:linear-gradient(45deg,transparent 50%,#7150e6 50%),linear-gradient(135deg,#7150e6 50%,transparent 50%)!important;background-size:5px 5px,5px 5px!important;background-position:calc(100% - 19px) 50%,calc(100% - 14px) 50%!important;background-repeat:no-repeat!important}</style>""")
    html = html.replace("</head>", '<meta name="description" content="Исследование понимания видео: 13 прогонов VLM, персонажи, сцены, события и калькулятор стоимости. Ground truth отсутствует."></head>')
    (output / "index.html").write_text(html, encoding="utf-8")
    return {"experiments": len(experiments), "html_bytes": len(html.encode("utf-8")),
            "media_bytes": sum(p.stat().st_size for p in media.glob("*.mp4"))}


def main():
    parser = argparse.ArgumentParser(description="Подготовить публичную статическую веб-версию отчёта")
    parser.add_argument("--collection", type=Path, default=Path("results/experiments.json"))
    parser.add_argument("--output", type=Path, default=Path("site-dist"))
    args = parser.parse_args()
    print(json.dumps(export_site(args.collection, args.output)))


if __name__ == "__main__":
    main()
