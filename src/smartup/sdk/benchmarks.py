"""Reproducible offline synthetic performance benchmarks for the SmartUp Python SDK."""

from __future__ import annotations

import asyncio
import json
import os
import platform
import time
import tracemalloc
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import httpx

from smartup.sdk.client import AsyncSmartUpClient, SmartUpClient
from smartup.sdk.config import SmartUpConfig
from smartup.sdk.contracts_typed import validate_and_parse_request, validate_and_parse_response
from smartup.sdk.normalization import normalize_row
from smartup.sdk.registry import OperationRegistry
from smartup.sdk.sync_engine import InMemorySyncStorage, SynchronizationEngine


@dataclass(frozen=True)
class BenchmarkScenarioResult:
    """Measured synthetic timing and memory consumption for one SDK scenario."""

    scenario: str
    iterations_or_rows: int
    elapsed_ms: float
    throughput_per_sec: float
    peak_memory_kb: float
    extra: dict[str, Any] | None = None


def _time_sync(fn: Callable[[], int], *, scenario: str) -> BenchmarkScenarioResult:
    tracemalloc.start()
    started = time.perf_counter()
    count = fn()
    elapsed_s = max(time.perf_counter() - started, 1e-9)
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return BenchmarkScenarioResult(
        scenario=scenario,
        iterations_or_rows=count,
        elapsed_ms=round(elapsed_s * 1000.0, 3),
        throughput_per_sec=round(count / elapsed_s, 2),
        peak_memory_kb=round(peak_bytes / 1024.0, 2),
    )


def _make_order_pages(total_rows: int, page_size: int) -> Callable[[httpx.Request], httpx.Response]:
    total_pages = max(1, (total_rows + page_size - 1) // page_size)

    def _handler(request: httpx.Request) -> httpx.Response:
        cur = int(request.headers.get("cursor", "0") or "0")
        start_idx = cur * page_size
        end_idx = min(total_rows, start_idx + page_size)
        rows = [
            {
                "filial_id": "SYNTH_101",
                "deal_id": str(100000 + i),
                "external_id": f"EXT-{i:07d}",
                "deal_time": "14.12.2026 10:00:00",
                "status": "B#W",
                "currency_code": "860",
                "total_amount": f"{(i % 97) + 1}.50",
            }
            for i in range(start_idx, end_idx)
        ]
        next_cur = str(cur + 1) if cur + 1 < total_pages else "-1"
        return httpx.Response(200, json={"data": rows, "meta": {"next_cursor": next_cur}})

    return _handler


def run_streaming_scale_benchmarks(
    sizes: tuple[int, ...] = (10_000, 100_000, 1_000_000),
    *,
    page_size: int = 1000,
    dedup_memory_cap: int = 5_000,
) -> list[dict[str, Any]]:
    """Measure streaming iter_read_pages vs materialized memory and dedup spill storage."""
    registry = OperationRegistry.from_default()
    out: list[dict[str, Any]] = []

    for total_rows in sizes:
        n_pages = max(1, (total_rows + page_size - 1) // page_size)
        handler = _make_order_pages(total_rows, page_size)

        def _stream_run(
            h: Callable[[httpx.Request], httpx.Response] = handler,
            np: int = n_pages,
        ) -> int:
            cfg = SmartUpConfig.for_mock(filial_id="SYNTH_101", max_requests=np + 10)
            consumed = 0
            with SmartUpClient.from_mock(h, config=cfg, registry=registry) as client:
                for page in client.iter_read_pages(
                    "v2_order_list",
                    payload={},
                    max_pages=np + 5,
                    page_size=page_size,
                    dedup_memory_cap=dedup_memory_cap,
                ):
                    consumed += len(page)
            return consumed

        res = _time_sync(_stream_run, scenario=f"stream_sync_{total_rows}_rows")
        entry = asdict(res)
        entry["page_size"] = page_size
        entry["dedup_memory_cap"] = dedup_memory_cap
        out.append(entry)

        if total_rows <= 100_000:
            def _async_stream_run(
                h: Callable[[httpx.Request], httpx.Response] = handler,
                np: int = n_pages,
            ) -> int:
                async def _inner() -> int:
                    cfg = SmartUpConfig.for_mock(filial_id="SYNTH_101", max_requests=np + 10)
                    consumed = 0
                    async with AsyncSmartUpClient.from_mock(
                        h, config=cfg, registry=registry
                    ) as aclient:
                        async for page in aclient.iter_read_pages(
                            "v2_order_list",
                            payload={},
                            max_pages=np + 5,
                            page_size=page_size,
                            dedup_memory_cap=dedup_memory_cap,
                        ):
                            consumed += len(page)
                    return consumed

                return asyncio.run(_inner())

            ares = _time_sync(_async_stream_run, scenario=f"stream_async_{total_rows}_rows")
            a_entry = asdict(ares)
            a_entry["page_size"] = page_size
            a_entry["dedup_memory_cap"] = dedup_memory_cap
            out.append(a_entry)

    return out


def run_sdk_benchmarks(
    *,
    small_rows: int = 25,
    medium_rows: int = 500,
    large_rows: int = 2500,
    include_streaming_comparison: bool = True,
) -> dict[str, Any]:
    """Run reproducible synthetic SDK benchmarks (catalog, validation, pagination, sync)."""
    results: list[BenchmarkScenarioResult] = []

    results.append(
        _time_sync(
            lambda: len(OperationRegistry.from_default().list_operations()),
            scenario="catalog_and_registry_load",
        )
    )
    registry = OperationRegistry.from_default()

    def _lookup_bench() -> int:
        ids = [op.id for op in registry.list_operations()]
        for _ in range(10):
            for oid in ids:
                registry.get(oid)
        return len(ids) * 10

    results.append(_time_sync(_lookup_bench, scenario="operation_registry_lookup_970x"))

    order_imp = registry.get("order_import")
    order_exp = registry.get("v2_order_list")
    sample_imp = order_imp.synthetic_request_example

    def _req_val_bench() -> int:
        for _ in range(200):
            validate_and_parse_request(order_imp, sample_imp)
        return 200

    results.append(_time_sync(_req_val_bench, scenario="request_contract_validation_200x"))

    sample_resp = {
        "data": [
            {
                "filial_id": "SYNTH_101",
                "deal_id": str(i),
                "deal_time": "14.12.2026 10:00:00",
                "status": "B#W",
                "total_amount": "12500.50",
            }
            for i in range(50)
        ],
        "meta": {"next_cursor": "-1"},
    }

    def _resp_and_norm_bench() -> int:
        for _ in range(20):
            parsed = validate_and_parse_response(order_exp, sample_resp)
            for row in parsed.validated_rows:
                normalize_row(order_exp, row)
        return 20 * len(sample_resp["data"])

    results.append(_time_sync(_resp_and_norm_bench, scenario="response_validate_and_decimal_norm"))

    for label, n_rows, p_size in (
        ("export_small", small_rows, 25),
        ("export_medium", medium_rows, 100),
        ("export_large", large_rows, 250),
    ):
        handler = _make_order_pages(n_rows, p_size)

        def _run_export(
            h: Callable[[httpx.Request], httpx.Response] = handler, ps: int = p_size
        ) -> int:
            cfg = SmartUpConfig.for_mock(filial_id="SYNTH_101", max_requests=200)
            with SmartUpClient.from_mock(h, config=cfg, registry=registry) as client:
                out = client.execute_read("v2_order_list", payload={}, max_pages=100, page_size=ps)
                return len(out.rows)

        results.append(_time_sync(_run_export, scenario=label))

    if include_streaming_comparison:
        handler_cmp = _make_order_pages(large_rows, 250)

        def _run_stream_cmp() -> int:
            cfg = SmartUpConfig.for_mock(filial_id="SYNTH_101", max_requests=200)
            cnt = 0
            with SmartUpClient.from_mock(handler_cmp, config=cfg, registry=registry) as client:
                for page in client.iter_read_pages(
                    "v2_order_list",
                    payload={},
                    max_pages=100,
                    page_size=250,
                    dedup_memory_cap=500,
                ):
                    cnt += len(page)
            return cnt

        results.append(_time_sync(_run_stream_cmp, scenario="stream_large_memory_bounded"))

    # Async concurrency benchmark
    def _async_concurrent_bench() -> int:
        async def _inner() -> int:
            handler = _make_order_pages(100, 50)
            cfg = SmartUpConfig.for_mock(filial_id="SYNTH_101", max_requests=200)
            async with AsyncSmartUpClient.from_mock(
                handler, config=cfg, registry=registry
            ) as client:
                tasks = [
                    client.execute_read("v2_order_list", payload={}, max_pages=5, page_size=50)
                    for _ in range(5)
                ]
                outs = await asyncio.gather(*tasks)
                return sum(len(o.rows) for o in outs)

        return asyncio.run(_inner())

    results.append(_time_sync(_async_concurrent_bench, scenario="async_concurrent_5_streams"))

    # Synchronization throughput (InMemorySyncStorage)
    def _sync_engine_bench() -> int:
        handler = _make_order_pages(medium_rows, 100)
        cfg = SmartUpConfig.for_mock(filial_id="SYNTH_101", max_requests=200)
        storage = InMemorySyncStorage()
        with SmartUpClient.from_mock(handler, config=cfg, registry=registry) as client:
            eng = SynchronizationEngine(client=client, storage=storage)
            summary = eng.sync_stream(
                "v2_order_list",
                max_pages=20,
                page_size=100,
                snapshot_mode="full",
            )
            return summary.rows_published

    results.append(_time_sync(_sync_engine_bench, scenario="sync_engine_in_memory_500_rows"))

    return {
        "benchmark_scope": "synthetic_offline_mock_only",
        "disclaimer": (
            "Measured solely against synthetic local MockTransport payloads; does not represent "
            "live SmartUp production network latency, database RTT, or vendor rate limits."
        ),
        "environment": {
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "processor": platform.processor() or "unknown",
            "cpu_count": os.cpu_count(),
        },
        "results": [asdict(r) for r in results],
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=None, help="Optional JSON output path")
    parser.add_argument(
        "--scales",
        type=str,
        default="",
        help="Optional comma-separated streaming scale row counts (e.g. 10000,100000,1000000)",
    )
    args = parser.parse_args(argv)
    report = run_sdk_benchmarks()
    if args.scales:
        sizes = tuple(int(x.strip()) for x in args.scales.split(",") if x.strip())
        report["streaming_scale_results"] = run_streaming_scale_benchmarks(sizes=sizes)
    rendered = json.dumps(report, indent=2)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
