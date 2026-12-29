"""Main orchestration pipeline for Solana Stablecoin & Token-2022 Treasury Auditor (Apify MCP Actor)."""

from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx

from .ledger.exporters import (
    export_generic_csv,
    export_markdown,
    export_quickbooks_csv,
    export_xero_csv,
)
from .ledger.reconciler import (
    build_reconciliation_report,
    parse_transaction_entry,
    summarize_balances,
)
from .ledger.rpc import SolanaReadOnlyClient, SolanaRpcError
from .models import (
    PPE_EVENT_NAME,
    format_balance_record,
    format_journal_record,
    format_tx_forensics_record,
    is_valid_solana_identifier,
    now_utc_iso,
    parse_actor_input,
)

PushAndChargeFn = Callable[[dict[str, Any], str], Awaitable[bool]]
KvWriteFn = Callable[[str, str, str], Awaitable[None]]


def _combine_reports_for_export(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge multi-wallet reconciliation reports into a single combined export structure."""
    if len(reports) == 1:
        return reports[0]
    combined_journal: list[dict[str, Any]] = []
    total_sol = 0.0
    total_usd = 0.0
    total_eur = 0.0
    base_fees = 0.0
    prio_fees = 0.0
    jito_tips = 0.0
    failed_txs = 0
    tx_analyzed = 0
    for r in reports:
        combined_journal.extend(r.get("journal") or [])
        bal = r.get("currentBalances") or {}
        total_sol += float(bal.get("solBalance") or 0.0)
        total_usd += float(bal.get("totalUsdStablecoins") or 0.0)
        total_eur += float(bal.get("totalEurStablecoins") or 0.0)
        ps = r.get("periodSummary") or {}
        fees = ps.get("feesSol") or {}
        base_fees += float(fees.get("baseFees") or 0.0)
        prio_fees += float(fees.get("priorityFees") or 0.0)
        jito_tips += float(fees.get("jitoTips") or 0.0)
        failed_txs += int(ps.get("failedTransactions") or 0)
        tx_analyzed += int(ps.get("transactionsAnalyzed") or 0)

    combined_journal.sort(key=lambda x: str(x.get("timestampUtc") or ""), reverse=True)
    return {
        "schemaVersion": "1.0",
        "generatedAtUtc": now_utc_iso(),
        "wallet": ", ".join(str(r.get("wallet")) for r in reports),
        "currentBalances": {
            "solBalance": round(total_sol, 9),
            "totalUsdStablecoins": round(total_usd, 6),
            "totalEurStablecoins": round(total_eur, 6),
        },
        "periodSummary": {
            "transactionsAnalyzed": tx_analyzed,
            "journalLines": len(combined_journal),
            "failedTransactions": failed_txs,
            "feesSol": {
                "baseFees": round(base_fees, 9),
                "priorityFees": round(prio_fees, 9),
                "jitoTips": round(jito_tips, 9),
                "totalSolCost": round(base_fees + prio_fees + jito_tips, 9),
            },
            "flowsByAsset": [],
        },
        "journal": combined_journal,
    }


async def run_pipeline(
    raw_input: dict[str, Any] | None,
    *,
    push_and_charge: PushAndChargeFn,
    kv_write: KvWriteFn | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Execute the configured Solana treasury audit pipeline and return run diagnostics."""
    cfg = parse_actor_input(raw_input)
    mode = cfg["mode"]
    checked_at = now_utc_iso()
    warnings: list[str] = []
    records: list[dict[str, Any]] = []
    wallet_summaries: list[dict[str, Any]] = []
    accounting_exports_saved: list[str] = []

    async with SolanaReadOnlyClient(
        rpc_url=cfg["rpcUrl"],
        concurrency=cfg["concurrency"],
        transport=transport,
    ) as client:
        if mode == "stablecoin_balances":
            for wallet in cfg["wallets"]:
                if not is_valid_solana_identifier(wallet, min_len=32, max_len=48):
                    warnings.append(f"Skipped invalid Solana wallet address: {wallet}")
                    continue
                try:
                    sol_bal, tok_accts = await asyncio.gather(
                        client.get_sol_balance(wallet),
                        client.get_all_token_accounts(
                            wallet,
                            stablecoins_only=cfg["stablecoinsOnly"],
                            mints=cfg["targetMints"],
                        ),
                    )
                    snap = summarize_balances(
                        wallet,
                        sol_bal,
                        tok_accts,
                        stablecoins_only=cfg["stablecoinsOnly"],
                        allowed_symbols=cfg["allowedSymbols"],
                    )
                    wallet_summaries.append(
                        {
                            "wallet": wallet,
                            "solBalance": snap["solBalance"],
                            "totalUsdStablecoins": snap["totalUsdStablecoins"],
                            "totalEurStablecoins": snap["totalEurStablecoins"],
                            "holdingsCount": len(snap["holdings"]),
                        }
                    )
                    records.append(format_balance_record(snap, checked_at))
                except SolanaRpcError as exc:
                    warnings.append(f"RPC error auditing balances for {wallet}: {exc}")

        elif mode == "reconcile_wallet":
            reports: list[dict[str, Any]] = []
            for wallet in cfg["wallets"]:
                if not is_valid_solana_identifier(wallet, min_len=32, max_len=48):
                    warnings.append(f"Skipped invalid Solana wallet address: {wallet}")
                    continue
                try:
                    sol_bal, tok_accts, sig_infos = await asyncio.gather(
                        client.get_sol_balance(wallet),
                        client.get_all_token_accounts(
                            wallet,
                            stablecoins_only=cfg["stablecoinsOnly"],
                            mints=cfg["targetMints"],
                        ),
                        client.get_signatures(wallet, limit=cfg["limitPerWallet"]),
                    )
                    sigs = [str(s["signature"]) for s in sig_infos if s.get("signature")]
                    tx_pairs = await client.get_transactions_batch(sigs) if sigs else []
                    snap = summarize_balances(
                        wallet,
                        sol_bal,
                        tok_accts,
                        stablecoins_only=cfg["stablecoinsOnly"],
                        allowed_symbols=cfg["allowedSymbols"],
                    )
                    report = build_reconciliation_report(
                        wallet,
                        snap,
                        tx_pairs,
                        since_date=cfg["sinceDate"],
                        until_date=cfg["untilDate"],
                        stablecoins_only=cfg["stablecoinsOnly"],
                        allowed_symbols=cfg["allowedSymbols"],
                    )
                    reports.append(report)
                    wallet_summaries.append(
                        {
                            "wallet": wallet,
                            "currentBalances": snap,
                            "periodSummary": report["periodSummary"],
                        }
                    )
                    for row in report["journal"]:
                        records.append(format_journal_record(wallet, row))
                except SolanaRpcError as exc:
                    warnings.append(f"RPC error reconciling wallet {wallet}: {exc}")

            if reports and cfg["generateAccountingExports"] and kv_write is not None:
                merged = _combine_reports_for_export(reports)
                export_specs = [
                    ("LEDGER_CSV", export_generic_csv(merged), "text/csv; charset=utf-8"),
                    ("XERO_CSV", export_xero_csv(merged), "text/csv; charset=utf-8"),
                    ("QUICKBOOKS_CSV", export_quickbooks_csv(merged), "text/csv; charset=utf-8"),
                    ("REPORT_MD", export_markdown(merged), "text/markdown; charset=utf-8"),
                ]
                for key, content, content_type in export_specs:
                    await kv_write(key, content, content_type)
                    accounting_exports_saved.append(key)

        elif mode == "explain_transaction":
            valid_sigs: list[str] = []
            for sig in cfg["signatures"]:
                if not is_valid_solana_identifier(sig, min_len=64, max_len=96):
                    warnings.append(f"Skipped invalid Solana transaction signature: {sig}")
                    continue
                valid_sigs.append(sig)
            if valid_sigs:
                try:
                    tx_pairs = await client.get_transactions_batch(valid_sigs)
                    for sig, tx in tx_pairs:
                        if not tx:
                            warnings.append(f"Transaction not found or unavailable on RPC: {sig}")
                            continue
                        lines = parse_transaction_entry(
                            sig,
                            tx,
                            wallet=cfg["perspectiveWallet"],
                            stablecoins_only=cfg["stablecoinsOnly"],
                            allowed_symbols=cfg["allowedSymbols"],
                        )
                        records.append(
                            format_tx_forensics_record(
                                sig,
                                tx,
                                lines,
                                perspective_wallet=cfg["perspectiveWallet"],
                                include_raw_tx=cfg["includeRawTx"],
                            )
                        )
                except SolanaRpcError as exc:
                    warnings.append(f"RPC error fetching transactions: {exc}")

    matched_total = len(records)
    max_items = cfg["maxItems"]
    if max_items > 0:
        records = records[:max_items]

    pushed_count = 0
    budget_limit_reached = False
    for record in records:
        limit_hit = await push_and_charge(record, PPE_EVENT_NAME)
        pushed_count += 1
        if limit_hit:
            budget_limit_reached = True
            break

    return {
        "schemaVersion": "1.0",
        "mode": mode,
        "readOnlyArchitecture": True,
        "tokenProgramCoverage": ["SPL Token", "Token-2022"],
        "walletsRequested": cfg["wallets"] if mode != "explain_transaction" else [],
        "signaturesRequested": cfg["signatures"] if mode == "explain_transaction" else [],
        "filters": {
            "stablecoinsOnly": cfg["stablecoinsOnly"],
            "assetSymbols": cfg["assetSymbols"],
            "sinceDate": cfg["sinceDate"],
            "untilDate": cfg["untilDate"],
            "limitPerWallet": cfg["limitPerWallet"],
        },
        "matchedRecords": matched_total,
        "recordsReturned": pushed_count,
        "budgetLimitReached": budget_limit_reached,
        "ppeEventName": PPE_EVENT_NAME,
        "accountingExports": accounting_exports_saved,
        "walletSummaries": wallet_summaries,
        "warnings": warnings,
        "checkedAtIso": checked_at,
    }


async def run_apify_actor() -> None:
    """Production Apify Cloud Actor entrypoint."""
    from apify import Actor  # Lazy import so unit tests run cleanly without apify SDK

    async with Actor:
        raw_input = await Actor.get_input() or {}
        cfg = parse_actor_input(raw_input)
        Actor.log.info(
            "Starting Solana Stablecoin & Token-2022 Treasury Auditor (mode=%s)",
            cfg["mode"],
        )

        async def _push_and_charge(record: dict[str, Any], event_name: str) -> bool:
            charge_result = await Actor.push_data(record, charged_event_name=event_name)
            return bool(getattr(charge_result, "event_charge_limit_reached", False))

        async def _kv_write(key: str, content: str, content_type: str) -> None:
            await Actor.set_value(key, content, content_type=content_type)

        summary = await run_pipeline(
            raw_input,
            push_and_charge=_push_and_charge,
            kv_write=_kv_write,
        )
        await Actor.set_value("OUTPUT", summary)
        Actor.log.info(
            "Completed run: mode=%s recordsReturned=%s warnings=%s",
            summary["mode"],
            summary["recordsReturned"],
            len(summary["warnings"]),
        )


async def cli_or_actor_main() -> None:
    """Run in Apify Cloud mode by default, or local debug mode when --local-input is provided."""
    parser = argparse.ArgumentParser(description="Solana Stablecoin & Token-2022 Treasury Auditor")
    parser.add_argument("--local-input", type=str, default=None, help="Path to local input JSON")
    parser.add_argument("--local-output", type=str, default=None, help="Path to write output JSON")
    parser.add_argument(
        "--local-export-dir",
        type=str,
        default=None,
        help="Optional local directory to save XERO_CSV / QUICKBOOKS_CSV / LEDGER_CSV / REPORT_MD",
    )
    args, _ = parser.parse_known_args()

    if args.local_input is not None:
        raw_input = json.loads(Path(args.local_input).read_text(encoding="utf-8"))
        collected: list[dict[str, Any]] = []
        export_dir = Path(args.local_export_dir) if args.local_export_dir else None

        async def _local_push(record: dict[str, Any], _event: str) -> bool:
            collected.append(record)
            return False

        async def _local_kv(key: str, content: str, _content_type: str) -> None:
            if export_dir is not None:
                export_dir.mkdir(parents=True, exist_ok=True)
                ext = ".md" if key.endswith("_MD") else ".csv"
                (export_dir / f"{key}{ext}").write_text(content, encoding="utf-8")

        summary = await run_pipeline(
            raw_input,
            push_and_charge=_local_push,
            kv_write=_local_kv if export_dir is not None else None,
        )
        payload = {"summary": summary, "items": collected}
        if args.local_output:
            Path(args.local_output).write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        else:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    await run_apify_actor()
