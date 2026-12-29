"""Offline unit tests and Apify schema guardrail tests for solana-stablecoin-treasury-auditor."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx

from src.ledger.registry import (
    DEFAULT_MAINNET_RPC,
    SPL_TOKEN_PROGRAM_ID,
    TOKEN_2022_PROGRAM_ID,
)
from src.ledger.rpc import SolanaReadOnlyClient
from src.main import run_pipeline
from src.models import PPE_EVENT_NAME

REPO_ROOT = Path(__file__).resolve().parents[1]

WALLET = "9ipHpNhrRsoVbHRBKrwXssevUPPgUdpxZ3HXfvrHUaEg"
COUNTERPARTY = "5hfKNCfkJw77WdGjVGTsRny7FxvCxBgkrpQrcXopYAbC"
JITO_TIP = "96gYZGLnJYVFmbjzopPSU6QiEV5fGqZNyN9nmNhvrZU5"
USDG_MINT = "2u1tszSeqZ3qBWF3uNGPFc8TzMk2tdiwknnRMWGWjGWH"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
PYUSD_MINT = "2b1kV6DkPAnxd5ixfnxCpjxmKwqjjaYmCZfHsFu24GXo"

SIG_USDG = "3c4ipD6pTa28pDBKZyt4rWNFAQ4FQ4C75T5ALuTPRHYSvMxsjWHJtXz2yEUkrocDXjsXoy2g9Kn2BkQNTaqXoCPu"
SIG_FAILED = "5kGtsiwKhuLfZvnu111111111111111111111111111111111111111111111111111111111111111111111111"


def _mock_usdg_tx() -> dict[str, Any]:
    return {
        "slot": 487296858,
        "version": 1,
        "blockTime": 1767000000,
        "transaction": {
            "signatures": [SIG_USDG],
            "message": {
                "accountKeys": [
                    {"pubkey": WALLET, "signer": True, "writable": True},
                    {"pubkey": COUNTERPARTY, "signer": False, "writable": True},
                    {"pubkey": JITO_TIP, "signer": False, "writable": True},
                ],
                "instructions": [
                    {
                        "programId": TOKEN_2022_PROGRAM_ID,
                        "program": "spl-token",
                        "parsed": {
                            "type": "transferCheckedWithFee",
                            "info": {
                                "mint": USDG_MINT,
                                "authority": COUNTERPARTY,
                                "source": "SrcATA111111111111111111111111111111111111",
                                "destination": "DstATA111111111111111111111111111111111111",
                                "feeAmount": {"uiAmountString": "0.05"},
                            },
                        },
                    },
                    {
                        "program": "system",
                        "parsed": {
                            "type": "transfer",
                            "info": {"source": WALLET, "destination": JITO_TIP, "lamports": 100_000},
                        },
                    },
                    {
                        "programId": "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr",
                        "program": "spl-memo",
                        "parsed": "INV-2026-042",
                    },
                ],
            },
        },
        "meta": {
            "err": None,
            "fee": 25_000,
            "computeUnitsConsumed": 42000,
            "preBalances": [1_000_000_000, 500_000_000, 0],
            "postBalances": [999_875_000, 500_000_000, 100_000],
            "preTokenBalances": [
                {
                    "owner": WALLET,
                    "mint": USDG_MINT,
                    "programId": TOKEN_2022_PROGRAM_ID,
                    "uiTokenAmount": {"uiAmountString": "1000.000000"},
                },
                {
                    "owner": COUNTERPARTY,
                    "mint": USDG_MINT,
                    "programId": TOKEN_2022_PROGRAM_ID,
                    "uiTokenAmount": {"uiAmountString": "5000.000000"},
                },
            ],
            "postTokenBalances": [
                {
                    "owner": WALLET,
                    "mint": USDG_MINT,
                    "programId": TOKEN_2022_PROGRAM_ID,
                    "uiTokenAmount": {"uiAmountString": "1250.500000"},
                },
                {
                    "owner": COUNTERPARTY,
                    "mint": USDG_MINT,
                    "programId": TOKEN_2022_PROGRAM_ID,
                    "uiTokenAmount": {"uiAmountString": "4749.500000"},
                },
            ],
            "innerInstructions": [],
        },
    }


def _mock_failed_tx() -> dict[str, Any]:
    return {
        "slot": 487296900,
        "version": 0,
        "blockTime": 1767000600,
        "transaction": {
            "signatures": [SIG_FAILED],
            "message": {
                "accountKeys": [{"pubkey": WALLET, "signer": True, "writable": True}],
                "instructions": [],
            },
        },
        "meta": {
            "err": {"InstructionError": [0, "InsufficientFunds"]},
            "fee": 15_000,
            "preBalances": [1_000_000_000],
            "postBalances": [999_985_000],
            "preTokenBalances": [],
            "postTokenBalances": [],
        },
    }


def _build_mock_transport() -> httpx.MockTransport:
    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        method = body["method"]
        params = body.get("params") or []
        req_id = body.get("id", 1)

        if method == "getBalance":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": req_id, "result": {"value": 2_500_000_000}})

        if method == "getTokenAccountsByOwner":
            filt = params[1] if len(params) > 1 else {}
            mint = filt.get("mint")
            prog = filt.get("programId")
            usdc_entry = {
                "pubkey": "UsdcATA1111111111111111111111111111111111",
                "account": {
                    "owner": SPL_TOKEN_PROGRAM_ID,
                    "data": {
                        "parsed": {
                            "info": {
                                "mint": USDC_MINT,
                                "owner": WALLET,
                                "state": "initialized",
                                "tokenAmount": {"amount": "500000000", "decimals": 6, "uiAmount": 500.0},
                            }
                        }
                    },
                },
            }
            usdg_entry = {
                "pubkey": "UsdgATA1111111111111111111111111111111111",
                "account": {
                    "owner": TOKEN_2022_PROGRAM_ID,
                    "data": {
                        "parsed": {
                            "info": {
                                "mint": USDG_MINT,
                                "owner": WALLET,
                                "state": "initialized",
                                "tokenAmount": {"amount": "1250500000", "decimals": 6, "uiAmount": 1250.5},
                            }
                        }
                    },
                },
            }
            pyusd_entry = {
                "pubkey": "PyusdATA111111111111111111111111111111111",
                "account": {
                    "owner": TOKEN_2022_PROGRAM_ID,
                    "data": {
                        "parsed": {
                            "info": {
                                "mint": PYUSD_MINT,
                                "owner": WALLET,
                                "state": "initialized",
                                "tokenAmount": {"amount": "300000000", "decimals": 6, "uiAmount": 300.0},
                            }
                        }
                    },
                },
            }
            if mint == USDC_MINT or prog == SPL_TOKEN_PROGRAM_ID:
                vals = [usdc_entry]
            elif mint == USDG_MINT:
                vals = [usdg_entry]
            elif mint == PYUSD_MINT:
                vals = [pyusd_entry]
            elif prog == TOKEN_2022_PROGRAM_ID:
                vals = [usdg_entry, pyusd_entry]
            else:
                vals = []
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": req_id, "result": {"value": vals}})

        if method == "getSignaturesForAddress":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": [{"signature": SIG_USDG}, {"signature": SIG_FAILED}],
                },
            )

        if method == "getTransaction":
            sig = params[0]
            if sig == SIG_USDG:
                return httpx.Response(200, json={"jsonrpc": "2.0", "id": req_id, "result": _mock_usdg_tx()})
            if sig == SIG_FAILED:
                return httpx.Response(200, json={"jsonrpc": "2.0", "id": req_id, "result": _mock_failed_tx()})
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": req_id, "result": None})

        return httpx.Response(400, json={"error": f"Unhandled method {method}"})

    return httpx.MockTransport(_handler)


def test_stablecoin_balances_spl_and_token2022() -> None:
    pushed: list[tuple[dict[str, Any], str]] = []

    async def _push(rec: dict[str, Any], ev: str) -> bool:
        pushed.append((rec, ev))
        return False

    summary = asyncio.run(
        run_pipeline(
            {"mode": "stablecoin_balances", "wallets": [WALLET], "stablecoinsOnly": True},
            push_and_charge=_push,
            transport=_build_mock_transport(),
        )
    )
    assert summary["warnings"] == []
    assert summary["recordsReturned"] == 1
    assert len(pushed) == 1
    rec, ev = pushed[0]
    assert ev == PPE_EVENT_NAME
    assert rec["recordType"] == "balance_snapshot"
    assert rec["solBalance"] == 2.5
    assert rec["totalUsdStablecoins"] == 2050.5
    programs = {h["symbol"]: h["tokenProgram"] for h in rec["holdings"]}
    assert programs == {"USDC": "SPL Token", "USDG": "Token-2022", "PYUSD": "Token-2022"}


def test_reconcile_wallet_fees_jito_memo_and_exports() -> None:
    pushed: list[dict[str, Any]] = []
    kv_files: dict[str, str] = {}

    async def _push(rec: dict[str, Any], _ev: str) -> bool:
        pushed.append(rec)
        return False

    async def _kv(key: str, content: str, _ctype: str) -> None:
        kv_files[key] = content

    summary = asyncio.run(
        run_pipeline(
            {
                "mode": "reconcile_wallet",
                "wallets": [WALLET],
                "limitPerWallet": 10,
                "stablecoinsOnly": True,
                "generateAccountingExports": True,
            },
            push_and_charge=_push,
            kv_write=_kv,
            transport=_build_mock_transport(),
        )
    )
    assert summary["warnings"] == []
    assert summary["recordsReturned"] == 2
    assert set(summary["accountingExports"]) == {"LEDGER_CSV", "XERO_CSV", "QUICKBOOKS_CSV", "REPORT_MD"}
    assert "*Date,*Amount,Payee,Description,Reference,Check Number" in kv_files["XERO_CSV"]
    assert "Date,Description,Amount" in kv_files["QUICKBOOKS_CSV"]
    assert "INV-2026-042" in kv_files["XERO_CSV"]

    by_sig = {r["signature"]: r for r in pushed}
    usdg_row = by_sig[SIG_USDG]
    assert usdg_row["asset"] == "USDG"
    assert usdg_row["tokenProgram"] == "Token-2022"
    assert usdg_row["direction"] == "INFLOW"
    assert usdg_row["amount"] == 250.5
    assert usdg_row["solBaseFee"] == 0.000005
    assert usdg_row["solPriorityFee"] == 0.00002
    assert usdg_row["jitoTipSol"] == 0.0001
    assert usdg_row["totalSolFee"] == 0.000125
    assert usdg_row["memo"] == "INV-2026-042"
    assert usdg_row["token2022TransferFees"][0]["feeUiAmount"] == "0.05"

    failed_row = by_sig[SIG_FAILED]
    assert failed_row["status"] == "FAILED"
    assert failed_row["direction"] == "FEE_BURN"
    assert failed_row["solBaseFee"] == 0.000005
    assert failed_row["solPriorityFee"] == 0.00001


def test_explain_transaction_without_perspective_wallet_keeps_both_sides() -> None:
    pushed: list[dict[str, Any]] = []

    async def _push(rec: dict[str, Any], _ev: str) -> bool:
        pushed.append(rec)
        return False

    summary = asyncio.run(
        run_pipeline(
            {
                "mode": "explain_transaction",
                "signatures": [SIG_USDG],
                "includeRawTx": True,
            },
            push_and_charge=_push,
            transport=_build_mock_transport(),
        )
    )
    assert summary["warnings"] == []
    assert len(pushed) == 1
    rec = pushed[0]
    assert rec["recordType"] == "transaction_forensics"
    assert rec["entriesCount"] == 2
    amounts = sorted(e["amount"] for e in rec["entries"])
    assert amounts == [-250.5, 250.5]
    assert rec["_rawMeta"]["version"] == 1


def test_ppe_budget_limit_and_invalid_inputs() -> None:
    pushed: list[dict[str, Any]] = []

    async def _push(rec: dict[str, Any], _ev: str) -> bool:
        pushed.append(rec)
        return True  # Simulate Apify event_charge_limit_reached on first record

    summary = asyncio.run(
        run_pipeline(
            {
                "mode": "reconcile_wallet",
                "wallets": ["not-a-valid-wallet", WALLET],
                "limitPerWallet": 10,
                "generateAccountingExports": False,
            },
            push_and_charge=_push,
            transport=_build_mock_transport(),
        )
    )
    assert len(summary["warnings"]) == 1
    assert "Skipped invalid Solana wallet" in summary["warnings"][0]
    assert summary["matchedRecords"] == 2
    assert summary["recordsReturned"] == 1
    assert summary["budgetLimitReached"] is True


def test_rpc_failover_and_tx_version_bump() -> None:
    calls: list[tuple[str, str, int | None]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        method = body["method"]
        url = str(request.url)
        opts = body["params"][1] if len(body["params"]) > 1 and isinstance(body["params"][1], dict) else {}
        ver = opts.get("maxSupportedTransactionVersion")
        calls.append((url, method, ver))

        if url == DEFAULT_MAINNET_RPC and method == "getBalance":
            return httpx.Response(429, json={"error": "rate limited"})
        if method == "getBalance":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"value": 1_000_000_000}})
        if method == "getTransaction" and ver == 0:
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "error": {
                        "code": -32015,
                        "message": 'Transaction version (1) is not supported by the requesting client.',
                    },
                },
            )
        if method == "getTransaction" and ver == 1:
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": _mock_usdg_tx()})
        return httpx.Response(500)

    async def _run() -> tuple[float, dict[str, Any] | None]:
        async with SolanaReadOnlyClient(
            rpc_url=DEFAULT_MAINNET_RPC,
            max_tx_version=0,
            transport=httpx.MockTransport(_handler),
        ) as client:
            bal = await client.get_sol_balance(WALLET)
            tx = await client.get_transaction(SIG_USDG)
            return bal, tx

    bal, tx = asyncio.run(_run())
    assert bal == 1.0
    assert tx is not None and tx["slot"] == 487296858
    assert any(c[0] == "https://solana-rpc.publicnode.com" and c[1] == "getBalance" for c in calls)
    assert any(c[1] == "getTransaction" and c[2] == 1 for c in calls)


def test_apify_schema_guardrails() -> None:
    actor_json = json.loads((REPO_ROOT / ".actor/actor.json").read_text(encoding="utf-8"))
    assert actor_json["version"] == "1.0"
    assert len(actor_json["title"]) <= 63
    assert actor_json["output"] == "./output_schema.json"

    input_schema = json.loads((REPO_ROOT / ".actor/input_schema.json").read_text(encoding="utf-8"))
    for prop_name, prop in input_schema["properties"].items():
        if prop.get("editor") == "stringList":
            assert "enum" not in (prop.get("items") or {}), f"stringList {prop_name} must not have items.enum"
    assert input_schema["properties"]["rpcUrl"].get("isSecret") is True

    ppe = json.loads((REPO_ROOT / ".actor/pay_per_event.json").read_text(encoding="utf-8"))
    assert ppe[PPE_EVENT_NAME]["eventPriceUsd"] == 0.01
