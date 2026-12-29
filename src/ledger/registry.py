"""Verified Solana Mainnet stablecoin mints, Token Program IDs, and Jito tip accounts.

Adapted from northstar-data-lab/sol-stable-ledger (MIT License).
"""

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_MAINNET_RPC = "https://api.mainnet-beta.solana.com"
FALLBACK_MAINNET_RPCS: tuple[str, ...] = (
    "https://api.mainnet-beta.solana.com",
    "https://solana-rpc.publicnode.com",
)

# Official Solana Token Program IDs
SPL_TOKEN_PROGRAM_ID = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM_ID = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"

# Official SPL Memo Program IDs (v1 & v2)
MEMO_PROGRAM_IDS = frozenset(
    {
        "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr",
        "Memo1UhkJRfHyvLMcVucJwxXeuD728EqVDDwQDxFMNo",
    }
)

# Official Jito Mainnet Block Engine tip accounts (used for forensic MEV tip separation)
JITO_TIP_ACCOUNTS = frozenset(
    {
        "96gYZGLnJYVFmbjzopPSU6QiEV5fGqZNyN9nmNhvrZU5",
        "HFqU5x63VTqvQss8hp11i4wVV8bD44PvwucfZ2bU7gRe",
        "Cw8CFyM9FkoMi7K7Crf6HNQqf4uEMzpKw6QNghXLvLkY",
        "ADaUMid9yfUytqMBgopwjb2DTLSokTSzL1zt6iGPaS49",
        "DfXygSm4jCyNCybVYYK6DwvWqjKee8pbDmJGcLWNDXjh",
        "ADuUkR4vqLUMWXxW9gh6D6L8pMSawimctcNZ5pGwDcEt",
        "DttWaMuVvTiduZRnguLF7jNxTgiMBZ1hyAumKUiL2KRL",
        "3AVi9Tg9Uo68tJfuvoKvqKNWKkC5wPdSSdeBnizKZ6jT",
    }
)

LAMPORTS_PER_SOL = 1_000_000_000
BASE_FEE_LAMPORTS_PER_SIG = 5_000


@dataclass(frozen=True)
class StablecoinSpec:
    symbol: str
    name: str
    mint: str
    decimals: int
    peg_currency: str
    issuer: str
    token_program: str
    program_label: str


# Verified Mainnet stablecoin registry (includes BOTH SPL Token and Token-2022 mints)
STABLECOINS: dict[str, StablecoinSpec] = {
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v": StablecoinSpec(
        symbol="USDC",
        name="USD Coin",
        mint="EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
        decimals=6,
        peg_currency="USD",
        issuer="Circle",
        token_program=SPL_TOKEN_PROGRAM_ID,
        program_label="SPL Token",
    ),
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB": StablecoinSpec(
        symbol="USDT",
        name="Tether USD",
        mint="Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",
        decimals=6,
        peg_currency="USD",
        issuer="Tether",
        token_program=SPL_TOKEN_PROGRAM_ID,
        program_label="SPL Token",
    ),
    "2u1tszSeqZ3qBWF3uNGPFc8TzMk2tdiwknnRMWGWjGWH": StablecoinSpec(
        symbol="USDG",
        name="Global Dollar (MAS-Regulated)",
        mint="2u1tszSeqZ3qBWF3uNGPFc8TzMk2tdiwknnRMWGWjGWH",
        decimals=6,
        peg_currency="USD",
        issuer="Paxos Digital Singapore",
        token_program=TOKEN_2022_PROGRAM_ID,
        program_label="Token-2022",
    ),
    "2b1kV6DkPAnxd5ixfnxCpjxmKwqjjaYmCZfHsFu24GXo": StablecoinSpec(
        symbol="PYUSD",
        name="PayPal USD",
        mint="2b1kV6DkPAnxd5ixfnxCpjxmKwqjjaYmCZfHsFu24GXo",
        decimals=6,
        peg_currency="USD",
        issuer="Paxos / PayPal",
        token_program=TOKEN_2022_PROGRAM_ID,
        program_label="Token-2022",
    ),
    "HzwqbKZw8HxMN6bF2yFZNrht3c2iXXzpKcFu7uBEDKtr": StablecoinSpec(
        symbol="EURC",
        name="Euro Coin",
        mint="HzwqbKZw8HxMN6bF2yFZNrht3c2iXXzpKcFu7uBEDKtr",
        decimals=6,
        peg_currency="EUR",
        issuer="Circle",
        token_program=SPL_TOKEN_PROGRAM_ID,
        program_label="SPL Token",
    ),
    "USDSwr9ApdHk5bvJKMjzff41FfuX8bSxdKcR81vTwcA": StablecoinSpec(
        symbol="USDS",
        name="Sky Dollar",
        mint="USDSwr9ApdHk5bvJKMjzff41FfuX8bSxdKcR81vTwcA",
        decimals=6,
        peg_currency="USD",
        issuer="Sky Ecosystem",
        token_program=SPL_TOKEN_PROGRAM_ID,
        program_label="SPL Token",
    ),
}

SYMBOL_TO_MINT: dict[str, str] = {spec.symbol.upper(): mint for mint, spec in STABLECOINS.items()}


def resolve_mint_symbol(mint: str) -> str:
    spec = STABLECOINS.get(mint)
    if spec:
        return spec.symbol
    return f"{mint[:4]}...{mint[-4:]}" if len(mint) > 10 else mint


def resolve_program_label(program_id: str | None, mint: str | None = None) -> str:
    if program_id == TOKEN_2022_PROGRAM_ID:
        return "Token-2022"
    if program_id == SPL_TOKEN_PROGRAM_ID:
        return "SPL Token"
    if mint and mint in STABLECOINS:
        return STABLECOINS[mint].program_label
    return "SPL Token"
