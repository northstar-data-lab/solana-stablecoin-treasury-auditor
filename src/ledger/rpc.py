"""Read-only async Solana JSON-RPC client supporting SPL Token, Token-2022, v0/v1 txs & RPC failover.

Adapted from northstar-data-lab/sol-stable-ledger (MIT License).
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

import httpx

from .registry import (
    DEFAULT_MAINNET_RPC,
    FALLBACK_MAINNET_RPCS,
    LAMPORTS_PER_SOL,
    SPL_TOKEN_PROGRAM_ID,
    STABLECOINS,
    TOKEN_2022_PROGRAM_ID,
)

logger = logging.getLogger(__name__)

_VERSION_RE = re.compile(r"Transaction version \((\d+)\) is not supported")


class SolanaRpcError(RuntimeError):
    """Raised when a Solana JSON-RPC call fails after retries."""


def _parse_token_account_entry(entry: dict[str, Any], default_program_id: str | None = None) -> dict[str, Any]:
    account = entry.get("account") or {}
    info = account.get("data", {}).get("parsed", {}).get("info", {})
    tok_amt = info.get("tokenAmount") or {}
    ui_amt = tok_amt.get("uiAmount")
    if ui_amt is None and tok_amt.get("uiAmountString") is not None:
        try:
            ui_amt = float(tok_amt["uiAmountString"])
        except ValueError:
            ui_amt = 0.0
    prog_id = account.get("owner") or default_program_id or SPL_TOKEN_PROGRAM_ID
    return {
        "tokenAccount": entry.get("pubkey"),
        "mint": info.get("mint"),
        "owner": info.get("owner"),
        "programId": prog_id,
        "uiAmount": float(ui_amt or 0.0),
        "rawAmount": str(tok_amt.get("amount") or "0"),
        "decimals": int(tok_amt.get("decimals") or 0),
        "state": info.get("state"),
    }


class SolanaReadOnlyClient:
    """Strictly read-only Solana JSON-RPC 2.0 client (never holds or accepts private keys)."""

    def __init__(
        self,
        rpc_url: str | None = None,
        *,
        fallback_rpc_urls: tuple[str, ...] | None = None,
        timeout: float = 25.0,
        max_retries: int = 4,
        concurrency: int = 3,
        max_tx_version: int = 1,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        primary = (rpc_url or "").strip() or DEFAULT_MAINNET_RPC
        self.rpc_url = primary
        if fallback_rpc_urls is not None:
            endpoints = [primary, *(u for u in fallback_rpc_urls if u and u != primary)]
        elif primary == DEFAULT_MAINNET_RPC:
            endpoints = list(FALLBACK_MAINNET_RPCS)
        else:
            endpoints = [primary]
        self.endpoints: list[str] = endpoints
        self.timeout = timeout
        self.max_retries = max_retries
        self.concurrency = max(1, concurrency)
        self.max_tx_version = max(0, max_tx_version)
        self._transport = transport
        self._req_id = 0
        self._client: httpx.AsyncClient | None = None
        self._forbidden_methods: dict[str, set[str]] = {}

    async def __aenter__(self) -> "SolanaReadOnlyClient":
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(self.timeout),
            headers={
                "Content-Type": "application/json",
                "User-Agent": "solana-stablecoin-treasury-auditor/1.0",
            },
            transport=self._transport,
        )
        return self

    async def __aexit__(self, *_args: Any) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _candidate_endpoints(self, method: str) -> list[str]:
        allowed = [ep for ep in self.endpoints if method not in self._forbidden_methods.get(ep, set())]
        return allowed or [self.rpc_url]

    async def call(self, method: str, params: list[Any] | None = None) -> Any:
        if self._client is None:
            raise RuntimeError("Client must be used within an 'async with' context")
        self._req_id += 1
        payload = {"jsonrpc": "2.0", "id": self._req_id, "method": method, "params": params or []}

        last_err: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            candidates = self._candidate_endpoints(method)
            for idx, endpoint in enumerate(candidates):
                try:
                    resp = await self._client.post(endpoint, json=payload)
                    if resp.status_code == 403:
                        self._forbidden_methods.setdefault(endpoint, set()).add(method)
                        last_err = SolanaRpcError(f"HTTP 403 on {endpoint} for {method}")
                        continue
                    if resp.status_code == 429:
                        last_err = SolanaRpcError(f"HTTP 429 rate-limited on {endpoint} for {method}")
                        if idx + 1 < len(candidates):
                            logger.warning("RPC 429 on %s (%s); failing over to backup RPC", method, endpoint)
                            continue
                        wait = min(8.0, 0.8 * (2 ** (attempt - 1)))
                        logger.warning("RPC 429 rate-limited on %s; retrying in %.1fs", method, wait)
                        await asyncio.sleep(wait)
                        continue
                    resp.raise_for_status()
                    body = resp.json()
                    if "error" in body and body["error"] is not None:
                        raise SolanaRpcError(f"RPC error in {method}: {body['error']}")
                    return body.get("result")
                except (httpx.HTTPError, ValueError, SolanaRpcError) as exc:
                    last_err = exc
                    if isinstance(exc, SolanaRpcError) and ("-32602" in str(exc) or "-32015" in str(exc)):
                        raise
            if attempt < self.max_retries:
                await asyncio.sleep(min(4.0, 0.6 * attempt))
        raise SolanaRpcError(f"RPC call {method} failed after {self.max_retries} attempts: {last_err}")

    async def get_sol_balance(self, wallet: str) -> float:
        res = await self.call("getBalance", [wallet, {"commitment": "finalized"}])
        lamports = int((res or {}).get("value", 0))
        return round(lamports / LAMPORTS_PER_SOL, 9)

    async def get_stablecoin_token_accounts(
        self,
        wallet: str,
        mints: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Fast per-mint lookup across verified SPL & Token-2022 stablecoins (immune to megawallet timeouts)."""
        target_mints = mints if mints is not None else list(STABLECOINS.keys())
        sem = asyncio.Semaphore(self.concurrency)

        async def _fetch_mint(mint: str) -> list[dict[str, Any]]:
            async with sem:
                spec = STABLECOINS.get(mint)
                default_prog = spec.token_program if spec else SPL_TOKEN_PROGRAM_ID
                res = await self.call(
                    "getTokenAccountsByOwner",
                    [wallet, {"mint": mint}, {"encoding": "jsonParsed"}],
                )
                return [_parse_token_account_entry(e, default_prog) for e in (res or {}).get("value", [])]

        batches = await asyncio.gather(*(_fetch_mint(m) for m in target_mints))
        accounts: list[dict[str, Any]] = []
        for batch in batches:
            accounts.extend(batch)
        return accounts

    async def get_all_token_accounts(
        self,
        wallet: str,
        *,
        stablecoins_only: bool = False,
        mints: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch parsed token accounts from BOTH SPL Token and Token-2022 programs."""
        if stablecoins_only:
            return await self.get_stablecoin_token_accounts(wallet, mints=mints)

        try:
            spl_res, t22_res = await asyncio.gather(
                self.call(
                    "getTokenAccountsByOwner",
                    [wallet, {"programId": SPL_TOKEN_PROGRAM_ID}, {"encoding": "jsonParsed"}],
                ),
                self.call(
                    "getTokenAccountsByOwner",
                    [wallet, {"programId": TOKEN_2022_PROGRAM_ID}, {"encoding": "jsonParsed"}],
                ),
            )
            accounts: list[dict[str, Any]] = []
            for prog_id, res in ((SPL_TOKEN_PROGRAM_ID, spl_res), (TOKEN_2022_PROGRAM_ID, t22_res)):
                for entry in (res or {}).get("value", []):
                    accounts.append(_parse_token_account_entry(entry, prog_id))
            return accounts
        except SolanaRpcError as exc:
            logger.warning(
                "Full programId token scan failed for %s (%s); falling back to verified stablecoin mints",
                wallet,
                exc,
            )
            return await self.get_stablecoin_token_accounts(wallet, mints=mints)

    async def get_signatures(
        self,
        wallet: str,
        *,
        limit: int = 25,
        before: str | None = None,
    ) -> list[dict[str, Any]]:
        """Paginate getSignaturesForAddress up to requested limit."""
        collected: list[dict[str, Any]] = []
        cursor = before
        remaining = max(1, limit)
        while remaining > 0:
            batch_size = min(remaining, 1000)
            opts: dict[str, Any] = {"limit": batch_size, "commitment": "finalized"}
            if cursor:
                opts["before"] = cursor
            batch = await self.call("getSignaturesForAddress", [wallet, opts]) or []
            if not batch:
                break
            collected.extend(batch)
            remaining -= len(batch)
            if len(batch) < batch_size:
                break
            cursor = batch[-1].get("signature")
        return collected[:limit]

    async def get_transaction(self, signature: str) -> dict[str, Any] | None:
        version = self.max_tx_version
        for _ in range(2):
            try:
                return await self.call(
                    "getTransaction",
                    [
                        signature,
                        {
                            "encoding": "jsonParsed",
                            "maxSupportedTransactionVersion": version,
                            "commitment": "finalized",
                        },
                    ],
                )
            except SolanaRpcError as exc:
                match = _VERSION_RE.search(str(exc))
                if match:
                    bumped = int(match.group(1))
                    if bumped > version:
                        version = bumped
                        self.max_tx_version = max(self.max_tx_version, bumped)
                        continue
                raise
        return None

    async def get_transactions_batch(self, signatures: list[str]) -> list[tuple[str, dict[str, Any] | None]]:
        sem = asyncio.Semaphore(self.concurrency)

        async def _fetch(sig: str) -> tuple[str, dict[str, Any] | None]:
            async with sem:
                tx = await self.get_transaction(sig)
                return sig, tx

        return list(await asyncio.gather(*(_fetch(s) for s in signatures)))
