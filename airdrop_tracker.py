#!/usr/bin/env python3
"""Airdrop Potential Tracker — read-only wallet activity checker.

Checks a wallet's on-chain activity (EVM + Solana) against a curated list
of potential-airdrop projects and prints a done / not-done checklist.

READ-ONLY: this tool only queries public RPCs and public block explorers.
It never asks for private keys, seed phrases, or a wallet connection.
It cannot guarantee any airdrop — the checklist is a heuristic guide.

Usage:
    python3 airdrop_tracker.py --address 0xYourWalletAddress
    python3 airdrop_tracker.py --address 0x... --solana YourSolanaAddress
    python3 airdrop_tracker.py --address 0x... --chains ethereum,base --json
    python3 airdrop_tracker.py --help
"""

import argparse
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

try:
    import requests
except ImportError:  # pragma: no cover
    print("Missing dependency: requests. Install it with: pip install -r requirements.txt")
    sys.exit(1)

VERSION = "0.1.16"
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
RPC_TIMEOUT = 10
EXPLORER_TIMEOUT = 20

DISCLAIMER = (
    "DISCLAIMER: This is a heuristic guide, not a guarantee of any airdrop. "
    "Airdrop criteria are set by each project, change without notice, and are "
    "often undisclosed. On-chain activity is only one possible factor. "
    "Never pay anyone who promises you an airdrop, and never share your "
    "private key or seed phrase with anyone."
)

EVM_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
B58_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


def load_json_file(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except json.JSONDecodeError as exc:
        print(f"Warning: could not parse {path}: {exc}", file=sys.stderr)
        return default


def load_env_file(path):
    """Tiny .env parser (no extra dependency). Returns dict of KEY=VALUE."""
    env = {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                env[key.strip()] = value.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return env


def _valid_ts(value):
    """Epoch seconds from an explorer/RPC field, or None if malformed.

    BUG fixed in v0.1.16: timestamp fields were assumed to be digit
    strings in a sane range, so an integer timeStamp crashed
    analyze_txs with AttributeError ('int' has no isdigit) and an
    out-of-range value crashed the whole run in fromtimestamp
    (verified 2026-12-23 with mocked txlist rows). Accept digit
    strings and numbers, reject bools/non-numerics and anything
    outside 1970-2100; a malformed timestamp then costs only that
    row's date, not the report.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        if not value.isdigit():
            return None
        value = int(value)
    if not isinstance(value, (int, float)):
        return None
    ts = int(value)
    return ts if 0 < ts < 4102444800 else None  # before 2100-01-01 UTC


def fmt_date(ts):
    ts = _valid_ts(ts)
    if ts is None:
        return "-"
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")


def fmt_amount(value, decimals=4):
    return f"{value:,.{decimals}f}"


# ---------------------------------------------------------------- RPC helpers

def rpc_call(url, method, params, timeout=RPC_TIMEOUT):
    """Single JSON-RPC call. Returns result or None on any failure.

    Retries transient HTTP 429 / 5xx responses with a short backoff:
    shared public RPCs rate-limit bursts, and a single 429 on
    eth_getTransactionCount must not turn into a wrong "0 transactions"
    (or a 429 on eth_getBalance into a wrong "0 balance") for that
    chain. Verified 2026-12-05 on the Robinhood Chain public RPC:
    two back-to-back calls got a 429 on the second, while a single
    call after a pause returned 200. Connection errors and timeouts
    are still an immediate None (the endpoint is down, not busy),
    and a JSON-RPC error object is still a final None.
    """
    delay = 1.0
    for attempt in range(3):
        try:
            resp = requests.post(
                url,
                json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                timeout=timeout,
                headers={"Content-Type": "application/json"},
            )
        except Exception:
            return None
        if resp.status_code == 429 or resp.status_code >= 500:
            if attempt < 2:
                time.sleep(delay)
                delay *= 2
                continue
            return None
        try:
            data = resp.json()
        except Exception:
            return None
        if not isinstance(data, dict):
            # A well-formed JSON-RPC response is an object. A bare
            # array / string from a misbehaving endpoint is not a
            # result — treat the call as failed, not as data.
            # BUG fixed in v0.1.10: the .get() below assumed a dict,
            # so a non-object JSON body crashed the whole run with an
            # uncaught AttributeError (verified with a mocked array
            # body) instead of marking that source unavailable.
            return None
        if "error" in data:
            return None
        return data.get("result")
    return None


def rpc_call_any(urls, method, params):
    """Try each RPC URL in order until one answers."""
    for url in urls:
        result = rpc_call(url, method, params)
        if result is not None:
            return result
    return None


# ---------------------------------------------------------------- EVM chains

def fetch_chain_stats(chain_key, chain, address, max_txs, etherscan_key):
    """Balance + tx count via public RPC; tx history via Blockscout (keyless)
    with an Etherscan V2 fallback when an API key is configured."""
    stats = {
        "key": chain_key,
        "name": chain.get("name", chain_key),
        "symbol": chain.get("symbol", "ETH"),
        "available": False,
        "rpc_available": True,
        "tx_count_available": False,
        "balance_available": False,
        "balance": 0.0,
        "tx_count": 0,
        "first_tx": None,
        "last_tx": None,
        "sampled_txs": 0,
        "outgoing_sampled": 0,
        "history_available": False,
        "txs": [],
    }
    rpcs = chain.get("rpc", [])
    if isinstance(rpcs, str):
        rpcs = [rpcs]

    tx_count_hex = rpc_call_any(rpcs, "eth_getTransactionCount", [address, "latest"])
    balance_hex = rpc_call_any(rpcs, "eth_getBalance", [address, "latest"])
    # The RPC and the explorer are independent sources: a dead RPC must
    # not hide a working explorer. Previously both RPC calls failing
    # returned early and history was never tried, so a chain whose RPC
    # was down reported fully unavailable (score 0, all its checks
    # UNKNOWN) even when its Blockscout answered fine — verified
    # 2026-12-08 by pointing Ethereum at a dead RPC: the chain came
    # back unavailable with 0 sampled txs despite a live explorer. Now
    # the history fetch runs either way; the chain counts as available
    # when either source answers. When only the explorer answered, the
    # nonce/balance stay 0 — unknown, not zero — and the sampled
    # outbound txs rescue the score / checklist, as designed.
    # BUG fixed in v0.1.8: when only ONE of the two RPC calls failed,
    # the failed figure was still reported as 0 — a wallet holding
    # funds showed "0.0000 ETH" (verified 2026-12-09: a mocked
    # eth_getBalance failure with a working eth_getTransactionCount
    # printed a 0 balance as fact). The two figures are now tracked
    # separately (tx_count_available / balance_available) and the
    # report prints "?" for whichever the RPC did not return.
    rpc_ok = tx_count_hex is not None or balance_hex is not None
    stats["rpc_available"] = rpc_ok
    if rpc_ok:
        stats["available"] = True
        stats["tx_count_available"] = tx_count_hex is not None
        stats["balance_available"] = balance_hex is not None
        try:
            stats["tx_count"] = int(tx_count_hex, 16) if tx_count_hex else 0
        except (TypeError, ValueError):
            stats["tx_count"] = 0
        try:
            stats["balance"] = int(balance_hex, 16) / 10**18 if balance_hex else 0.0
        except (TypeError, ValueError):
            stats["balance"] = 0.0

    txs = fetch_tx_history(chain, address, max_txs, etherscan_key)
    if txs is not None:
        stats["available"] = True
        # The explorer answered — even an empty list is real history
        # (the wallet has no transactions on this chain), so history
        # counts as available and checklist checks report TODO, not
        # UNKNOWN, when nothing matches.
        stats["history_available"] = True
        stats["txs"] = txs
        stats["sampled_txs"] = len(txs)
        # Outgoing txs in the sample (sent by the wallet). The Blockscout /
        # Etherscan txlist includes inbound transfers too, and the RPC
        # tx count is the outgoing nonce — so when the nonce call fails or
        # the wallet only ever received funds, this is the only proof of
        # real activity on the chain. It also rescues the score / checklist
        # when eth_getTransactionCount transiently returns 0.
        stats["outgoing_sampled"] = sum(
            1 for t in txs if (t.get("from") or "").lower() == address
        )
        stamps = [ts for t in txs
                if (ts := _valid_ts(t.get("timeStamp"))) is not None
                and (t.get("from") or "").lower() == address]
        if stamps:
            # Only transactions the wallet SENT count as its activity:
            # an inbound-only sample (wallet only ever received funds)
            # must not yield first/last dates — receiving is not
            # activity and must not feed the wallet-age score.
            stats["last_tx"] = max(stamps)
            first = fetch_first_tx(chain, address, etherscan_key)
            stats["first_tx"] = first if first is not None else min(stamps)
    return stats


def fetch_first_tx(chain, address, etherscan_key):
    """Timestamp of the wallet's oldest SENT transaction, or None.

    Only outgoing transactions count: the oldest entry in the
    ascending txlist is often an inbound funding transfer, which
    is not the wallet's activity and must not feed the age score.
    """
    base = chain.get("blockscout")
    ts = None
    if base:
        ts = _blockscout_first_tx(base, address)
    if ts is None and etherscan_key and chain.get("etherscan_chain_id"):
        ts = _etherscan_first_tx(chain["etherscan_chain_id"], address, etherscan_key)
    return ts


def _first_tx_from_result(result, address):
    """Timestamp of the first SENT tx in an ascending txlist page."""
    if isinstance(result, list):
        for tx in result:
            if (tx.get("from") or "").lower() == address:
                ts = _valid_ts(tx.get("timeStamp"))
                if ts is not None:
                    return ts
    return None


def _blockscout_first_tx(base, address):
    # A wallet's first transactions are often inbound funding, so
    # scan the oldest pages for the first one it actually sent
    # (up to 300 oldest txs — beyond that the sampled minimum is
    # the fallback, which never credits inbound activity).
    for page in (1, 2, 3):
        try:
            resp = requests.get(
                base,
                params={"module": "account", "action": "txlist", "address": address,
                        "startblock": 0, "endblock": 99999999, "page": page,
                        "offset": 100, "sort": "asc"},
                timeout=EXPLORER_TIMEOUT,
                headers={"User-Agent": "airdrop-potential-tracker/0.1"},
            )
            ts = _first_tx_from_result(resp.json().get("result"), address)
        except Exception:
            return None
        if ts is not None:
            return ts
    return None


def _etherscan_first_tx(chain_id, address, api_key):
    for page in (1, 2, 3):
        try:
            resp = requests.get(
                "https://api.etherscan.io/v2/api",
                params={"chainid": chain_id, "module": "account", "action": "txlist",
                        "address": address, "startblock": 0, "endblock": 99999999,
                        "page": page, "offset": 100, "sort": "asc", "apikey": api_key},
                timeout=EXPLORER_TIMEOUT,
            )
            ts = _first_tx_from_result(resp.json().get("result"), address)
        except Exception:
            return None
        if ts is not None:
            return ts
    return None


def fetch_tx_history(chain, address, max_txs, etherscan_key):
    """Return up to max_txs transactions (most recent first), or None if no
    explorer could be reached. An empty list means the explorer answered
    and the wallet genuinely has no transactions — that is history, not
    missing data, so callers must not treat it as unavailable."""
    txs = None
    base = chain.get("blockscout")
    if base:
        txs = _blockscout_txlist(base, address, max_txs)
    if txs is None and etherscan_key and chain.get("etherscan_chain_id"):
        txs = _etherscan_txlist(chain["etherscan_chain_id"], address, max_txs, etherscan_key)
    return txs


def _blockscout_txlist(base, address, max_txs):
    out = []
    answered = False  # True once an explorer page returns a tx list
    page = 1
    per_page = 200
    while len(out) < max_txs:
        try:
            resp = requests.get(
                base,
                params={
                    "module": "account",
                    "action": "txlist",
                    "address": address,
                    "startblock": 0,
                    "endblock": 99999999,
                    "page": page,
                    "offset": per_page,
                    "sort": "desc",
                },
                timeout=EXPLORER_TIMEOUT,
                headers={"User-Agent": "airdrop-potential-tracker/0.1"},
            )
            data = resp.json()
        except Exception:
            # A failed page after some answered pages still yields the
            # partial sample; a failure before any answer means the
            # explorer was unreachable (None), not "no transactions".
            return out if answered else None
        # BUG fixed in v0.1.10: data.get() assumed a JSON object, so a
        # non-object body (e.g. a bare array) crashed the whole run
        # with an uncaught AttributeError (verified with a mocked array
        # body) instead of marking this chain's history unavailable.
        result = data.get("result") if isinstance(data, dict) else None
        if isinstance(result, list):
            answered = True
        if not isinstance(result, list) or not result:
            break
        # Malformed rows (non-objects) are dropped: downstream code
        # calls tx.get(...) on every sampled row, so one bad row must
        # not crash the analysis of the rest.
        out.extend(t for t in result if isinstance(t, dict))
        if len(result) < per_page:
            break
        page += 1
        if page > 10:  # safety cap: 2000 txs max per chain
            break
    return out[:max_txs] if answered else None


def _etherscan_txlist(chain_id, address, max_txs, api_key):
    out = []
    answered = False  # True once an explorer page returns a tx list
    page = 1
    per_page = 200
    while len(out) < max_txs:
        try:
            resp = requests.get(
                "https://api.etherscan.io/v2/api",
                params={
                    "chainid": chain_id,
                    "module": "account",
                    "action": "txlist",
                    "address": address,
                    "startblock": 0,
                    "endblock": 99999999,
                    "page": page,
                    "offset": per_page,
                    "sort": "desc",
                    "apikey": api_key,
                },
                timeout=EXPLORER_TIMEOUT,
            )
            data = resp.json()
        except Exception:
            return out if answered else None
        result = data.get("result") if isinstance(data, dict) else None
        if isinstance(result, list):
            answered = True
        if not isinstance(result, list) or not result:
            break
        # Same v0.1.10 hardening as the Blockscout fetcher: drop
        # non-object rows so one malformed entry cannot crash the
        # analysis of the rest.
        out.extend(t for t in result if isinstance(t, dict))
        if len(result) < per_page:
            break
        page += 1
        if page > 10:
            break
    return out[:max_txs] if answered else None


# ---------------------------------------------------------------- tx analysis

def _tx_failed(tx):
    """True when the explorer marks the tx as reverted/failed.

    Blockscout/Etherscan txlist rows carry isError ("1" = failed) and
    txreceipt_status ("0" = failed, "" on pre-Byzantium txs). A failed
    tx still proves the wallet was active (it counts toward the nonce,
    active days and counterparties), but it did not bridge, swap or
    trade — so it must not satisfy bridge/DEX/contract checks.
    BUG fixed in v0.1.12: a wallet whose only Seaport/bridge txs had
    reverted still reported those checklist tasks DONE (verified
    2026-12-13 with mocked reverted txlist rows).
    """
    return str(tx.get("isError", "")) == "1" or str(tx.get("txreceipt_status", "")) == "0"


def analyze_txs(chain_stats, contracts, address):
    """Summarise sampled transactions: distinct protocols, bridges, DEX use.

    Only outgoing transactions (sent by the wallet) count as activity.
    The explorer txlist also returns inbound transfers (to == wallet);
    counting those would credit the wallet for things other people did —
    e.g. a wallet that only ever received funds would show active days
    and a counterparty (itself). Contract creations have an empty 'to'
    and are still counted as activity via their timestamp.
    """
    label_hits = {}   # label -> {"category": str, "count": int}
    bridge_hits = {}
    dex_hits = {}
    counterparties = set()
    active_days = set()
    for stats in chain_stats:
        for tx in stats.get("txs", []):
            to = (tx.get("to") or "").lower()
            # BUG fixed in v0.1.14: a self-transfer (from == to == wallet)
            # was skipped as if it were inbound, so its active day was
            # lost even though the wallet sent it (verified 2026-12-15
            # with a mocked self-transfer: active_days 0). Only a tx
            # sent by someone else to the wallet is inbound. A
            # self-transfer still counts as activity below, but the
            # wallet is not its own counterparty / protocol.
            if to == address and (tx.get("from") or "").lower() != address:
                continue  # inbound transfer to the wallet, not its activity
            if to and to != address:
                counterparties.add(to)
                entry = contracts.get(to) if not _tx_failed(tx) else None
                if entry:
                    label = entry["label"]
                    label_hits.setdefault(label, {"category": entry.get("category", "other"), "count": 0})
                    label_hits[label]["count"] += 1
                    if entry.get("category") == "bridge":
                        bridge_hits[label] = bridge_hits.get(label, 0) + 1
                    if entry.get("category") == "dex":
                        dex_hits[label] = dex_hits.get(label, 0) + 1
            ts = _valid_ts(tx.get("timeStamp"))
            if ts is not None:
                active_days.add(datetime.fromtimestamp(ts, tz=timezone.utc).date())
    return {
        "distinct_counterparties": len(counterparties),
        "labels": dict(sorted(label_hits.items(), key=lambda kv: -kv[1]["count"])),
        "bridges": dict(sorted(bridge_hits.items(), key=lambda kv: -kv[1])),
        "dex": dict(sorted(dex_hits.items(), key=lambda kv: -kv[1])),
        "active_days": len(active_days),
    }


# ---------------------------------------------------------------- Solana

SOLANA_RPC = "https://api.mainnet-beta.solana.com"


def fetch_solana_stats(address, max_signatures=100):
    """Balance + recent signatures via the public Solana RPC (no key)."""
    stats = {
        "available": False,
        "balance_available": False,
        "balance_sol": 0.0,
        "signature_count_sampled": 0,
        "first_tx": None,
        "last_tx": None,
        "programs": {},
    }
    balance = rpc_call(SOLANA_RPC, "getBalance", [address])
    sigs = rpc_call(
        SOLANA_RPC,
        "getSignaturesForAddress",
        [address, {"limit": max_signatures}],
        timeout=15,
    )
    if balance is None and sigs is None:
        return stats
    stats["available"] = True
    # BUG fixed in v0.1.9: same class as the v0.1.8 EVM fix — when
    # getBalance failed but getSignaturesForAddress answered, the
    # balance printed as "0.0000 SOL" as fact (verified 2026-12-10
    # with a mocked getBalance failure: balance_sol 0.0, no flag).
    # A failed balance call is now tracked separately and the report
    # prints "?" instead of a 0 it never saw.
    if isinstance(balance, dict) and isinstance(balance.get("value"), (int, float)):
        stats["balance_available"] = True
        stats["balance_sol"] = balance["value"] / 10**9
    else:
        stats["balance_available"] = False
        stats["balance_sol"] = 0.0
    if isinstance(sigs, list) and sigs:
        stats["signature_count_sampled"] = len(sigs)
        # BUG fixed in v0.1.15: a malformed signature entry (non-object)
        # crashed here with an uncaught AttributeError before the
        # v0.1.10 skip in the loop below could ever run (verified
        # 2026-12-19 with a mocked string entry in the sig list).
        # Only object entries with a numeric blockTime feed first/last.
        times = [ts for s in sigs if isinstance(s, dict)
                 and (ts := _valid_ts(s.get("blockTime"))) is not None]
        if times:
            stats["first_tx"] = min(times)
            stats["last_tx"] = max(times)
        # Inspect a few recent transactions for program interactions.
        programs = {}
        for sig in sigs[:15]:
            # v0.1.10: a malformed signature entry (non-object, or no
            # "signature" key) must be skipped, not crash the run.
            sig_id = sig.get("signature") if isinstance(sig, dict) else None
            if not sig_id:
                continue
            tx = rpc_call(
                SOLANA_RPC,
                "getTransaction",
                [sig_id, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0}],
                timeout=15,
            )
            if not tx:
                continue
            for pid in _solana_program_ids(tx):
                programs[pid] = programs.get(pid, 0) + 1
        stats["programs"] = programs
    return stats


def _solana_program_ids(tx):
    """Collect program IDs from a jsonParsed transaction (top-level + inner).

    A failed transaction (meta.err set) executed no program successfully,
    so it credits none — the Solana counterpart of the v0.1.12 EVM
    reverted-tx fix. BUG fixed in v0.1.13: a wallet whose only Jupiter
    transaction had failed still reported the Jupiter task DONE
    (verified 2026-12-14 with a mocked meta.err transaction).
    """
    ids = []
    try:
        meta = tx.get("meta") or {}
        if meta.get("err") is not None:
            return ids
        msg = tx["transaction"]["message"]
        for ix in msg.get("instructions", []):
            pid = ix.get("programId")
            if pid:
                ids.append(pid)
        for group in tx.get("meta", {}).get("innerInstructions", []) or []:
            for ix in group.get("instructions", []):
                pid = ix.get("programId")
                if pid:
                    ids.append(pid)
    except (KeyError, TypeError, AttributeError):
        pass
    return ids


# ---------------------------------------------------------------- scoring

def compute_score(chain_stats, analysis, solana_stats):
    """Heuristic 0-100 activity score. Arbitrary weights — documented here
    and in the README; a high score does not mean an airdrop is coming."""
    score = 0
    used_chains = [s for s in chain_stats
                   if s["available"] and (s["tx_count"] > 0 or s.get("outgoing_sampled", 0) > 0)]
    score += min(len(used_chains) * 10, 30)
    # The tx-count bucket uses the same rescued figure as the
    # checklist: when the RPC nonce call fails, the sampled outbound
    # txs are the only proof of activity, so a chain whose RPC is
    # down must not score 0 txs while its checklist shows DONE.
    # BUG fixed in v0.1.7: total_txs summed only the RPC nonce, so
    # a rescued chain (nonce 0, 250 sampled outbound txs) scored
    # 25 where the same history with a working RPC scored 50.
    total_txs = sum(max(s["tx_count"], s.get("outgoing_sampled", 0))
                    for s in chain_stats)
    if total_txs >= 200:
        score += 25
    elif total_txs >= 50:
        score += 18
    elif total_txs >= 10:
        score += 10
    elif total_txs >= 1:
        score += 4
    firsts = [s["first_tx"] for s in chain_stats if s.get("first_tx")]
    if firsts:
        age_days = (datetime.now(timezone.utc) - datetime.fromtimestamp(min(firsts), tz=timezone.utc)).days
        if age_days >= 730:
            score += 15
        elif age_days >= 365:
            score += 10
        elif age_days >= 90:
            score += 5
    score += min(analysis["distinct_counterparties"] // 5, 15)
    if analysis["bridges"]:
        score += 10
    if solana_stats and solana_stats.get("signature_count_sampled", 0) > 0:
        score += 5
    return min(score, 100)


def score_label(score):
    if score >= 80:
        return "Very active — broad multi-chain history"
    if score >= 50:
        return "Active — solid history on one or more chains"
    if score >= 20:
        return "Light activity — a few footprints"
    if score >= 1:
        return "Minimal activity — almost no history"
    return "No on-chain activity found"


# ---------------------------------------------------------------- project checks

def evaluate_projects(projects, chain_stats, analysis, solana_stats):
    """Evaluate each task. Status is one of: done / todo / unknown / manual."""
    by_chain = {s["key"]: s for s in chain_stats}
    contracts_seen = set()
    contracts_by_chain = {}
    for stats in chain_stats:
        seen = contracts_by_chain.setdefault(stats["key"], set())
        for tx in stats.get("txs", []):
            to = (tx.get("to") or "").lower()
            # v0.1.12: a reverted tx to a contract is not a successful
            # interaction with it (see _tx_failed).
            if to and not _tx_failed(tx):
                contracts_seen.add(to)
                seen.add(to)
    labels_seen = set(analysis["labels"])
    results = []
    for project in projects:
        task_results = []
        for task in project.get("tasks", []):
            check = task.get("check", {})
            ctype = check.get("type", "manual")
            status, evidence = "todo", ""
            if ctype == "manual":
                status, evidence = "manual", "verify manually (off-chain)"
            elif ctype == "chain_activity":
                st = by_chain.get(check.get("chain", ""))
                if st is None or not st["available"]:
                    status, evidence = "unknown", "chain data unavailable"
                else:
                    need = int(check.get("min_tx", 1))
                    # Outgoing nonce from RPC, rescued by sampled outbound
                    # txs when the nonce call failed or returned 0.
                    n = max(st["tx_count"], st.get("outgoing_sampled", 0))
                    if n >= need:
                        status = "done"
                        evidence = f"{n} txs on {st['name']}"
                    elif not st.get("tx_count_available", True) and not (
                            st.get("history_available") and st.get("sampled_txs", 0) == 0):
                        # BUG fixed in v0.1.11: the chain can be
                        # "available" via its balance alone while the
                        # nonce call failed. The checklist then
                        # reported TODO "only 0 txs" as fact (verified
                        # 2026-12-12 with a mocked balance-only chain)
                        # even though the true count was unknown and
                        # older outgoing txs could sit beyond the
                        # sample. Below-need is only proven when the
                        # nonce answered, or the explorer answered
                        # with a genuinely empty history.
                        status = "unknown"
                        evidence = (f"tx count unknown on {st['name']} "
                                    f"(sampled {st.get('outgoing_sampled', 0)} outgoing, need {need})")
                    else:
                        evidence = f"only {n} txs on {st['name']} (need {need})"
            elif ctype == "contract":
                addrs = {a.lower() for a in check.get("addresses", [])}
                chain = check.get("chain")
                # A chain-scoped check must only match interactions on that
                # chain: the same contract (e.g. OpenSea Seaport) is deployed
                # at the same address on many chains, so matching against the
                # global set would wrongly credit e.g. a Base interaction
                # towards the Ethereum check.
                if chain:
                    hit = contracts_by_chain.get(chain, set()) & addrs
                else:
                    hit = contracts_seen & addrs
                no_history = not any(s.get("history_available") for s in chain_stats)
                if chain and not by_chain.get(chain, {}).get("history_available"):
                    status, evidence = "unknown", f"no tx history for {chain}"
                elif not chain and no_history:
                    status, evidence = "unknown", "no tx history available on any chain"
                elif hit:
                    status = "done"
                    evidence = f"interacted with {', '.join(sorted(hit)[:2])}"
                else:
                    evidence = "no matching contract interaction in sampled txs"
            elif ctype == "bridge":
                if not any(s.get("history_available") for s in chain_stats):
                    status, evidence = "unknown", "no tx history available on any chain"
                elif analysis["bridges"]:
                    status = "done"
                    evidence = ", ".join(f"{k} x{v}" for k, v in list(analysis["bridges"].items())[:3])
                else:
                    evidence = "no bridge interaction in sampled txs"
            elif ctype == "dex":
                if not any(s.get("history_available") for s in chain_stats):
                    status, evidence = "unknown", "no tx history available on any chain"
                elif analysis["dex"]:
                    status = "done"
                    evidence = ", ".join(f"{k} x{v}" for k, v in list(analysis["dex"].items())[:3])
                else:
                    evidence = "no DEX router interaction in sampled txs"
            elif ctype == "solana_activity":
                if not solana_stats or not solana_stats.get("available"):
                    status, evidence = "unknown", "Solana data unavailable"
                else:
                    need = int(check.get("min_tx", 1))
                    n = solana_stats.get("signature_count_sampled", 0)
                    if n >= need:
                        status = "done"
                        evidence = f"{n}+ signatures sampled"
                    else:
                        evidence = f"only {n} signatures sampled (need {need})"
            elif ctype == "solana_program":
                pids = set(solana_stats.get("programs", {})) if solana_stats else set()
                want = check.get("program_id", "")
                if not solana_stats or not solana_stats.get("available"):
                    status, evidence = "unknown", "Solana data unavailable"
                elif want in pids:
                    status = "done"
                    evidence = f"used program {want[:12]}..."
                else:
                    evidence = "program not seen in recent sampled txs"
            task_results.append(
                {"id": task.get("id", ""), "description": task.get("description", ""),
                 "status": status, "evidence": evidence}
            )
        done = sum(1 for t in task_results if t["status"] == "done")
        results.append({"project": project, "tasks": task_results,
                        "done": done, "total": len(task_results)})
    return results


# ---------------------------------------------------------------- output

def print_report(address, solana_address, chain_stats, analysis, solana_stats,
                 project_results, score):
    bar = "=" * 64
    print(bar)
    print(" AIRDROP POTENTIAL TRACKER  (read-only — no keys, no connect)")
    print(bar)
    print(f"Wallet (EVM): {address}")
    if solana_address:
        print(f"Wallet (Solana): {solana_address}")
    print()
    print("--- EVM ACTIVITY ---")
    for s in chain_stats:
        if not s["available"]:
            print(f"{s['name']:<12} unavailable (RPC unreachable)")
            continue
        first = fmt_date(s["first_tx"])
        last = fmt_date(s["last_tx"])
        # BUG fixed in v0.1.8: a figure the RPC did not return is
        # unknown, not zero — it prints as "?" with a caveat instead
        # of "0" (see fetch_chain_stats). The "(received only)" label
        # also needs a KNOWN zero nonce: with a failed nonce call the
        # 0 is unknown, so the label must not fire.
        txs_str = f"{s['tx_count']:>7}" if s.get("tx_count_available", True) else "?".rjust(7)
        bal_str = fmt_amount(s["balance"]) if s.get("balance_available", True) else "?"
        unknowns = []
        if not s.get("tx_count_available", True):
            unknowns.append("tx count unknown")
        if not s.get("balance_available", True):
            unknowns.append("balance unknown")
        if s["history_available"]:
            hist = f", sampled {s['sampled_txs']} txs"
            if (s["sampled_txs"] > 0 and s.get("tx_count_available", True)
                    and s["tx_count"] == 0
                    and s.get("outgoing_sampled", 0) == 0):
                # Nonce is 0 but the sample holds received txs: the
                # wallet only ever received funds on this chain, it
                # never sent anything. With an empty sample the wallet
                # received nothing either, so no label at all.
                hist += " (received only)"
            if not s.get("rpc_available", True):
                # Explorer rescued the chain after the RPC failed: the
                # 0 tx count / 0 balance above are unknown, not zero.
                hist += "; RPC unreachable, tx count/balance unknown"
            elif unknowns:
                hist += "; " + ", ".join(unknowns)
        else:
            hist = ", history unavailable"
            if unknowns:
                hist += " (" + ", ".join(unknowns) + ")"
        print(f"{s['name']:<12} {txs_str} txs | {bal_str} {s['symbol']} | "
              f"first {first} | last {last}{hist}")
    used = [s["name"] for s in chain_stats
            if s["available"] and (s["tx_count"] > 0 or s.get("outgoing_sampled", 0) > 0)]
    print(f"Chains used: {len(used)}" + (f" ({', '.join(used)})" if used else ""))
    print(f"Distinct contracts interacted with (sampled): {analysis['distinct_counterparties']}")
    print(f"Active days (sampled): {analysis['active_days']}")
    print()
    print("--- KNOWN PROTOCOLS (from sampled txs) ---")
    if analysis["labels"]:
        for label, info in list(analysis["labels"].items())[:15]:
            print(f"  {label} [{info['category']}] x{info['count']}")
    else:
        print("  none found in sampled txs")
    print()
    print("--- BRIDGES ---")
    if analysis["bridges"]:
        for label, n in analysis["bridges"].items():
            print(f"  {label} x{n}")
    else:
        print("  no bridge interaction found in sampled txs")
    if solana_stats is not None:
        print()
        print("--- SOLANA ---")
        if not solana_stats.get("available"):
            print("  unavailable (RPC unreachable)")
        else:
            # BUG fixed in v0.1.9: a failed getBalance call is unknown,
            # not 0 — it prints as "?" (see fetch_solana_stats).
            bal_str = fmt_amount(solana_stats['balance_sol']) if solana_stats.get('balance_available', True) else "?"
            print(f"  Balance: {bal_str} SOL")
            print(f"  Signatures sampled: {solana_stats['signature_count_sampled']}")
            # First/last are the oldest/newest of the sampled signatures,
            # not the wallet's first-ever transaction.
            print(f"  First (sampled): {fmt_date(solana_stats['first_tx'])} | Last (sampled): {fmt_date(solana_stats['last_tx'])}")
            if solana_stats.get("programs"):
                print("  Programs seen: " + ", ".join(
                    f"{p[:16]}... x{n}" for p, n in list(solana_stats["programs"].items())[:8]))
    print()
    print("--- AIRDROP CHECKLIST ---")
    for entry in project_results:
        p = entry["project"]
        print(f"\n{p['name']} [{p.get('status', '?')}] — {entry['done']}/{entry['total']} tasks done")
        if p.get("links", {}).get("website"):
            print(f"  {p['links']['website']}")
        for t in entry["tasks"]:
            mark = {"done": "[x] DONE", "todo": "[ ] TODO",
                    "unknown": "[?] UNKNOWN", "manual": "[~] MANUAL"}[t["status"]]
            print(f"  {mark} {t['description']} ({t['evidence']})")
    print()
    print(f"ACTIVITY SCORE: {score}/100 — {score_label(score)}")
    print()
    print(DISCLAIMER)
    print(bar)


def build_json(address, solana_address, chain_stats, analysis, solana_stats,
               project_results, score):
    chains = []
    for s in chain_stats:
        chains.append({k: v for k, v in s.items() if k != "txs"})
    return {
        "tool": "airdrop-potential-tracker",
        "version": VERSION,
        "wallet_evm": address,
        "wallet_solana": solana_address,
        "score": score,
        "score_label": score_label(score),
        "chains": chains,
        "analysis": analysis,
        "solana": solana_stats,
        "projects": [
            {"name": e["project"]["name"], "status": e["project"].get("status"),
             "done": e["done"], "total": e["total"], "tasks": e["tasks"]}
            for e in project_results
        ],
        "disclaimer": DISCLAIMER,
    }


# ---------------------------------------------------------------- main

def main():
    parser = argparse.ArgumentParser(
        description="Read-only airdrop potential tracker: checks a wallet's "
                    "on-chain activity against a curated list of potential "
                    "airdrop projects. Never asks for keys or seed phrases.")
    parser.add_argument("--address", required=True,
                        help="EVM wallet address to check (0x...)")
    parser.add_argument("--solana", default=None,
                        help="Optional Solana wallet address to check")
    parser.add_argument("--chains", default=None,
                        help="Comma-separated chain keys to check "
                             "(default: all chains in config.json)")
    parser.add_argument("--max-txs", type=int, default=500,
                        help="Max sampled transactions per chain (default 500)")
    parser.add_argument("--json", action="store_true",
                        help="Print machine-readable JSON instead of a report")
    parser.add_argument("--config", default=os.path.join(SCRIPT_DIR, "config.json"))
    parser.add_argument("--projects", default=os.path.join(SCRIPT_DIR, "projects.json"))
    parser.add_argument("--contracts", default=os.path.join(SCRIPT_DIR, "known_contracts.json"))
    args = parser.parse_args()

    address = args.address.strip()
    if not EVM_RE.match(address):
        print(f"Error: '{address}' is not a valid EVM address (0x + 40 hex chars).")
        sys.exit(2)
    address = address.lower()

    solana_address = (args.solana or "").strip() or None
    if solana_address and not B58_RE.match(solana_address):
        print(f"Error: '{solana_address}' does not look like a Solana address.")
        sys.exit(2)

    config = load_json_file(args.config, {}) or {}
    chains_cfg = config.get("chains", {})
    if args.chains:
        wanted = [c.strip() for c in args.chains.split(",") if c.strip()]
        chains_cfg = {k: v for k, v in chains_cfg.items() if k in wanted}
    if not chains_cfg:
        print("Error: no chains configured (check config.json / --chains).")
        sys.exit(2)

    projects_data = load_json_file(args.projects, {}) or {}
    projects = projects_data.get("projects", [])
    contracts = load_json_file(args.contracts, {}) or {}

    env = load_env_file(os.path.join(SCRIPT_DIR, ".env"))
    etherscan_key = env.get("ETHERSCAN_API_KEY") or os.environ.get("ETHERSCAN_API_KEY")

    print(f"Checking {address} ...", file=sys.stderr)
    chain_stats = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {
            pool.submit(fetch_chain_stats, key, chain, address, args.max_txs, etherscan_key): key
            for key, chain in chains_cfg.items()
        }
        for fut in as_completed(futures):
            chain_stats.append(fut.result())
    chain_stats.sort(key=lambda s: -s["tx_count"])

    analysis = analyze_txs(chain_stats, contracts, address)
    solana_stats = fetch_solana_stats(solana_address) if solana_address else None
    score = compute_score(chain_stats, analysis, solana_stats)
    project_results = evaluate_projects(projects, chain_stats, analysis, solana_stats)

    if args.json:
        print(json.dumps(build_json(address, solana_address, chain_stats, analysis,
                                    solana_stats, project_results, score), indent=2))
    else:
        print_report(address, solana_address, chain_stats, analysis, solana_stats,
                     project_results, score)


if __name__ == "__main__":
    main()
