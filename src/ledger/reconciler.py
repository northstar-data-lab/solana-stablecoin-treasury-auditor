"""Forensic Solana stablecoin, Token-2022, gas fee, priority fee & Jito tip reconciliation engine.

Adapted from northstar-data-lab/sol-stable-ledger (MIT License).
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from .registry import (
    BASE_FEE_LAMPORTS_PER_SIG,
    JITO_TIP_ACCOUNTS,
    LAMPORTS_PER_SOL,
    MEMO_PROGRAM_IDS,
    STABLECOINS,
    resolve_mint_symbol,
    resolve_program_label,
)


def _to_decimal(val: Any) -> Decimal:
    if val is None or val == "":
        return Decimal("0")
    return Decimal(str(val))


def _block_time_to_iso(block_time: int | None) -> str | None:
    if block_time is None:
        return None
    return datetime.fromtimestamp(int(block_time), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _extract_account_keys(tx: dict[str, Any]) -> list[str]:
    msg = (tx.get("transaction") or {}).get("message") or {}
    keys_raw = msg.get("accountKeys") or []
    keys: list[str] = []
    for k in keys_raw:
        if isinstance(k, dict):
            keys.append(str(k.get("pubkey") or ""))
        else:
            keys.append(str(k))
    loaded = (tx.get("meta") or {}).get("loadedAddresses") or {}
    for bucket in ("writable", "readonly"):
        for addr in loaded.get(bucket) or []:
            keys.append(str(addr))
    return keys


def _iter_all_instructions(tx: dict[str, Any]) -> list[dict[str, Any]]:
    msg = (tx.get("transaction") or {}).get("message") or {}
    out: list[dict[str, Any]] = []
    for ix in msg.get("instructions") or []:
        if isinstance(ix, dict):
            out.append(ix)
    for inner in (tx.get("meta") or {}).get("innerInstructions") or []:
        for ix in (inner.get("instructions") or []) if isinstance(inner, dict) else []:
            if isinstance(ix, dict):
                out.append(ix)
    return out


def _extract_memos(instructions: list[dict[str, Any]]) -> list[str]:
    memos: list[str] = []
    for ix in instructions:
        prog_id = ix.get("programId")
        prog_name = ix.get("program")
        if prog_id in MEMO_PROGRAM_IDS or prog_name == "spl-memo":
            parsed = ix.get("parsed")
            if isinstance(parsed, str) and parsed.strip():
                memos.append(parsed.strip())
    return memos


def _detect_jito_tips_lamports(
    instructions: list[dict[str, Any]],
    account_keys: list[str],
    meta: dict[str, Any],
) -> int:
    """Detect SOL transferred to official Jito tip accounts in parsed instructions or balance deltas."""
    tip_lamports = 0
    for ix in instructions:
        if ix.get("program") == "system" and isinstance(ix.get("parsed"), dict):
            parsed = ix["parsed"]
            if parsed.get("type") == "transfer":
                info = parsed.get("info") or {}
                if info.get("destination") in JITO_TIP_ACCOUNTS:
                    tip_lamports += int(info.get("lamports") or 0)
    if tip_lamports > 0:
        return tip_lamports

    pre = meta.get("preBalances") or []
    post = meta.get("postBalances") or []
    for idx, key in enumerate(account_keys):
        if key in JITO_TIP_ACCOUNTS and idx < len(pre) and idx < len(post):
            delta = int(post[idx]) - int(pre[idx])
            if delta > 0:
                tip_lamports += delta
    return tip_lamports


def _extract_counterparties_by_mint(
    instructions: list[dict[str, Any]],
    wallet: str | None,
) -> dict[str, list[str]]:
    """Best-effort counterparty extraction from parsed SPL/Token-2022 transfer instructions."""
    by_mint: dict[str, list[str]] = {}
    for ix in instructions:
        parsed = ix.get("parsed")
        if not isinstance(parsed, dict):
            continue
        ix_type = str(parsed.get("type") or "")
        if ix_type not in {"transfer", "transferChecked", "transferCheckedWithFee"}:
            continue
        info = parsed.get("info") or {}
        mint = str(info.get("mint") or "")
        authority = str(info.get("authority") or info.get("multisigAuthority") or "")
        src = str(info.get("source") or "")
        dst = str(info.get("destination") or "")
        for candidate in (authority, src, dst):
            if candidate and candidate != wallet:
                by_mint.setdefault(mint, [])
                if candidate not in by_mint[mint]:
                    by_mint[mint].append(candidate)
    return by_mint


def _detect_token2022_transfer_fees(instructions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Capture explicit Token-2022 transferCheckedWithFee metadata when present."""
    fees: list[dict[str, Any]] = []
    for ix in instructions:
        parsed = ix.get("parsed")
        if isinstance(parsed, dict) and parsed.get("type") == "transferCheckedWithFee":
            info = parsed.get("info") or {}
            fee_amt = (info.get("feeAmount") or {}).get("uiAmountString")
            fees.append(
                {
                    "mint": info.get("mint"),
                    "symbol": resolve_mint_symbol(str(info.get("mint") or "")),
                    "feeUiAmount": fee_amt,
                }
            )
    return fees


def summarize_balances(
    wallet: str,
    sol_balance: float,
    token_accounts: list[dict[str, Any]],
    *,
    stablecoins_only: bool = False,
    allowed_symbols: set[str] | None = None,
) -> dict[str, Any]:
    """Aggregate SPL Token and Token-2022 holdings into a clean treasury snapshot."""
    holdings_by_mint: dict[str, dict[str, Any]] = {}
    for acct in token_accounts:
        mint = str(acct.get("mint") or "")
        if not mint:
            continue
        is_known_stable = mint in STABLECOINS
        if stablecoins_only and not is_known_stable:
            continue
        spec = STABLECOINS.get(mint)
        symbol = spec.symbol if spec else resolve_mint_symbol(mint)
        if allowed_symbols and symbol.upper() not in allowed_symbols:
            continue
        entry = holdings_by_mint.setdefault(
            mint,
            {
                "symbol": symbol,
                "name": spec.name if spec else "Unknown SPL Token",
                "mint": mint,
                "isKnownStablecoin": is_known_stable,
                "pegCurrency": spec.peg_currency if spec else None,
                "issuer": spec.issuer if spec else None,
                "tokenProgram": resolve_program_label(acct.get("programId"), mint),
                "balance": Decimal("0"),
                "tokenAccountsCount": 0,
            },
        )
        entry["balance"] += _to_decimal(acct.get("uiAmount"))
        entry["tokenAccountsCount"] += 1

    holdings: list[dict[str, Any]] = []
    usd_stable_total = Decimal("0")
    eur_stable_total = Decimal("0")
    for entry in holdings_by_mint.values():
        bal_dec: Decimal = entry["balance"]
        if entry["isKnownStablecoin"] and entry["pegCurrency"] == "USD":
            usd_stable_total += bal_dec
        elif entry["isKnownStablecoin"] and entry["pegCurrency"] == "EUR":
            eur_stable_total += bal_dec
        holdings.append(
            {
                **entry,
                "balance": float(round(bal_dec, 6)),
            }
        )

    holdings.sort(key=lambda h: (not h["isKnownStablecoin"], -h["balance"], h["symbol"]))
    return {
        "wallet": wallet,
        "solBalance": sol_balance,
        "totalUsdStablecoins": float(round(usd_stable_total, 6)),
        "totalEurStablecoins": float(round(eur_stable_total, 6)),
        "tokenProgramCoverage": ["SPL Token", "Token-2022"],
        "holdings": holdings,
    }


def parse_transaction_entry(
    signature: str,
    tx: dict[str, Any],
    *,
    wallet: str | None = None,
    stablecoins_only: bool = True,
    allowed_symbols: set[str] | None = None,
) -> list[dict[str, Any]]:
    """
    Parse a single jsonParsed Solana transaction into 1 or more accounting journal lines.

    When `wallet` is None (global forensic explain_transaction mode), aggregates net deltas
    per (owner, mint) so all non-zero stablecoin/token movements are captured accurately instead
    of cancelling inflows and outflows to zero across sender and receiver.
    """
    meta = tx.get("meta") or {}
    sigs = (tx.get("transaction") or {}).get("signatures") or [signature]
    account_keys = _extract_account_keys(tx)
    instructions = _iter_all_instructions(tx)
    ts_iso = _block_time_to_iso(tx.get("blockTime"))
    status = "FAILED" if meta.get("err") is not None else "CONFIRMED"

    fee_lamports = int(meta.get("fee") or 0)
    num_sigs = max(1, len(sigs))
    base_fee_lamports = min(fee_lamports, num_sigs * BASE_FEE_LAMPORTS_PER_SIG)
    priority_fee_lamports = max(0, fee_lamports - base_fee_lamports)
    jito_tip_lamports = _detect_jito_tips_lamports(instructions, account_keys, meta)

    fee_payer = account_keys[0] if account_keys else None
    wallet_is_fee_payer = wallet is None or fee_payer == wallet

    sol_base_fee = round(base_fee_lamports / LAMPORTS_PER_SOL, 9) if wallet_is_fee_payer else 0.0
    sol_priority_fee = round(priority_fee_lamports / LAMPORTS_PER_SOL, 9) if wallet_is_fee_payer else 0.0
    jito_tip_sol = round(jito_tip_lamports / LAMPORTS_PER_SOL, 9) if wallet_is_fee_payer else 0.0

    wallet_sol_delta = Decimal("0")
    if wallet and wallet in account_keys:
        idx = account_keys.index(wallet)
        pre_b = meta.get("preBalances") or []
        post_b = meta.get("postBalances") or []
        if idx < len(pre_b) and idx < len(post_b):
            raw_delta_lamports = int(post_b[idx]) - int(pre_b[idx])
            if wallet_is_fee_payer:
                raw_delta_lamports += fee_lamports
            wallet_sol_delta = Decimal(raw_delta_lamports) / Decimal(LAMPORTS_PER_SOL)

    pre_by_key: dict[tuple[str, str], Decimal] = {}
    post_by_key: dict[tuple[str, str], Decimal] = {}
    program_by_mint: dict[str, str] = {}

    def _collect_token_bal(entries: list[dict[str, Any]], target_map: dict[tuple[str, str], Decimal]) -> None:
        for item in entries:
            owner = str(item.get("owner") or "")
            if wallet and owner != wallet:
                continue
            mint = str(item.get("mint") or "")
            if not mint:
                continue
            amt_obj = item.get("uiTokenAmount") or {}
            amt_str = amt_obj.get("uiAmountString")
            if amt_str is None:
                amt_str = amt_obj.get("uiAmount")
            key = (wallet or owner, mint)
            target_map[key] = target_map.get(key, Decimal("0")) + _to_decimal(amt_str)
            if item.get("programId"):
                program_by_mint[mint] = str(item["programId"])

    _collect_token_bal(meta.get("preTokenBalances") or [], pre_by_key)
    _collect_token_bal(meta.get("postTokenBalances") or [], post_by_key)

    all_keys = sorted(set(pre_by_key.keys()) | set(post_by_key.keys()))
    counterparties_map = _extract_counterparties_by_mint(instructions, wallet)
    memos = _extract_memos(instructions)
    t22_fees = _detect_token2022_transfer_fees(instructions)
    memo_text = " | ".join(memos) if memos else None
    solscan_url = f"https://solscan.io/tx/{signature}"

    lines: list[dict[str, Any]] = []
    for owner_key, mint in all_keys:
        if stablecoins_only and mint not in STABLECOINS:
            continue
        spec = STABLECOINS.get(mint)
        asset_symbol = spec.symbol if spec else resolve_mint_symbol(mint)
        if allowed_symbols and asset_symbol.upper() not in allowed_symbols:
            continue
        delta = post_by_key.get((owner_key, mint), Decimal("0")) - pre_by_key.get((owner_key, mint), Decimal("0"))
        if delta == 0:
            continue
        cp_list = counterparties_map.get(mint) or counterparties_map.get("") or []
        lines.append(
            {
                "wallet": owner_key or fee_payer,
                "timestampUtc": ts_iso,
                "slot": tx.get("slot"),
                "signature": signature,
                "status": status,
                "direction": "INFLOW" if delta > 0 else "OUTFLOW",
                "asset": asset_symbol,
                "isKnownStablecoin": mint in STABLECOINS,
                "pegCurrency": spec.peg_currency if spec else None,
                "mint": mint,
                "tokenProgram": resolve_program_label(program_by_mint.get(mint), mint),
                "amount": float(round(delta, 6)),
                "absAmount": float(round(abs(delta), 6)),
                "solBaseFee": sol_base_fee if not lines else 0.0,
                "solPriorityFee": sol_priority_fee if not lines else 0.0,
                "jitoTipSol": jito_tip_sol if not lines else 0.0,
                "walletSolNetExFee": float(round(wallet_sol_delta, 9)) if not lines else 0.0,
                "token2022TransferFees": t22_fees if not lines else [],
                "feePayer": fee_payer,
                "counterparty": cp_list[0] if cp_list else None,
                "memo": memo_text,
                "solscanUrl": solscan_url,
            }
        )

    if not lines and (not stablecoins_only or status == "FAILED" or wallet_sol_delta != 0):
        if not allowed_symbols or "SOL" in allowed_symbols:
            direction = (
                "FEE_BURN"
                if status == "FAILED"
                else ("INFLOW" if wallet_sol_delta > 0 else ("OUTFLOW" if wallet_sol_delta < 0 else "FEE_ONLY"))
            )
            lines.append(
                {
                    "wallet": wallet or fee_payer,
                    "timestampUtc": ts_iso,
                    "slot": tx.get("slot"),
                    "signature": signature,
                    "status": status,
                    "direction": direction,
                    "asset": "SOL",
                    "isKnownStablecoin": False,
                    "pegCurrency": None,
                    "mint": "So11111111111111111111111111111111111111112",
                    "tokenProgram": "System Program",
                    "amount": float(round(wallet_sol_delta, 9)),
                    "absAmount": float(round(abs(wallet_sol_delta), 9)),
                    "solBaseFee": sol_base_fee,
                    "solPriorityFee": sol_priority_fee,
                    "jitoTipSol": jito_tip_sol,
                    "walletSolNetExFee": float(round(wallet_sol_delta, 9)),
                    "token2022TransferFees": t22_fees,
                    "feePayer": fee_payer,
                    "counterparty": None,
                    "memo": memo_text,
                    "solscanUrl": solscan_url,
                }
            )
    return lines


def build_reconciliation_report(
    wallet: str,
    balances_snapshot: dict[str, Any],
    tx_pairs: list[tuple[str, dict[str, Any] | None]],
    *,
    since_date: str | None = None,
    until_date: str | None = None,
    stablecoins_only: bool = True,
    allowed_symbols: set[str] | None = None,
) -> dict[str, Any]:
    """Assemble full trial balance, fee breakdown, and audit journal lines."""
    journal: list[dict[str, Any]] = []
    skipped_null_txs = 0

    for sig, tx in tx_pairs:
        if not tx:
            skipped_null_txs += 1
            continue
        lines = parse_transaction_entry(
            sig,
            tx,
            wallet=wallet,
            stablecoins_only=stablecoins_only,
            allowed_symbols=allowed_symbols,
        )
        for line in lines:
            ts = line.get("timestampUtc") or ""
            date_part = ts[:10]
            if since_date and date_part and date_part < since_date:
                continue
            if until_date and date_part and date_part > until_date:
                continue
            journal.append(line)

    journal.sort(key=lambda x: str(x.get("timestampUtc") or ""), reverse=True)

    asset_summary: dict[str, dict[str, Any]] = {}
    total_base_fee = Decimal("0")
    total_priority_fee = Decimal("0")
    total_jito_tip = Decimal("0")
    failed_tx_sigs: set[str] = set()
    unique_sigs: set[str] = set()

    for row in journal:
        sig = str(row["signature"])
        unique_sigs.add(sig)
        if row["status"] == "FAILED":
            failed_tx_sigs.add(sig)
        total_base_fee += _to_decimal(row["solBaseFee"])
        total_priority_fee += _to_decimal(row["solPriorityFee"])
        total_jito_tip += _to_decimal(row["jitoTipSol"])

        asset = str(row["asset"])
        bucket = asset_summary.setdefault(
            asset,
            {
                "asset": asset,
                "mint": row["mint"],
                "tokenProgram": row["tokenProgram"],
                "inflow": Decimal("0"),
                "outflow": Decimal("0"),
                "netFlow": Decimal("0"),
                "txCount": 0,
            },
        )
        amt = _to_decimal(row["amount"])
        if amt > 0:
            bucket["inflow"] += amt
        elif amt < 0:
            bucket["outflow"] += abs(amt)
        bucket["netFlow"] += amt
        bucket["txCount"] += 1

    flows_by_asset = [
        {
            "asset": b["asset"],
            "mint": b["mint"],
            "tokenProgram": b["tokenProgram"],
            "inflow": float(round(b["inflow"], 6)),
            "outflow": float(round(b["outflow"], 6)),
            "netFlow": float(round(b["netFlow"], 6)),
            "txCount": b["txCount"],
        }
        for b in sorted(asset_summary.values(), key=lambda x: x["asset"])
    ]

    total_sol_fees = total_base_fee + total_priority_fee + total_jito_tip

    return {
        "schemaVersion": "1.0",
        "generatedAtUtc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "wallet": wallet,
        "filters": {
            "sinceDate": since_date,
            "untilDate": until_date,
            "stablecoinsOnly": stablecoins_only,
            "allowedSymbols": sorted(allowed_symbols) if allowed_symbols else None,
        },
        "currentBalances": balances_snapshot,
        "periodSummary": {
            "transactionsAnalyzed": len(unique_sigs),
            "journalLines": len(journal),
            "failedTransactions": len(failed_tx_sigs),
            "skippedUnavailableTransactions": skipped_null_txs,
            "feesSol": {
                "baseFees": float(round(total_base_fee, 9)),
                "priorityFees": float(round(total_priority_fee, 9)),
                "jitoTips": float(round(total_jito_tip, 9)),
                "totalSolCost": float(round(total_sol_fees, 9)),
            },
            "flowsByAsset": flows_by_asset,
        },
        "journal": journal,
    }
