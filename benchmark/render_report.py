import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from statistics import median


MEMORY_UNITS = {
    "B": 1,
    "KiB": 1024,
    "MiB": 1024**2,
    "GiB": 1024**3,
    "kB": 1000,
    "KB": 1000,
    "MB": 1000**2,
    "GB": 1000**3,
}


def memory_in_mib(value: str) -> float:
    used = value.split("/", maxsplit=1)[0].strip()
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([A-Za-z]+)", used)
    if match is None:
        raise ValueError(f"Unexpected Docker memory value: {value!r}")
    amount, unit = match.groups()
    return float(amount) * MEMORY_UNITS[unit] / 1024**2


def load_results(directory: Path) -> dict[int, list[dict]]:
    groups = defaultdict(list)
    for path in sorted(directory.glob("vus-*-repeat-*.json")):
        run = json.loads(path.read_text())
        stats_path = path.with_suffix(".stats.jsonl")
        stats = [json.loads(line) for line in stats_path.read_text().splitlines() if line.strip()]
        if not stats or run["requests"] < 1:
            raise ValueError(f"Missing measurements in {path.name} or {stats_path.name}")
        run["peak_cpu_percent"] = max(float(sample["CPUPerc"].rstrip("%")) for sample in stats)
        run["peak_memory_mib"] = max(memory_in_mib(sample["MemUsage"]) for sample in stats)
        groups[run["vus"]].append(run)

    if not groups:
        raise ValueError(f"No vus-*-repeat-*.json files found in {directory}")
    return dict(sorted(groups.items()))


def span(values: list[float]) -> str:
    return f"{median(values):.2f} ({min(values):.2f}–{max(values):.2f})"


def render(args: argparse.Namespace, groups: dict[int, list[dict]]) -> str:
    runs = [run for level in groups.values() for run in level]
    total_requests = sum(run["requests"] for run in runs)
    total_errors = sum(run["http_errors"] for run in runs)
    invalid_predictions = sum(run["invalid_predictions"] for run in runs)
    utc_date = datetime.now(timezone.utc).date()
    lines = [
        "# Нагрузочное тестирование MNIST API",
        "",
        f"Дата UTC — {utc_date}. Ревизия — `{args.revision}`.",
        f"Проверенный образ — `{args.image}`.",
        "",
        args.environment,
        "Контейнер сервиса работал с лимитами 4 CPU и 16 ГиБ памяти, Uvicorn запустил четыре процесса.",
        "",
        "k6 1.6.0 отправлял запросы `POST /v2/models/mnist/infer` по кругу для 30 снимков",
        "из тестовой части MNIST, по три на каждую цифру. После прогрева в течение 5 секунд",
        "каждый виртуальный пользователь отправлял следующий запрос сразу после ответа.",
        "Для каждого запроса проверялись HTTP 200, идентификатор, модель и версия,",
        "сигнатура выходного тензора, конечность оценок и предсказанная цифра.",
        "",
        "В таблице приведены медианы по повторам для пропускной способности и перцентилей",
        "длительности HTTP-запроса. Диапазон в скобках показывает минимум и максимум по повторам.",
        "",
        "| Виртуальные пользователи | Повторы × длительность | Запросы | Запросов/с | p50, мс | p95, мс | p99, мс | HTTP-ошибки | Ошибки проверки ответа |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for vus, level in groups.items():
        durations = {run["duration"] for run in level}
        if len(durations) != 1 or len({run["repetition"] for run in level}) != len(level):
            raise ValueError(f"Inconsistent repetitions for {vus} users")
        duration, = durations
        throughput = span([run["requests_per_second"] for run in level])
        p50 = median(run["p50_ms"] for run in level)
        p95 = span([run["p95_ms"] for run in level])
        p99 = median(run["p99_ms"] for run in level)
        requests = sum(run["requests"] for run in level)
        errors = sum(run["http_errors"] for run in level)
        invalid = sum(run["invalid_predictions"] for run in level)
        lines.append(
            f"| {vus} | {len(level)} × {duration} | {requests} | {throughput} | "
            f"{p50:.2f} | {p95} | {p99:.2f} | {errors} | {invalid} |"
        )

    lines.extend([
        "",
        "`docker stats` снимал метрики контейнера во время каждого прогона. За 100% CPU",
        "принято одно полностью занятое ядро. В таблице показаны максимумы среди всех снимков",
        "на каждом уровне нагрузки.",
        "",
        "| Виртуальные пользователи | Пик CPU, % | Пик памяти, МиБ |",
        "| ---: | ---: | ---: |",
    ])
    for vus, level in groups.items():
        cpu = max(run["peak_cpu_percent"] for run in level)
        memory = max(run["peak_memory_mib"] for run in level)
        lines.append(f"| {vus} | {cpu:.2f} | {memory:.2f} |")

    highest = max(groups)
    highest_throughput = median(run["requests_per_second"] for run in groups[highest])
    highest_p95 = median(run["p95_ms"] for run in groups[highest])
    lines.extend([
        "",
        f"Всего запросов — {total_requests}. HTTP-ошибок — {total_errors}. "
        f"Ошибок проверки ответа — {invalid_predictions}.",
        f"При {highest} виртуальных пользователях медианы по повторам составили "
        f"{highest_throughput:.2f} запроса/с и {highest_p95:.2f} мс по p95.",
        "Замеры относятся к указанному раннеру и сценариям. Генератор и сервис делили ресурсы раннера.",
    ])
    if args.run_url:
        lines.extend(["", f"Исходные сводки k6 и снимки Docker доступны в артефакте `benchmark`. [Запуск GitHub Actions]({args.run_url})."])
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Render a benchmark report from k6 and Docker measurements")
    parser.add_argument("results", type=Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--environment", required=True)
    parser.add_argument("--run-url")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    report = render(args, load_results(args.results))
    if args.output:
        args.output.write_text(report)
    else:
        print(report, end="")


if __name__ == "__main__":
    main()
