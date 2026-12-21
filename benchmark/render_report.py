import argparse
from datetime import datetime, timezone
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Render a benchmark report from k6 summaries")
    parser.add_argument("results", type=Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--environment", required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    runs = [
        json.loads(path.read_text())
        for path in sorted(args.results.glob("vus-*.json"), key=lambda path: int(path.stem.split("-")[1]))
    ]
    if not runs:
        parser.error(f"No vus-*.json results found in {args.results}")
    date = datetime.now(timezone.utc).date().isoformat()
    lines = [
        "# Нагрузочное тестирование MNIST API",
        "",
        f"Дата UTC — {date}. Ревизия — `{args.revision}`.",
        "",
        args.environment,
        "",
        "k6 1.6.0 отправлял запросы `POST /v2/models/mnist/infer` с изображением цифры 7.",
        "Перед замерами был прогрев в течение 5 секунд. В каждом сценарии виртуальные",
        "пользователи отправляли следующий запрос сразу после получения ответа.",
        "Для каждого ответа проверялись HTTP 200, идентификатор запроса, имя и тип",
        "выходного тензора, форма `[1, 10]`, конечность оценок и предсказанный класс.",
        "",
        "| Пользователи | Длительность | Запросы | Запросов/с | p50, мс | p95, мс | p99, мс | HTTP-ошибки | Ответы с ошибками проверки |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for run in runs:
        lines.append(
            f"| {run['vus']} | {run['duration']} | {run['requests']:,} | "
            f"{run['requests_per_second']:.2f} | {run['p50_ms']:.2f} | "
            f"{run['p95_ms']:.2f} | {run['p99_ms']:.2f} | "
            f"{run['http_error_rate']:.2%} | {run['check_failure_rate']:.2%} |"
        )
    busiest = runs[-1]
    lines.extend([
        "",
        f"При {busiest['vus']} виртуальных пользователях сервис обработал "
        f"{busiest['requests_per_second']:.2f} запросов/с. "
        f"95% запросов завершились за {busiest['p95_ms']:.2f} мс или быстрее.",
        "",
        "Повторить тест можно по [инструкции в README](../README.md#нагрузочное-тестирование).",
    ])
    report = "\n".join(lines) + "\n"
    if args.output:
        args.output.write_text(report)
    else:
        print(report, end="")


if __name__ == "__main__":
    main()
