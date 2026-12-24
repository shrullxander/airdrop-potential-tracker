# Airdrop Potential Tracker

A read-only command-line tool that checks a wallet's on-chain activity
(EVM + Solana) against a curated list of potential-airdrop projects and
prints a done / not-done checklist plus a simple activity score.

> **Disclaimer:** This is a heuristic guide, **not a guarantee of any
> airdrop**. Airdrop criteria are set by each project, change without
> notice, and are often undisclosed. On-chain activity is only one
> possible factor. Never pay anyone who promises you an airdrop, and
> **never share your private key or seed phrase with anyone**.

## What it checks

- **Per-chain activity** — transaction count, balance, first/last
  transaction date (via public JSON-RPC endpoints, no key needed).
- **Chains used** — Ethereum, Base, Arbitrum, Optimism, Linea, Scroll,
  zkSync, Polygon, BNB Chain, Zora, Soneium, Unichain, Ink,
  Berachain, Story, Monad Testnet, MegaETH Testnet, RISE Testnet, RISE,
  Robinhood Chain.
- **Bridge usage** — interactions with known bridge contracts.
- **Protocols** — interactions with known DEX routers, marketplaces
  (Uniswap, 1inch, PancakeSwap, OpenSea Seaport, ...).
- **Solana** — balance, recent signatures and program interactions
  (Jupiter, Raydium, Orca, ...) via the public Solana RPC.
- **Checklist** — each project in `projects.json` has tasks; the tool
  marks them `DONE`, `TODO`, `UNKNOWN` (data unavailable) or `MANUAL`
  (off-chain, verify yourself).

## Safety

This tool is **read-only**. It only queries public data. It never asks
for a private key, seed phrase, or wallet connection, and it cannot move
funds. Your address is only ever sent to public RPCs / explorers as a
query parameter, exactly as a block explorer would.

## Install

```bash
git clone https://github.com/shrullxander/airdrop-potential-tracker.git
cd airdrop-potential-tracker
pip install -r requirements.txt
```

Python 3.10+ and the `requests` library are the only requirements.

## Usage

```bash
# Check an EVM wallet
python3 airdrop_tracker.py --address 0xYourWalletAddress

# Also check a Solana wallet
python3 airdrop_tracker.py --address 0x... --solana YourSolanaAddress

# Only check some chains
python3 airdrop_tracker.py --address 0x... --chains ethereum,base,arbitrum

# Sample more transactions per chain (default 500)
python3 airdrop_tracker.py --address 0x... --max-txs 1000

# Machine-readable output
python3 airdrop_tracker.py --address 0x... --json
```

Example:

```
$ python3 airdrop_tracker.py --address 0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045
...
Ethereum    12345 txs | 234.5678 ETH | first 2015-08-07 | last 2026-11-30, sampled 500 txs
Base          321 txs | 1.2345 ETH | first 2024-01-12 | last 2026-10-02, sampled 321 txs
Chains used: 4
...
ACTIVITY SCORE: 87/100 — Very active — broad multi-chain history
```

## How the data is fetched

- **Balances / tx counts:** public JSON-RPC endpoints listed in
  `config.json` (PublicNode, dRPC, official chain RPCs). Several
  fallbacks are configured per chain.
- **Transaction history:** keyless Blockscout-compatible APIs
  (`eth.blockscout.com`, `optimism.blockscout.com`, ...). Some
  Blockscout instances sit behind bot protection and may be unreachable
  from some networks — in that case the chain still shows its balance
  and tx count, but history-based checks report `UNKNOWN`.
- **Optional Etherscan key:** for full history on every chain, copy
  `.env.example` to `.env` and add a free key from
  https://etherscan.io/apis. The tool then falls back to the Etherscan
  V2 API (`chainid` per chain) when Blockscout has no data.

## Customising

- `projects.json` — the curated project list. Edit it to add, remove or
  update projects. Only use **official** links. `last_updated` records
  when the list was last curated.
- `known_contracts.json` — labelled contract addresses used for bridge /
  DEX / marketplace detection. Only high-confidence, well-known
  addresses are included; extend it with addresses you have verified.
- `config.json` — chains, RPC endpoints and explorer URLs.

## Activity score

A 0–100 heuristic: up to 30 for chains used, 25 for total transactions,
15 for wallet age, 15 for distinct protocols, 10 for bridge use, 5 for
Solana activity. The weights are arbitrary and documented in the code —
a high score means an active wallet, nothing more.

## Known limits

- Transaction history is sampled (default 500 txs per chain, most
  recent first). Very active wallets are under-sampled; protocol and
  bridge detection only sees the sample.
- Activity metrics count only transactions the wallet **sent**. A chain
  where the wallet only ever received funds shows `sampled N txs
  (received only)` — receiving is not activity and does not count
  toward the score or the checklist.
- The score depends on which explorers answer on a given run, so the
  same wallet can score a few points differently between runs (e.g.
  vitalik.eth scored 76 one run and 85 the next, as more explorers
  answered). Treat the score as a rough gauge, not a precise ranking.
- Some explorer endpoints are unreachable from some networks (bot
  protection). History-based checks then report `UNKNOWN`; balances and
  tx counts still work. Specifically, as verified 2026-12-02:
  Base, Arbitrum and Polygon Blockscout return Cloudflare 403s, and
  the BNB Chain Blockscout instance is dead (404) — BNB history now
  only works with an Etherscan key. Robinhood Chain's Blockscout also
  returns a Cloudflare 403, and its single public RPC rate-limits
  bursts (HTTP 429), so the chain often reports unavailable or history
  UNKNOWN from this network; `rpc_call` retries transient 429/5xx
  responses, which recovers most of those cases. Keyless alternatives were tested
  and do not help: Etherscan V2 requires a key on every chain
  (Base/Optimism free tier is not supported at all), the old
  basescan/arbiscan/bscscan/polygonscan V1 endpoints are deprecated
  and redirect to keyed V2, and Routescan only supports Ethereum
  (chain 1). A free Etherscan key (see above) remains the only path
  to full history on the blocked chains.
- Testnet chains (and RISE mainnet) have no explorer configured, so only
  their tx count (from RPC) is checked.
- Solana program detection inspects only the 15 most recent sampled
  transactions, and the Solana "first" date is the oldest of the
  sampled signatures, not the wallet's first-ever transaction.
- The project list goes stale fast — check `last_updated` in
  `projects.json` and verify a project's current status on its official
  site before acting. Abstract was removed from the list on 2026-12-02:
  the chain is winding down and stops producing blocks on 2026-12-15.
  On 2026-12-03 Monad, Linea, MegaETH, MetaMask, Story and Kamino were
  removed (tokens launched / airdrops concluded, no live program) and
  RISE Chain was added; OpenSea moved to speculative (SEA TGE postponed,
  last rewards wave ended 30 Mar 2026). See the note in `projects.json`.
  On 2026-12-04 RISE Chain mainnet (live since May 2026, chain 4153;
  RISEx Season 1 Ignite points live) replaced the testnet-only entry and
  its status moved to points-program; Ink moved to points-program (Ink
  Points live since Apr 2026, INK confirmed, TGE date unannounced);
  Zora moved to active (ZORA launched Apr 2025, retroactive claim open,
  creator fee rewards ongoing); Soneium announced a planned
  SONEIUM token on 26 Oct 2026 (TGE TBD, no airdrop confirmed); Jupiter's
  Jupuary 2026 was postponed indefinitely and ASR (50M JUP/quarter) is the
  live reward; Berachain deprecated BGT in May 2026 (WBERA is now the PoL
  emission token) and HONEY is now Bera USD, with no second airdrop
  announced. Added Variational (confirmed 32% VAR genesis airdrop, TGE
  Q4 2026) and Polymarket (rumored — executives promised a token/airdrop,
  nothing announced). Also fixed: an explorer that answers with an empty
  transaction list now counts as history available, so a wallet with
  genuinely no transactions reports TODO instead of UNKNOWN on
  contract/bridge/DEX checks. On 2026-12-05 the Zora retroactive-claim
  deadline was corrected — Zora's official FAQ says there is NO claim
  deadline (unclaimed tokens stay in the claim contract indefinitely);
  2026-12-31 is the next investor/team token unlock, not a claim
  deadline. Variational registration opened 1 Dec 2026 (closes 27 Feb
  2027). Added Arcus (Season 1 points live on Robinhood Chain, 250,000
  pts/week, ends by end of H1 2027) and Robinhood Chain (4663) to
  config.json. Noted Jupiter's Q3 2026 ASR claim window (until 12 Jan
  2027) and RISE Ignite's weekly points (200,000/week, ends by Q2 2027).
  Also fixed: JSON-RPC calls now retry transient HTTP 429 / 5xx
  responses with a short backoff, so a rate-limited public RPC no longer
  reports a wrong 0 transaction count / 0 balance (verified live on the
  Robinhood Chain public RPC: vitalik.eth reads 14 txs there). On
  2026-12-06 the project list was refreshed (Variational's two-wave
  distribution and still-unannounced initial cutoff, Ink still dateless
  at ~8% by 31 Dec 2026, Polymarket 2% by 31 Dec 2026 / 9% by 30 Jun
  2027, OpenSea still dateless) and the Abstract chain was removed from
  `config.json` — it stops producing blocks on 2026-12-15, so it is no
  longer checked at all. Also fixed: a chain whose explorer answers
  with an empty transaction list no longer prints "(received only)" —
  with zero sampled txs the wallet received nothing, so the label only
  applies when the sample actually holds received txs. On 2026-12-07
  the project list was refreshed (Variational registration still open
  with TGE still targeted late 2026 and the initial cutoff still
  unannounced, Ink still dateless at ~9% by 31 Dec 2026, Polymarket
  still nothing announced, OpenSea still dateless, Soneium 2026 TGE
  now priced ~2%, RISE Ignite week 19 paid 1 Dec 2026). Also fixed:
  first/last transaction dates — and the wallet-age score they feed —
  are now computed from transactions the wallet sent only; an
  inbound-only chain (e.g. vitalik.eth on zkSync Era: 500 sampled
  txs, none sent) no longer reports first/last dates, so receiving
  funds no longer counts as activity, matching the documented rule.
  On 2026-12-09 the project list was refreshed (Variational
  registration still open with TGE still targeted late 2026 and the
  initial cutoff still unannounced as of 8 Dec; Ink still dateless,
  markets ~4% by 31 Dec 2026; Polymarket still nothing announced;
  OpenSea still dateless, markets now ~1% by 31 Dec 2026 (was 5%);
  Soneium 2026 TGE still priced ~2%; RISE Ignite week 20 paid 8 Dec
  2026 — 200,000 points to 5,686 accounts — week 21 runs 7–13 Dec
  and pays Tue 15 Dec). No new project was added — no new candidate
  with a verifiable on-chain check met the bar (FLOP excluded per
  standing rule). Also fixed: the activity score's tx-count bucket
  now uses the same rescued figure as the checklist (max of the RPC
  nonce and the sampled outbound txs), so a chain whose RPC is down
  no longer scores 0 txs while its checklist shows DONE (verified
  with a mocked rescued chain: 25 → 50). vitalik.eth re-verified at
  80/100 (v0.1.7) — down 1 from 81 on sampled-counterparty variance
  (54 distinct counterparties in the 500-tx Ethereum sample, was
  55+); no chain's RPC failed on this run, so the fix itself did not
  move the score. Re-checked later the same day (retry run):
  Variational still open, TGE still targeted Q4 2026, cutoff still
  unannounced; Ink still dateless, markets now ~9% by 31 Dec 2026
  (was ~4%); Polymarket still nothing announced; OpenSea still
  dateless, markets ~1% by 31 Dec 2026; Soneium still no TGE date,
  markets ~2% by 31 Dec 2026; RISE week 21 runs 7–13 Dec and pays
  Tue 15 Dec; Arcus Season 1 live plus a Real World Rewards
  competition 7–21 Dec 2026 ($20,000 USDG + 20,000 pts, RWA perps).
  Also fixed (v0.1.8): when only one of the two RPC calls for a
  chain failed, the failed figure was reported as 0 — a wallet
  holding funds showed "0.0000 ETH" (verified with a mocked
  eth_getBalance failure); the tx count and balance are now tracked
  separately and an unavailable figure prints as "?" with a caveat,
  and "(received only)" now requires a known-zero nonce. vitalik.eth
  re-verified at 80/100 (v0.1.8) — unchanged from the morning run. On
  2026-12-10 the project list was refreshed (Variational registration
  still open with TGE still targeted Q4 2026 — founder says TGE within
  December — and the initial cutoff still unannounced as of 9 Dec; Ink
  still dateless, markets ~13% by 31 Dec 2026 (was ~9%); Polymarket
  still nothing announced, predict.fun 2% by 31 Dec 2026 / 9% by 30 Jun
  2027 (live read 10 Dec 00:43 UTC); OpenSea still dateless, markets
  ~1% by 31 Dec 2026; Soneium 2026 TGE now priced ~1–2%; RISE Ignite
  week 21 runs 7–13 Dec and pays Tue 15 Dec 14:00 UTC; Arcus Real
  World Rewards competition 7–21 Dec in progress). No new project was
  added — no new candidate with a verifiable on-chain check met the bar
  (FLOP excluded per standing rule). Also fixed (v0.1.9): the Solana
  balance had the same failure mode as the v0.1.8 EVM fix — when
  getBalance failed but getSignaturesForAddress answered, the balance
  printed as "0.0000 SOL" as fact (verified with a mocked getBalance
  failure); it is now tracked separately (balance_available) and prints
  as "?" when the RPC did not answer, while a genuine 0-lamport wallet
  still reports 0. vitalik.eth re-verified at 80/100 (v0.1.9). On
  2026-12-11 the project list was refreshed (Variational registration
  still open with TGE still targeted Q4 2026 and the initial cutoff still
  unannounced as of 10 Dec; Ink still dateless, markets ~8-9% by 31 Dec
  2026 (was ~13%); Polymarket still nothing announced, predict.fun 2% by
  31 Dec 2026 / 11% by 30 Jun 2027 (live read 11 Dec 00:39 UTC);
  Polymarket US launched 2 Dec 2025; OpenSea still dateless, markets ~1%
  by 31 Dec 2026, 7% by 31 Mar 2027, 22% by 30 Jun 2027 (Cleus 9 Dec);
  Soneium 2026 TGE now priced ~1% (was ~1-2%); RISE Ignite week 21 runs
  7-13 Dec and pays Tue 15 Dec; Arcus Real World Rewards competition 7-21
  Dec in progress, winners named by Wed 23 Dec, prizes paid 30 Dec;
  Jupiter Santa's Rally trading competition 10-23 Dec 2026, up to $50K
  pool). No new project was added — Lighter's Robinhood Chain points
  (11M LIT pool) are off-chain weekly drops with no verifiable on-chain
  participation check and LIT already trades since Dec 2025, and Extended
  XTEN is a claim for existing Xpoints holders, not farmable (FLOP
  excluded per standing rule). Also fixed (v0.1.10): a malformed
  (non-object) JSON body from any RPC or explorer crashed the whole run
  with an uncaught AttributeError — the response is now validated as an
  object and treated as a failed call, malformed txlist rows are dropped
  instead of crashing the analysis, and malformed Solana signature
  entries are skipped; verified with mocked array-body responses (4/4
  probes pass). vitalik.eth re-verified at 80/100 (v0.1.10) — unchanged
  from v0.1.9.
  On 2026-12-12 the project list was refreshed (12 projects, no
  adds/removes): Polymarket still nothing announced, predict.fun 2% by
  31 Dec 2026 / 12% by 30 Jun 2027 (live read 12 Dec 01:13 UTC, was
  11%); OpenSea still dateless, markets <1% by 31 Dec 2026, 7% by
  31 Mar 2027, 21% by 30 Jun 2027, 33% by 31 Dec 2027 (Cleus 11 Dec);
  Ink still no TGE date found (~8-9% by 31 Dec 2026 as of 10 Dec;
  cPen's unrelated BSC INK Phase 2 date, 11 Dec, has passed); Arcus
  Season 1 week 10 paid 250,000 points on 9 Dec, next drop Wed 16 Dec,
  Real World Rewards to 21 Dec 23:59 UTC with a $100,000 RWA-perp
  taker-volume minimum; Zora Weekly Trader Rewards ($150,000 in ZORA
  to the top 50 weekly, claim within 14 days, official support page);
  Base still no token/airdrop announced (markets <1% by 31 Dec 2026,
  16% by 30 Jun 2027); RISE week 21 runs 7-13 Dec and pays Tue 15 Dec.
  Variational/Jupiter/Soneium/Unichain/Berachain had no verified change
  (FLOP excluded per standing rule). Also fixed (v0.1.11): a chain
  that was "available" via its balance alone while the nonce call
  failed reported its chain-activity checklist task as TODO "only 0
  txs" as fact, even though the true count was unknown (verified with
  a mocked balance-only chain); below-need is now UNKNOWN unless the
  nonce answered or the explorer returned a genuinely empty history,
  while a sampled-outgoing rescue still reports DONE. vitalik.eth
  re-verified at 73/100 (v0.1.11) — down from 80 on explorer variance,
  not the fix: the Ethereum sample stopped at 200 txs (a later
  explorer page failed), so only 15 distinct counterparties and no
  bridge were seen in the sample.
  On 2026-12-13 the project list was refreshed (12 projects, no
  adds/removes) with market odds re-read live from Polymarket's public
  Gamma API (~03:27 UTC): Ink token by 31 Dec 2026 now 1.8% (was
  ~8-9% on 10 Dec; 72.5% by 31 Mar 2027), still no TGE date found;
  Variational token by 31 Dec 2026 priced 75.9%, registration still
  open, initial cutoff still unannounced in sources checked; OpenSea
  SEA 0.7% by 31 Dec 2026, 7% by 31 Mar 2027, 20.5% by 30 Jun 2027,
  34% by 31 Dec 2027, still no new SEA date; Soneium 0.55% by
  31 Dec 2026, 68.5% by 31 Dec 2027; Base <1% by 31 Dec 2026, 16% by
  30 Jun 2027, still nothing announced; RISE 13.5% by 31 Dec 2026,
  Ignite week 21 runs 7-13 Dec and pays Tue 15 Dec. Polymarket's own
  token odds could not be re-read (predict.fun's public API returned
  401), so the 12 Dec read (2% by 31 Dec 2026, 12% by 30 Jun 2027)
  is kept and labelled as such. Arcus next points drop Wed 16 Dec,
  Real World Rewards to 21 Dec; Jupiter Santa's Rally to 23 Dec, Q3
  ASR claims to 12 Jan 2027; Zora/Unichain/Berachain had no verified
  change (official sites reachable, no new announcement found;
  general web search was bot-blocked from this network, so absence
  is not proof; FLOP excluded per standing rule). Also fixed
  (v0.1.12): a reverted transaction counted as a successful
  bridge/DEX/contract interaction — a wallet whose only Seaport or
  bridge txs had failed reported those checklist tasks DONE
  (verified with mocked reverted txlist rows, `isError=1` /
  `txreceipt_status=0`); failed txs still count as activity (nonce,
  active days, counterparties) but no longer satisfy
  bridge/DEX/contract checks, while successful and pre-Byzantium
  (empty receipt status) txs still count. vitalik.eth re-verified
  at 79/100 (v0.1.12) — up from 73 on explorer variance, not the
  fix: the Ethereum sample reached the full 500 txs this run (46
  distinct counterparties), though history was still unavailable on
  most other chains and no bridge appeared in the sample.
  On 2026-12-14 the project list was refreshed (12 projects, no
  adds/removes) with market odds re-read live from Polymarket's public
  Gamma API (~03:26 UTC): Ink token by 31 Dec 2026 now 1.6% (was
  1.8% on 13 Dec; 72.5% by 31 Mar 2027), still no TGE date found;
  Variational token by 31 Dec 2026 now 63.6% (was 75.9%), registration
  still open, initial cutoff still unannounced in sources checked;
  OpenSea SEA 0.55% by 31 Dec 2026 (was 0.7%), 7% by 31 Mar 2027, 21%
  by 30 Jun 2027 (was 20.5%), 34% by 31 Dec 2027, still no new SEA
  date; Soneium 0.55% by 31 Dec 2026, 68.5% by 31 Dec 2027 (both
  unchanged); Base 0.15% by 31 Dec 2026 (was 0.05%), 16% by 30 Jun
  2027, still nothing announced; RISE 13.5% by 31 Dec 2026
  (unchanged), Ignite week 21 ran 7-13 Dec and pays Tue 15 Dec.
  Polymarket's own token odds could not be re-read (predict.fun's
  public API returned 401 again), so the 12 Dec read (2% by 31 Dec
  2026, 12% by 30 Jun 2027) is kept and labelled as such. Arcus next
  points drop Wed 16 Dec, Real World Rewards to 21 Dec; Jupiter
  Santa's Rally to 23 Dec, Q3 ASR claims to 12 Jan 2027;
  Zora/Unichain/Berachain had no verified change (official sites
  reachable except Berachain, which returned 429; no new announcement
  found in sources checked, so absence is not proof; FLOP excluded
  per standing rule). Also fixed (v0.1.13): the Solana counterpart of
  the v0.1.12 reverted-tx fix — a failed Solana transaction
  (`meta.err` set) still credited its programs, so a wallet whose
  only Jupiter transaction had failed reported the Jupiter task DONE
  (verified with a mocked `meta.err` transaction); failed Solana txs
  now credit no programs, while successful (including inner
  instructions) and meta-less txs still count. vitalik.eth
  re-verified at 79/100 (v0.1.13) — unchanged from v0.1.12: the
  Ethereum sample reached the full 500 txs (46 distinct
  counterparties), history was unavailable on most other chains, and
  no bridge appeared in the sample; the Solana fix does not affect
  this EVM-only run.

  On 2026-12-15 the project list was refreshed (12 projects, no
  adds/removes) with market odds re-read live from Polymarket's public
  Gamma API (~03:25 UTC): Ink token by 31 Dec 2026 now 2.55% (was
  1.6% on 14 Dec; 72.5% by 31 Mar 2027), still no TGE date found;
  Variational token by 31 Dec 2026 now 67.55% (was 63.6%),
  registration still open, initial cutoff still unannounced in sources
  checked, week 52 paid 150,000 points to 28,243 accounts with the
  next drop 18 Dec; OpenSea SEA 0.65% by 31 Dec 2026 (was 0.55%), 7%
  by 31 Mar 2027, 18.5% by 30 Jun 2027 (was 21%), 33.5% by 31 Dec
  2027 (was 34%), still no new SEA date; Soneium 0.55% by 31 Dec
  2026, 68.5% by 31 Dec 2027 (both unchanged); Base 0.5% by 31 Dec
  2026 (was 0.15%), 15.5% by 30 Jun 2027 (was 16%), still nothing
  announced; RISE 7.15% by 31 Dec 2026 (was 13.5%), Ignite week 21
  ran 7-13 Dec and pays Tue 15 Dec 14:00 UTC. Polymarket's own token
  is still unannounced (help centre unchanged 14 Dec per a secondary
  check); predict.fun odds via a secondary live read 15 Dec 00:06 UTC
  are now 1% by 31 Dec 2026 and 11% by 30 Jun 2027 (was 2% / 12% on
  12 Dec). The Ink task was corrected: Nado points ended 13 Nov 2026,
  so the live Ink Points avenues are Kraken Pro and Tydro. Arcus next
  points drop Wed 16 Dec, Real World Rewards to 21 Dec; Jupiter
  Santa's Rally to 23 Dec, Q3 ASR claims to 12 Jan 2027;
  Zora/Unichain/Berachain had no verified change in sources checked
  (absence is not proof; FLOP excluded per standing rule). Also fixed
  (v0.1.14): a self-transfer (from == to == the wallet) was skipped
  as if it were an inbound transfer, so its active day was lost even
  though the wallet sent it (verified with a mocked self-transfer:
  active_days 0); self-transfers now count as activity, without
  counting the wallet as its own counterparty or protocol, while
  genuinely inbound transfers still count for nothing. vitalik.eth
  re-verified at 78/100 (v0.1.14) — down 1 from 79 on sampled
  variance, not the fix: the Ethereum sample reached the full 500 txs
  but held 44 distinct counterparties (was 46), history was
  unavailable on most other chains, and no bridge appeared in the
  sample.
  On 2026-12-19 the project list was refreshed (12 projects, no
  adds/removes): Ink had a material change — the Ink Foundation's
  16 Dec 2026 token preview plans the INK TGE for Q1 2027 (no exact
  date; previously no TGE date at all), with a 1B fixed supply and an
  initial allocation of 50% ecosystem / 37% network / 10% team / 3%
  public sale (allocations and timing subject to change,
  points-to-INK conversion unannounced). Variational registration is
  still open with the TGE still targeted Q4 2026 and no exact date or
  initial cutoff found in sources checked 19 Dec; week 53 paid
  150,000 points to 25,316 accounts, and markets now price a token
  by 31 Dec 2026 at ~42% (Cleus live read 19 Dec 02:14 UTC, was
  67.55% on 15 Dec). Arcus Season 1 is live with the next points drop
  Wed 23 Dec and Real World Rewards to 21 Dec; RISE Ignite week 21
  paid 15 Dec with the next drop Tue 22 Dec; Jupiter Santa's Rally
  runs to 23 Dec with Q3 ASR claims to 12 Jan 2027. OpenSea still has
  no new SEA date (checked 15 Dec), Polymarket still has nothing
  announced (help centre unchanged 15 Dec), Soneium still has no TGE
  date (checked 13 Dec), Base still has nothing announced (checked
  15 Dec), and Zora/Unichain/Berachain had no verified change in
  sources checked 19 Dec (absence is not proof; FLOP excluded per
  standing rule). Prediction-market odds for projects other than
  Variational were not re-read on 19 Dec and keep their 15 Dec
  labels. Also fixed (v0.1.15): a malformed (non-object) Solana
  signature entry crashed the run with an uncaught AttributeError in
  the first/last-timestamp scan, before the v0.1.10 skip in the
  program-inspection loop could run (verified with a mocked string
  entry); only object entries with a numeric `blockTime` now feed
  first/last, while normal entries are unchanged. vitalik.eth
  re-verified at 72/100 (v0.1.15) — down from 78 on explorer
  variance, not the fix: Ethereum history was unavailable this run
  (0 sampled txs, was the full 500), leaving 13 distinct
  counterparties and no bridge in the sample; the Solana fix does
  not affect this EVM-only run.

  On 2026-12-23 the project list was refreshed (12 projects, no
  adds/removes) with market odds re-read live from Polymarket's public
  Gamma API (~03:24 UTC): Variational token by 31 Dec 2026 now 29.25%
  (was ~42% on 19 Dec), registration still open to 27 Feb 2027 with
  still no TGE date or initial cutoff found (checked 21 Dec); Ink
  0.15% by 31 Dec 2026 and 72.5% by 31 Mar 2027, TGE still planned
  Q1 2027 with no exact date; OpenSea SEA 0.15% by 31 Dec 2026 (was
  0.65%), 6% by 31 Mar 2027, 19% by 30 Jun 2027, 28% by 31 Dec 2027,
  still no new date (checked 20 Dec); Soneium 1.4% by 31 Dec 2026
  (was 0.55%), 63% by 31 Dec 2027 (was 68.5%), still no TGE date;
  Base 0.15% by 31 Dec 2026 (was 0.5%), 12% by 30 Jun 2027 (was
  15.5%), 31% by 31 Dec 2027, still nothing announced (checked
  15 Dec); RISE 2% by 31 Dec 2026 (was 7.15%), 48.5% by 31 Mar 2027,
  Ignite live (checked 22 Dec) with the next drop Tue 29 Dec. Arcus
  Season 1 is live with a points drop Wed 23 Dec; Real World Rewards
  ended 21 Dec, winners due 23 Dec, prizes paid 30 Dec. Jupiter
  Santa's Rally ends 23 Dec, Q3 ASR claims to 12 Jan 2027.
  Polymarket still has nothing announced (checked 21 Dec);
  predict.fun's public API returned 401, so its 15 Dec odds (1% by
  31 Dec 2026, 11% by 30 Jun 2027) are kept and labelled as such.
  Zora/Unichain/Berachain had no verified change in sources checked
  23 Dec (absence is not proof; FLOP excluded per standing rule).
  Also fixed (v0.1.16): a malformed explorer timestamp crashed the
  whole run — an integer `timeStamp` raised AttributeError in the
  active-days scan and an out-of-range value raised OSError in
  `fromtimestamp` (verified with mocked txlist rows); timestamps are
  now validated (digit strings and numbers accepted, bools/garbage/
  out-of-range ignored) in the chain-stats, first-tx, active-days,
  Solana and date-formatting paths, with offline regression tests in
  `test_airdrop_tracker.py` (6 tests). vitalik.eth re-verified at 55/100 (v0.1.16) — down from 72 on
  explorer variance, not the fix: history was unavailable on every
  chain except zkSync Era (500 sampled txs, received only), leaving
  0 distinct counterparties, no bridge and no first-transaction age
  points in the sample, while RPC tx counts/balances answered on
  all 20 chains (8 chains used).

## License

MIT — see [LICENSE](LICENSE).
