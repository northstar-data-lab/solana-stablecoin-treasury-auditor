# Solana Stablecoin & Token-2022 Treasury Auditor (MCP API)

**100% read-only**, zero-proxy, **MCP-ready** Solana accounting, treasury reconciliation, and forensic transaction auditing Actor — purpose-built to cover **both classic SPL Token and Token-2022 (`Token Extensions`)** stablecoins (**USDG, PYUSD, USDC, USDT, EURC, USDS**).

Powered by the open-source MIT engine [`northstar-data-lab/sol-stable-ledger`](https://github.com/northstar-data-lab/sol-stable-ledger) and designed for **AI agents (Claude, ChatGPT, Cursor via Apify MCP)**, **crypto CFOs / DAO treasuries**, **Web3 bookkeepers (Xero / QuickBooks)**, and **automated compliance pipelines (n8n / Make)**.

---

## Why This Actor? (The Solana Token-2022 Accounting Gap)

Most legacy Solana wallet trackers and tax CSV scripts only query the classic SPL Token program (`TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA`). On Solana Mainnet, **both Paxos Global Dollar (`USDG`) and PayPal USD (`PYUSD`) run on Token-2022 (`TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb`)** — causing legacy accounting scripts to silently miss USDG and PYUSD balances and transfers.

This Actor closes that gap with zero custody risk:
- **Dual-Program Coverage**: Reads both **SPL Token** and **Token-2022** natively, supporting Solana v0 and v1 versioned transactions (`maxSupportedTransactionVersion: 1`).
- **Forensic Network Cost Decomposition**: Splits every transaction's **Base Fee** (`5,000 lamports/sig`), **Priority Fee** (compute budget), **Jito MEV Tips** (matched against all 8 official Jito Block Engine tip accounts), **Token-2022 Transfer Fees** (`transferCheckedWithFee`), and **Failed Transaction Fee Burns**.
- **Bookkeeping Exports Included**: In `reconcile_wallet` mode, automatically writes ready-to-import **`XERO_CSV`**, **`QUICKBOOKS_CSV`**, **`LEDGER_CSV`**, and **`REPORT_MD`** files to the run's Key-Value Store (at no extra Pay-Per-Event cost).
- **Strictly Read-Only Security**: Never asks for, stores, or touches private keys, seed phrases, or signing endpoints. Optional private RPC URLs (Helius / QuickNode / Triton) are stored as Apify secrets (`isSecret: true`).

---

## Supported Verified Mainnet Stablecoins

| Symbol | Name | Issuer | Token Program | Mainnet Mint |
| :---: | :--- | :--- | :---: | :--- |
| **USDG** | Global Dollar (MAS-Regulated) | Paxos Digital Singapore | **Token-2022** | `2u1tszSeqZ3qBWF3uNGPFc8TzMk2tdiwknnRMWGWjGWH` |
| **PYUSD** | PayPal USD | Paxos / PayPal | **Token-2022** | `2b1kV6DkPAnxd5ixfnxCpjxmKwqjjaYmCZfHsFu24GXo` |
| **USDC** | USD Coin | Circle | SPL Token | `EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v` |
| **USDT** | Tether USD | Tether | SPL Token | `Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB` |
| **EURC** | Euro Coin | Circle | SPL Token | `HzwqbKZw8HxMN6bF2yFZNrht3c2iXXzpKcFu7uBEDKtr` |
| **USDS** | Sky Dollar | Sky Ecosystem | SPL Token | `USDSwr9ApdHk5bvJKMjzff41FfuX8bSxdKcR81vTwcA` |

*(Uncheck `stablecoinsOnly` to include all arbitrary SPL and Token-2022 tokens alongside stablecoins.)*

---

## 3 Audit Modes

### 1. `reconcile_wallet` (Default) — Treasury Reconciliation & Bookkeeping Exports
Audits one or more Solana public wallets, outputting normalized accounting journal lines (`recordType: "journal_entry"`) with signed inflow/outflow deltas, fee decomposition, counterparties, SPL Memos, and Solscan links. Also generates `XERO_CSV`, `QUICKBOOKS_CSV`, `LEDGER_CSV`, and `REPORT_MD` in the default Key-Value Store.

```json
{
  "mode": "reconcile_wallet",
  "wallets": ["9ipHpNhrRsoVbHRBKrwXssevUPPgUdpxZ3HXfvrHUaEg"],
  "limitPerWallet": 15,
  "stablecoinsOnly": true,
  "generateAccountingExports": true,
  "maxItems": 50
}
```

### 2. `stablecoin_balances` — Live Multi-Wallet SPL + Token-2022 Holdings Snapshot
Returns a real-time read-only treasury snapshot (`recordType: "balance_snapshot"`) per wallet with native SOL, `totalUsdStablecoins`, `totalEurStablecoins`, and per-mint Token Program attribution.

```json
{
  "mode": "stablecoin_balances",
  "wallets": ["9ipHpNhrRsoVbHRBKrwXssevUPPgUdpxZ3HXfvrHUaEg"],
  "stablecoinsOnly": true
}
```

### 3. `explain_transaction` — Forensic Single / Batch Transaction Breakdown
Decomposes one or more Solana transaction signatures (`recordType: "transaction_forensics"`) into SPL & Token-2022 balance deltas, base vs priority fees, Jito MEV tips, Token-2022 transfer fees, and SPL memos.

```json
{
  "mode": "explain_transaction",
  "signatures": [
    "3c4ipD6pTa28pDBKZyt4rWNFAQ4FQ4C75T5ALuTPRHYSvMxsjWHJtXz2yEUkrocDXjsXoy2g9Kn2BkQNTaqXoCPu"
  ],
  "stablecoinsOnly": true
}
```

---

## Using with AI Agents via Apify MCP

Connect this Actor directly to Claude, Cursor, or any MCP-compatible client via Apify's hosted MCP server:

```text
https://mcp.apify.com/?tools=northstar-data-lab/solana-stablecoin-treasury-auditor
```

Example agent prompts:
- *"Check the live USDC, USDG, and PYUSD treasury balances across these three Solana wallets and flag which holdings use Token-2022."*
- *"Reconcile our Solana grant wallet for the last 25 transactions, separate priority fees and Jito MEV tips from base fees, and give me the Xero CSV."*
- *"Forensically explain Solana transaction `3c4ipD...` including exact Token-2022 movements and fees."*

---

## Pay-Per-Event (PPE) Pricing

- **Event**: `record-extracted` — **\$0.01 per normalized record** pushed to the Dataset (`journal_entry`, `balance_snapshot`, or `transaction_forensics`).
- Key-Value Store run summary (`OUTPUT`) and bookkeeping export files (`XERO_CSV`, `QUICKBOOKS_CSV`, `LEDGER_CSV`, `REPORT_MD`) are included at **no extra PPE charge**.
- Set `maxItems` or an Apify run spend cap to strictly bound costs.

---

## Local Development & Open-Source Engine

```bash
pip install -r requirements.txt
python3 -m src --local-input sample_input.json --local-export-dir _local_out
```

Built and maintained by **Northstar Data Lab** (MIT Licensed). Open-source CLI & stdio MCP engine: [`northstar-data-lab/sol-stable-ledger`](https://github.com/northstar-data-lab/sol-stable-ledger).
