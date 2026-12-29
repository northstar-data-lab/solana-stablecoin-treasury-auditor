"""Accounting-ready exporters: Canonical JSON, Generic CSV, Xero CSV, QuickBooks CSV, Markdown.

Adapted from northstar-data-lab/sol-stable-ledger (MIT License).
"""

from __future__ import annotations

import csv
import io
import json
from typing import Any


def export_json(report: dict[str, Any]) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2)


def export_generic_csv(report: dict[str, Any]) -> str:
    buf = io.StringIO()
    fieldnames = [
        "wallet",
        "timestampUtc",
        "signature",
        "status",
        "direction",
        "asset",
        "tokenProgram",
        "mint",
        "amount",
        "solBaseFee",
        "solPriorityFee",
        "jitoTipSol",
        "counterparty",
        "memo",
        "solscanUrl",
    ]
    writer = csv.DictWriter(buf, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for row in report.get("journal", []):
        writer.writerow(row)
    return buf.getvalue()


def export_xero_csv(report: dict[str, Any]) -> str:
    """Export Xero Bank Statement CSV (`*Date,*Amount,Payee,Description,Reference,Check Number`)."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["*Date", "*Amount", "Payee", "Description", "Reference", "Check Number"])
    for row in report.get("journal", []):
        date_str = str(row.get("timestampUtc") or "")[:10]
        amount = row.get("amount", 0)
        payee = row.get("counterparty") or f"Solana {row.get('asset', '')}"
        memo = f" | Memo: {row['memo']}" if row.get("memo") else ""
        desc = f"[{row.get('tokenProgram')}] {row.get('direction')} {row.get('asset')}{memo}"
        ref = str(row.get("signature") or "")[:32]
        writer.writerow([date_str, amount, payee, desc, ref, row.get("solscanUrl", "")])
    return buf.getvalue()


def export_quickbooks_csv(report: dict[str, Any]) -> str:
    """Export QuickBooks Online 3-column CSV (`Date,Description,Amount`)."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Date", "Description", "Amount"])
    for row in report.get("journal", []):
        date_str = str(row.get("timestampUtc") or "")[:10]
        cp = f" counterparty={row['counterparty'][:12]}" if row.get("counterparty") else ""
        sig_prefix = str(row.get("signature") or "")[:16]
        desc = (
            f"Solana {row.get('asset')} ({row.get('tokenProgram')}) "
            f"{row.get('direction')}{cp} tx={sig_prefix}"
        )
        writer.writerow([date_str, desc, row.get("amount", 0)])
    return buf.getvalue()


def export_markdown(report: dict[str, Any]) -> str:
    bal = report.get("currentBalances") or {}
    summary = report.get("periodSummary") or {}
    fees = summary.get("feesSol") or {}
    lines = [
        "# Solana Stablecoin Treasury Reconciliation Report",
        "",
        f"- **Wallet**: `{report.get('wallet')}`",
        f"- **Generated (UTC)**: `{report.get('generatedAtUtc')}`",
        f"- **Current Native SOL**: `{bal.get('solBalance', 0)}` SOL",
        (
            "- **Current USD Stablecoins (USDC/USDT/USDG/PYUSD/USDS)**: "
            f"**${bal.get('totalUsdStablecoins', 0):,.2f}**"
        ),
        f"- **Current EUR Stablecoins (EURC)**: **EUR {bal.get('totalEurStablecoins', 0):,.2f}**",
        "",
        "## Fee Breakdown (SOL)",
        f"- Base Fees: `{fees.get('baseFees', 0)}` SOL",
        f"- Priority Fees (Compute Budget): `{fees.get('priorityFees', 0)}` SOL",
        f"- Jito MEV Tips: `{fees.get('jitoTips', 0)}` SOL",
        (
            f"- **Total Network Cost**: `{fees.get('totalSolCost', 0)}` SOL "
            f"({summary.get('failedTransactions', 0)} failed txs)"
        ),
        "",
        "## Period Flows by Asset",
    ]
    flows = summary.get("flowsByAsset") or []
    if flows:
        lines.extend(
            [
                "| Asset | Token Program | Inflow | Outflow | Net Flow | Tx Count |",
                "| :--- | :--- | :---: | :---: | :---: | :-: |",
            ]
        )
        for f in flows:
            lines.append(
                f"| {f['asset']} | {f['tokenProgram']} | {f['inflow']:,.6f} | "
                f"{f['outflow']:,.6f} | {f['netFlow']:+,.6f} | {f['txCount']} |"
            )
    else:
        lines.append("_No matching stablecoin or SOL ledger entries in selected period._")

    journal = report.get("journal") or []
    if journal:
        lines.extend(
            [
                "",
                f"## Journal Entries (Top {min(len(journal), 25)} of {len(journal)})",
                "| UTC Timestamp | Direction | Asset | Program | Amount | Base+Prio Fee (SOL) | Tx |",
                "| :--- | :---: | :---: | :--- | :---: | :---: | :--- |",
            ]
        )
        for row in journal[:25]:
            fee_sum = round(float(row.get("solBaseFee") or 0) + float(row.get("solPriorityFee") or 0), 9)
            sig = str(row.get("signature") or "")
            lines.append(
                f"| {row.get('timestampUtc') or '-'} | {row.get('direction')} | {row.get('asset')} | "
                f"{row.get('tokenProgram')} | {row.get('amount'):+,.6f} | {fee_sum} | "
                f"[`{sig[:10]}...`]({row.get('solscanUrl')}) |"
            )
    return "\n".join(lines) + "\n"
