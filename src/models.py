"""Input parsing, validation, and normalized Dataset record builders."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from .ledger.registry import DEFAULT_MAINNET_RPC, SYMBOL_TO_MINT

PPE_EVENT_NAME = "record-extracted"

VALID_MODES = frozenset({"reconcile_wallet", "stablecoin_balances", "explain_transaction"})

# Public Solana Mainnet demo wallet holding BOTH SPL USDC and Token-2022 USDG (non-personal)
DEFAULT_DEMO_WALLET = "9ipHpNhrRsoVbHRBKrwXssevUPPgUdpxZ3HXfvrHUaEg"
# Public Solana Mainnet Token-2022 USDG transaction signature
DEFAULT_DEMO_SIGNATURE = (
    "3c4ipD6pTa28pDBKZyt4rWNFAQ4FQ4C75T5ALuTPRHYSvMxsjWHJtXz2yEUkrocDXjsXoy2g9Kn2BkQNTaqXoCPu"
)

_BASE58_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,96}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _clean_string_list(raw: Any) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, str):
        items = [part.strip() for part in raw.split(",")]
    elif isinstance(raw, list):
        items = [str(item).strip() for item in raw]
    else:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def is_valid_solana_identifier(value: str, *, min_len: int = 32, max_len: int = 96) -> bool:
    return min_len <= len(value) <= max_len and bool(_BASE58_RE.match(value))


def parse_actor_input(raw_input: dict[str, Any] | None) -> dict[str, Any]:
    data = raw_input or {}
    mode = str(data.get("mode") or "reconcile_wallet").strip()
    if mode not in VALID_MODES:
        mode = "reconcile_wallet"

    wallets = _clean_string_list(data.get("wallets"))
    signatures = _clean_string_list(data.get("signatures"))
    perspective_wallet = str(data.get("perspectiveWallet") or "").strip() or None

    # Apply sensible public mainnet defaults if caller leaves targets empty
    if mode in {"reconcile_wallet", "stablecoin_balances"} and not wallets:
        wallets = [DEFAULT_DEMO_WALLET]
    if mode == "explain_transaction" and not signatures:
        signatures = [DEFAULT_DEMO_SIGNATURE]

    raw_symbols = [s.upper() for s in _clean_string_list(data.get("assetSymbols"))]
    allowed_symbols: set[str] | None = set(raw_symbols) if raw_symbols else None
    target_mints: list[str] | None = None
    if allowed_symbols:
        mapped = [SYMBOL_TO_MINT[s] for s in sorted(allowed_symbols) if s in SYMBOL_TO_MINT]
        target_mints = mapped if mapped else None

    since_date = str(data.get("sinceDate") or "").strip() or None
    until_date = str(data.get("untilDate") or "").strip() or None
    if since_date and not _DATE_RE.match(since_date):
        since_date = None
    if until_date and not _DATE_RE.match(until_date):
        until_date = None

    limit_per_wallet = int(data.get("limitPerWallet") or 20)
    limit_per_wallet = max(1, min(limit_per_wallet, 200))

    max_items = int(data.get("maxItems") if data.get("maxItems") is not None else 50)
    max_items = max(0, min(max_items, 1000))

    concurrency = int(data.get("concurrency") or 3)
    concurrency = max(1, min(concurrency, 10))

    rpc_url = str(data.get("rpcUrl") or "").strip() or DEFAULT_MAINNET_RPC

    return {
        "mode": mode,
        "wallets": wallets,
        "signatures": signatures,
        "perspectiveWallet": perspective_wallet,
        "limitPerWallet": limit_per_wallet,
        "sinceDate": since_date,
        "untilDate": until_date,
        "stablecoinsOnly": bool(data.get("stablecoinsOnly", True)),
        "assetSymbols": sorted(allowed_symbols) if allowed_symbols else [],
        "allowedSymbols": allowed_symbols,
        "targetMints": target_mints,
        "generateAccountingExports": bool(data.get("generateAccountingExports", True)),
        "rpcUrl": rpc_url,
        "maxItems": max_items,
        "concurrency": concurrency,
        "includeRawTx": bool(data.get("includeRawTx", False)),
    }


def format_journal_record(wallet: str, row: dict[str, Any]) -> dict[str, Any]:
    total_sol_fee = round(
        float(row.get("solBaseFee") or 0.0)
        + float(row.get("solPriorityFee") or 0.0)
        + float(row.get("jitoTipSol") or 0.0),
        9,
    )
    return {
        "recordType": "journal_entry",
        "wallet": wallet,
        "timestampUtc": row.get("timestampUtc"),
        "slot": row.get("slot"),
        "signature": row.get("signature"),
        "status": row.get("status"),
        "direction": row.get("direction"),
        "asset": row.get("asset"),
        "isKnownStablecoin": row.get("isKnownStablecoin"),
        "pegCurrency": row.get("pegCurrency"),
        "mint": row.get("mint"),
        "tokenProgram": row.get("tokenProgram"),
        "amount": row.get("amount"),
        "absAmount": row.get("absAmount"),
        "solBaseFee": row.get("solBaseFee"),
        "solPriorityFee": row.get("solPriorityFee"),
        "jitoTipSol": row.get("jitoTipSol"),
        "totalSolFee": total_sol_fee,
        "walletSolNetExFee": row.get("walletSolNetExFee"),
        "token2022TransferFees": row.get("token2022TransferFees") or [],
        "feePayer": row.get("feePayer"),
        "counterparty": row.get("counterparty"),
        "memo": row.get("memo"),
        "solscanUrl": row.get("solscanUrl"),
    }


def format_balance_record(snapshot: dict[str, Any], checked_at_iso: str) -> dict[str, Any]:
    holdings = snapshot.get("holdings") or []
    programs = sorted({str(h.get("tokenProgram")) for h in holdings if h.get("tokenProgram")})
    if len(programs) > 1:
        program_summary = " + ".join(programs)
    elif len(programs) == 1:
        program_summary = programs[0]
    else:
        program_summary = "SPL Token + Token-2022"

    symbols = [str(h.get("symbol")) for h in holdings if float(h.get("balance") or 0) > 0]
    asset_label = ", ".join(symbols[:4]) if symbols else "SOL"
    if len(symbols) > 4:
        asset_label += f" (+{len(symbols) - 4})"

    wallet = str(snapshot.get("wallet") or "")
    return {
        "recordType": "balance_snapshot",
        "wallet": wallet,
        "timestampUtc": checked_at_iso,
        "direction": "HOLDING",
        "asset": asset_label,
        "tokenProgram": program_summary,
        "amount": float(snapshot.get("totalUsdStablecoins") or 0.0),
        "totalSolFee": 0.0,
        "solBalance": float(snapshot.get("solBalance") or 0.0),
        "totalUsdStablecoins": float(snapshot.get("totalUsdStablecoins") or 0.0),
        "totalEurStablecoins": float(snapshot.get("totalEurStablecoins") or 0.0),
        "holdingsCount": len(holdings),
        "tokenProgramCoverage": snapshot.get("tokenProgramCoverage") or ["SPL Token", "Token-2022"],
        "holdings": holdings,
        "solscanUrl": f"https://solscan.io/account/{wallet}",
    }


def format_tx_forensics_record(
    signature: str,
    tx: dict[str, Any],
    lines: list[dict[str, Any]],
    *,
    perspective_wallet: str | None = None,
    include_raw_tx: bool = False,
) -> dict[str, Any]:
    primary = lines[0] if lines else {}
    assets = sorted({str(line.get("asset")) for line in lines if line.get("asset")})
    programs = sorted({str(line.get("tokenProgram")) for line in lines if line.get("tokenProgram")})
    base_fee = sum(float(line.get("solBaseFee") or 0.0) for line in lines)
    prio_fee = sum(float(line.get("solPriorityFee") or 0.0) for line in lines)
    jito_tip = sum(float(line.get("jitoTipSol") or 0.0) for line in lines)
    total_fee = round(base_fee + prio_fee + jito_tip, 9)
    memos = sorted({str(line["memo"]) for line in lines if line.get("memo")})
    t22_fees = [f for line in lines for f in (line.get("token2022TransferFees") or [])]

    rec: dict[str, Any] = {
        "recordType": "transaction_forensics",
        "wallet": perspective_wallet or primary.get("feePayer") or primary.get("wallet"),
        "timestampUtc": primary.get("timestampUtc"),
        "slot": tx.get("slot"),
        "signature": signature,
        "status": primary.get("status") or ("FAILED" if (tx.get("meta") or {}).get("err") else "CONFIRMED"),
        "direction": primary.get("direction") or "TX_AUDIT",
        "asset": ", ".join(assets) if assets else "SOL",
        "tokenProgram": " + ".join(programs) if programs else "System Program",
        "amount": primary.get("amount", 0.0),
        "solBaseFee": round(base_fee, 9),
        "solPriorityFee": round(prio_fee, 9),
        "jitoTipSol": round(jito_tip, 9),
        "totalSolFee": total_fee,
        "token2022TransferFees": t22_fees,
        "memo": " | ".join(memos) if memos else None,
        "entriesCount": len(lines),
        "entries": lines,
        "solscanUrl": f"https://solscan.io/tx/{signature}",
    }
    if include_raw_tx:
        rec["_rawMeta"] = {
            "slot": tx.get("slot"),
            "version": tx.get("version"),
            "feeLamports": (tx.get("meta") or {}).get("fee"),
            "computeUnitsConsumed": (tx.get("meta") or {}).get("computeUnitsConsumed"),
            "err": (tx.get("meta") or {}).get("err"),
        }
    return rec


def now_utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
