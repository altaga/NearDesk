"""NEAR Intents (1Click) client.

Every quote served here comes from the live 1Click solver network published at
``settings.NEAR_INTENTS_API_URL`` (https://1click.chaindefuser.com/v0). There is
no simulated fallback: when the network cannot answer, the caller receives an
explicit failure instead of an invented price.

Asset identifiers are resolved against the live token catalog (``GET /v0/tokens``)
because both the asset ids and the represented chains change over time.
"""

import asyncio
import logging
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_DOWN
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.config import settings

logger = logging.getLogger("neardesk.intents")

CATALOG_TTL_SECONDS = 900
QUOTE_DEADLINE_SECONDS = 600
MAX_QUOTE_ATTEMPTS = 4
MAX_CANDIDATE_SCANS = 12

# The catalog names the NEAR native token "wNEAR"; operators say "NEAR".
# The legacy "*_NEAR" spellings are still accepted by the desk UI.
SYMBOL_ALIASES: Dict[str, str] = {
    "NEAR": "WNEAR",
    "USDC_NEAR": "USDC",
    "USDT_NEAR": "USDT",
}

# Chain where a token is native, used to pick a default representation.
NATIVE_CHAIN_BY_SYMBOL: Dict[str, str] = {
    "WNEAR": "near",
    "BTC": "btc",
    "SOL": "sol",
    "ETH": "eth",
}

ASSET_ID_PREFIXES = ("nep141:", "nep245:", "1cs_v1:")

# 1Click delivers to an address of the destination chain, while refunds always
# go back to the NEAR account. The desk therefore keeps one recipient per
# address family.
CHAIN_FAMILY_BY_BLOCKCHAIN: Dict[str, str] = {
    "near": "NEAR",
    "eth": "EVM",
    "ethereum": "EVM",
    "base": "EVM",
    "arb": "EVM",
    "arbitrum": "EVM",
    "op": "EVM",
    "optimism": "EVM",
    "avax": "EVM",
    "bsc": "EVM",
    "pol": "EVM",
    "polygon": "EVM",
    "gnosis": "EVM",
    "monad": "EVM",
    "xlayer": "EVM",
    "sol": "SOL",
    "solana": "SOL",
    "btc": "BTC",
    "bitcoin": "BTC",
    "tron": "TRON",
    "stellar": "STELLAR",
    "aptos": "APTOS",
    "sui": "SUI",
    "miden": "MIDEN",
    "hypercore": "HYPERCORE",
}


class IntentsError(Exception):
    """The 1Click API could not be used for the requested operation."""


class AssetResolutionError(IntentsError):
    """An asset symbol or id could not be resolved against the live catalog."""


class NearIntentsClient:
    """Client for NEAR Intents 1Click cross-chain quotes."""

    def __init__(self) -> None:
        self.base_url = settings.NEAR_INTENTS_API_URL.rstrip("/")
        self.jwt = settings.NEAR_INTENTS_JWT
        self._catalog: List[Dict[str, Any]] = []
        self._catalog_fetched_at: float = 0.0
        self._catalog_lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # plumbing
    # ------------------------------------------------------------------
    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.jwt:
            headers["Authorization"] = f"Bearer {self.jwt}"
        return headers

    async def get_catalog(self, force_refresh: bool = False) -> List[Dict[str, Any]]:
        """Live token catalog published by 1Click, cached for a few minutes."""
        async with self._catalog_lock:
            fresh = bool(self._catalog) and (
                time.monotonic() - self._catalog_fetched_at
            ) < CATALOG_TTL_SECONDS
            if fresh and not force_refresh:
                return self._catalog

            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    res = await client.get(
                        f"{self.base_url}/tokens", headers=self._headers()
                    )
                res.raise_for_status()
                payload = res.json()
            except Exception as exc:
                if self._catalog:
                    logger.warning(
                        "1Click catalog refresh failed (%s); using cached catalog.", exc
                    )
                    return self._catalog
                raise IntentsError(
                    f"1Click token catalog unavailable: {exc}"
                ) from exc

            tokens = payload.get("tokens") if isinstance(payload, dict) else payload
            if not isinstance(tokens, list) or not tokens:
                raise IntentsError("1Click token catalog returned no tokens")

            self._catalog = tokens
            self._catalog_fetched_at = time.monotonic()
            logger.info("1Click catalog loaded: %d tokens", len(tokens))
            return self._catalog

    # ------------------------------------------------------------------
    # asset resolution
    # ------------------------------------------------------------------
    def _select_candidates(
        self, spec: str, catalog: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Resolve a symbol / asset id into catalog entries, best first."""
        raw = (spec or "").strip()
        if not raw:
            raise AssetResolutionError("Asset symbol is empty")

        lowered = raw.lower()
        if lowered.startswith(ASSET_ID_PREFIXES):
            exact = [
                t
                for t in catalog
                if str(t.get("assetId", "")).lower() == lowered
            ]
            if not exact:
                raise AssetResolutionError(
                    f"Asset id '{raw}' is not in the live 1Click catalog"
                )
            return exact

        symbol, _, chain = raw.partition("@")
        symbol = symbol.strip().upper()
        chain = chain.strip().lower() if chain else ""

        canonical = SYMBOL_ALIASES.get(symbol, symbol).upper()
        candidates = [
            t for t in catalog if str(t.get("symbol", "")).upper() == canonical
        ]
        if not candidates and canonical != symbol:
            candidates = [
                t for t in catalog if str(t.get("symbol", "")).upper() == symbol
            ]
        if not candidates:
            raise AssetResolutionError(
                f"Unknown asset '{symbol}' in the live 1Click catalog"
            )

        if chain:
            on_chain = [
                t
                for t in candidates
                if str(t.get("blockchain", "")).lower() == chain
            ]
            if not on_chain:
                raise AssetResolutionError(
                    f"Asset '{symbol}' is not listed on chain '{chain}'"
                )
            return on_chain

        native = NATIVE_CHAIN_BY_SYMBOL.get(canonical, "")

        def rank(token: Dict[str, Any]) -> Tuple[int, str, str]:
            blockchain = str(token.get("blockchain", "")).lower()
            if native and blockchain == native:
                priority = 0
            elif blockchain == "near":
                priority = 1
            else:
                priority = 2
            return (priority, blockchain, str(token.get("assetId", "")))

        return sorted(candidates, key=rank)

    @staticmethod
    def _to_base_units(amount: Any, decimals: int) -> str:
        """Convert a human amount into integer base units."""
        try:
            value = Decimal(str(amount).strip())
        except (InvalidOperation, ValueError, ArithmeticError):
            raise IntentsError(f"Amount '{amount}' is not a number") from None
        if value <= 0:
            raise IntentsError("Amount must be greater than zero")
        scaled = (value * (Decimal(10) ** decimals)).to_integral_value(
            rounding=ROUND_DOWN
        )
        return str(int(scaled))

    @staticmethod
    def _from_base_units(amount: Any, decimals: int) -> Optional[str]:
        try:
            value = Decimal(str(amount)) / (Decimal(10) ** decimals)
        except (InvalidOperation, ValueError, ArithmeticError):
            return None
        return format(value.normalize(), "f")

    def _configured_recipient(self, blockchain: str) -> str:
        family = CHAIN_FAMILY_BY_BLOCKCHAIN.get((blockchain or "").lower())
        return {
            "NEAR": settings.NEAR_INTENTS_RECIPIENT,
            "EVM": settings.NEAR_INTENTS_RECIPIENT_EVM,
            "SOL": settings.NEAR_INTENTS_RECIPIENT_SOL,
            "BTC": settings.NEAR_INTENTS_RECIPIENT_BTC,
        }.get(family or "", "") or ""

    async def _board_address_on(self, blockchain: str) -> str:
        """The board's own address on `blockchain`, derived on chain (empty when that chain has no derivation)."""
        mapped = {"sol": "solana", "eth": "ethereum", "base": "base", "arb": "arbitrum", "btc": "bitcoin"}.get((blockchain or "").lower())
        if not mapped:
            return ""
        from app.near_chain.mpc import chain_signatures

        res = await chain_signatures.derive_address(mapped, "1")
        return str(res.get("derived_address") or "")

    def resolve_recipient(
        self, recipient: Optional[str] = None, destination_chain: str = "near"
    ) -> str:
        """Address that receives the swap output on the destination chain."""
        if recipient:
            return recipient.strip()

        chain = (destination_chain or "near").strip().lower()
        family = CHAIN_FAMILY_BY_BLOCKCHAIN.get(chain)
        if family is None:
            raise IntentsError(
                f"1Click destination chain '{destination_chain}' has no recipient "
                "configured on this desk"
            )

        configured = {
            "NEAR": settings.NEAR_INTENTS_RECIPIENT,
            "EVM": settings.NEAR_INTENTS_RECIPIENT_EVM,
            "SOL": settings.NEAR_INTENTS_RECIPIENT_SOL,
            "BTC": settings.NEAR_INTENTS_RECIPIENT_BTC,
            "TRON": settings.NEAR_INTENTS_RECIPIENT_TRON,
            "STELLAR": settings.NEAR_INTENTS_RECIPIENT_STELLAR,
            "APTOS": settings.NEAR_INTENTS_RECIPIENT_APTOS,
            "SUI": settings.NEAR_INTENTS_RECIPIENT_SUI,
            "MIDEN": settings.NEAR_INTENTS_RECIPIENT_MIDEN,
            "HYPERCORE": settings.NEAR_INTENTS_RECIPIENT_HYPERCORE,
        }.get(family, "")

        value = (configured or "").strip()
        if not value and family == "NEAR":
            # Nothing configured: the output lands in this board's own wallet (its implicit account).
            from app.board.keys import board_key

            value = board_key.account_id
        if not value:
            raise IntentsError(
                f"No 1Click recipient configured for chain '{destination_chain}' "
                f"(set NEAR_INTENTS_RECIPIENT_{family})"
            )
        if family == "NEAR" and not _is_implicit_account(value):
            raise IntentsError(
                "The NEAR recipient of a 1Click swap must be an implicit account "
                "(64 hex characters)"
            )
        return value

    def resolve_refund_to(self) -> str:
        """NEAR account that receives a refund when the swap does not settle."""
        value = (settings.NEAR_INTENTS_RECIPIENT or "").strip()
        if value and _is_implicit_account(value):
            return value.lower()
        from app.board.keys import board_key

        # Refunds go back to this board's own wallet, the account that funds the swap.
        return board_key.account_id

    # ------------------------------------------------------------------
    # quote
    # ------------------------------------------------------------------
    async def get_quote(
        self,
        asset_in: str,
        asset_out: str,
        amount_in: str,
        slippage_tolerance_bps: int = 50,
        recipient: Optional[str] = None,
        executable: bool = False,
    ) -> Dict[str, Any]:
        """Fetch a live swap quote from the 1Click solver network.

        `executable=True` asks for a binding quote with a deposit address (dry=false). Funds only move
        when someone sends the input asset to that address; asking for it moves nothing.
        """
        catalog = await self.get_catalog()
        origins = self._select_candidates(asset_in, catalog)
        destinations = self._select_candidates(asset_out, catalog)
        refund_to = self.resolve_refund_to()

        attempts = 0
        scanned = 0
        last_error = ""
        first_skip_error = ""

        for origin in origins:
            for destination in destinations:
                scanned += 1
                if scanned > MAX_CANDIDATE_SCANS or attempts >= MAX_QUOTE_ATTEMPTS:
                    break

                try:
                    chain_out = str(destination.get("blockchain", "near"))
                    given = recipient
                    if given and not _address_fits(chain_out, given):
                        # a made-up or mistyped address would only fail later, at funding time: pay the board's own address instead
                        # (the Authorize card shows it, so the operator sees where it goes)
                        given = None
                    if not given and not self._configured_recipient(chain_out):
                        # Nobody named a recipient on that chain: the board's own address there (derived from its NEAR account
                        # by the MPC signer, so the board controls it through chain signatures).
                        given = await self._board_address_on(chain_out) or None
                    recipient_id = self.resolve_recipient(given, chain_out)
                except IntentsError as exc:
                    if not first_skip_error:
                        first_skip_error = str(exc)
                    logger.info("Skipping destination candidate: %s", exc)
                    continue

                attempts += 1

                amount_base = self._to_base_units(
                    amount_in, int(origin.get("decimals", 0))
                )
                deadline = datetime.now(timezone.utc).replace(
                    microsecond=0
                ) + _seconds(QUOTE_DEADLINE_SECONDS)

                payload = {
                    "swapType": "EXACT_INPUT",
                    "originAsset": origin.get("assetId"),
                    "destinationAsset": destination.get("assetId"),
                    "amount": amount_base,
                    "slippageTolerance": int(slippage_tolerance_bps),
                    "depositType": "ORIGIN_CHAIN" if executable else "INTENTS",
                    "refundType": "INTENTS",
                    "recipientType": "DESTINATION_CHAIN",
                    "recipient": recipient_id,
                    "refundTo": refund_to,
                    "deadline": deadline.isoformat().replace("+00:00", "Z"),
                    "dry": not executable,
                }

                try:
                    async with httpx.AsyncClient(timeout=20.0) as client:
                        res = await client.post(
                            f"{self.base_url}/quote",
                            headers=self._headers(),
                            json=payload,
                        )
                except Exception as exc:
                    last_error = f"1Click quote request failed: {exc}"
                    logger.warning(last_error)
                    continue

                if res.status_code not in (200, 201):
                    last_error = self._api_error(res)
                    logger.warning(
                        "1Click rejected the quote (%s): %s", res.status_code, last_error
                    )
                    continue

                try:
                    body = res.json()
                except ValueError:
                    last_error = "1Click quote response was not JSON"
                    logger.warning(last_error)
                    continue

                quote = body.get("quote") if isinstance(body, dict) else None
                if not quote:
                    last_error = "1Click response carried no quote"
                    logger.warning(last_error)
                    continue

                return self._format_quote(
                    body=body,
                    origin=origin,
                    destination=destination,
                    amount_in=str(amount_in),
                    amount_base=amount_base,
                    recipient_id=recipient_id,
                    refund_to=refund_to,
                    slippage_bps=int(slippage_tolerance_bps),
                )

        raise IntentsError(
            last_error or first_skip_error or "1Click found no route for this swap"
        )

    def _api_error(self, res: httpx.Response) -> str:
        try:
            body = res.json()
        except ValueError:
            body = None
        if isinstance(body, dict):
            for key in ("message", "error", "detail"):
                if body.get(key):
                    return str(body[key])[:300]
        return f"HTTP {res.status_code}: {res.text[:200]}"

    def _format_quote(
        self,
        body: Dict[str, Any],
        origin: Dict[str, Any],
        destination: Dict[str, Any],
        amount_in: str,
        amount_base: str,
        recipient_id: str,
        refund_to: str,
        slippage_bps: int,
    ) -> Dict[str, Any]:
        quote = body.get("quote") or {}
        request = body.get("quoteRequest") or {}
        destination_decimals = int(destination.get("decimals", 0))

        deadline = request.get("deadline")
        expires_in: Optional[int] = None
        if deadline:
            try:
                parsed = datetime.fromisoformat(str(deadline).replace("Z", "+00:00"))
                expires_in = max(
                    0, int((parsed - datetime.now(timezone.utc)).total_seconds())
                )
            except ValueError:
                expires_in = None

        amount_out_base = str(quote.get("amountOut", "0"))
        min_out_base = str(quote.get("minAmountOut", "0"))

        return {
            "ok": True,
            "source": "near_intents_1click",
            "asset_in": str(origin.get("symbol")),
            "asset_out": str(destination.get("symbol")),
            "asset_in_id": origin.get("assetId"),
            "asset_out_id": destination.get("assetId"),
            "chain_in": origin.get("blockchain"),
            "chain_out": destination.get("blockchain"),
            "amount_in": amount_in,
            "amount_in_base": amount_base,
            "amount_in_usd": quote.get("amountInUsd"),
            "amount_out": quote.get("amountOutFormatted"),
            "amount_out_base": amount_out_base,
            "amount_out_usd": quote.get("amountOutUsd"),
            "min_amount_out": self._from_base_units(min_out_base, destination_decimals),
            "min_amount_out_base": min_out_base,
            "slippage_bps": slippage_bps,
            "expiration": (
                expires_in if expires_in is not None else QUOTE_DEADLINE_SECONDS
            ),
            "deadline": deadline,
            "time_estimate": quote.get("timeEstimate"),
            "withdraw_fee": quote.get("withdrawFee"),
            "refund_fee": quote.get("refundFee"),
            "quote_id": body.get("correlationId"),
            "deposit_address": quote.get("depositAddress"),
            "deposit_memo": quote.get("depositMemo"),
            "quote_signature": body.get("signature"),
            "quote_timestamp": body.get("timestamp"),
            "recipient": recipient_id,
            "refund_to": refund_to,
        }

    async def prepare_swap_intent(
        self,
        asset_in: str,
        asset_out: str,
        amount_in: str,
        recipient_account: str,
        slippage_tolerance_bps: int = 50,
    ) -> Dict[str, Any]:
        """Build an operator-gated swap intent backed by a live 1Click quote.

        The desk quotes and gates the intent; the Intents deposit transaction
        itself is not signed here, so the intent is handed over for approval
        with the exact numbers the solver network returned.
        """
        quote = await self.get_quote(
            asset_in=asset_in,
            asset_out=asset_out,
            amount_in=amount_in,
            slippage_tolerance_bps=slippage_tolerance_bps,
            recipient=recipient_account or None,
        )
        return {
            "status": "pending_approval",
            "action": "near_intent_swap",
            "asset_in": quote["asset_in"],
            "asset_out": quote["asset_out"],
            "amount_in": quote["amount_in"],
            "expected_out": quote["amount_out"],
            "min_amount_out": quote["min_amount_out"],
            "recipient": quote["recipient"],
            "quote_id": quote["quote_id"],
            "execution": "quote_only",
            "quote": quote,
            "description": (
                f"Execute NEAR Intent cross-chain swap: {quote['amount_in']} "
                f"{quote['asset_in']} -> {quote['amount_out']} {quote['asset_out']} "
                f"to {quote['recipient']}"
            ),
        }

    async def build_deposit(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """For an approved swap: a binding quote and the exact NEAR transaction the operator's wallet must sign.

        The board holds no mainnet key. It only describes the transfer; nothing moves until the wallet signs.
        """
        # Re-quote with the assets exactly as the operator approved them (chain included: a bare "USDC" would pick any chain).
        quote = await self.get_quote(
            asset_in=payload.get("asset_in_ref") or payload["asset_in"], asset_out=payload.get("asset_out_ref") or payload["asset_out"],
            amount_in=payload["amount_in"],
            slippage_tolerance_bps=int(payload.get("quote", {}).get("slippage_bps", 50)),
            recipient=payload.get("recipient") or None, executable=True,
        )
        # What is funded must be what was approved: same destination chain, same recipient. Otherwise nothing moves.
        approved_chain = str((payload.get("quote") or {}).get("chain_out") or "").lower()
        approved_to = str(payload.get("recipient") or "").strip()
        if approved_chain and str(quote.get("chain_out") or "").lower() != approved_chain:
            raise IntentsError(f"The final quote delivers on {quote.get('chain_out')}, but you approved {approved_chain}. Nothing was signed; ask for a new quote.")
        if approved_to and str(quote.get("recipient") or "").strip().lower() != approved_to.lower():
            raise IntentsError("The final quote pays a different recipient than the one you approved. Nothing was signed; ask for a new quote.")
        if quote.get("chain_in") != "near":
            raise IntentsError(f"Only swaps that start on NEAR can be signed from a NEAR wallet (this one starts on {quote.get('chain_in')}).")
        if not quote.get("deposit_address"):
            raise IntentsError("1Click returned no deposit address.")
        contract = _near_token_contract(quote["asset_in_id"])
        return {
            "ok": True,
            "deposit_address": quote["deposit_address"],
            "deadline": quote.get("deadline"),
            "amount_in": quote["amount_in"],
            "amount_in_base": quote["amount_in_base"],
            "expected_out": quote["amount_out"],
            "min_amount_out": quote["min_amount_out"],
            "recipient": quote["recipient"],
            "network": "mainnet",
            "transaction": {
                "receiver_id": contract,
                "actions": [{
                    "type": "FunctionCall", "method": "ft_transfer", "gas": "30000000000000", "deposit": "1",
                    "args": {"receiver_id": quote["deposit_address"], "amount": quote["amount_in_base"], "memo": "NearDesk 1Click swap"},
                }],
            },
        }

    async def submit_deposit(self, tx_hash: str, deposit_address: str) -> Dict[str, Any]:
        """Tell 1Click the deposit was sent, so the solvers can pick it up quickly."""
        async with httpx.AsyncClient(timeout=20.0) as client:
            res = await client.post(f"{self.base_url}/deposit/submit", headers=self._headers(), json={"txHash": tx_hash, "depositAddress": deposit_address})
        if res.status_code not in (200, 201):
            raise IntentsError(self._api_error(res))
        return res.json()

    async def status(self, deposit_address: str) -> Dict[str, Any]:
        async with httpx.AsyncClient(timeout=20.0) as client:
            res = await client.get(f"{self.base_url}/status", headers=self._headers(), params={"depositAddress": deposit_address})
        if res.status_code != 200:
            raise IntentsError(self._api_error(res))
        return res.json()


_B58 = set("123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz")


def _address_fits(blockchain: str, value: str) -> bool:
    """Light format check of an address for a destination chain (unknown chains are not judged)."""
    v = (value or "").strip()
    chain = (blockchain or "").lower()
    if chain == "sol":
        return 32 <= len(v) <= 44 and all(c in _B58 for c in v)
    if chain in ("eth", "base", "arb", "pol", "op", "bsc", "avax", "gnosis", "bera"):
        return len(v) == 42 and v.startswith("0x") and all(c in "0123456789abcdefABCDEF" for c in v[2:])
    return True


def _near_token_contract(asset_id: str) -> str:
    """'nep141:wrap.near' -> 'wrap.near'. Only NEAR-native tokens can be deposited from a NEAR wallet."""
    if not str(asset_id).startswith("nep141:"):
        raise IntentsError("This asset is not a NEAR token; a NEAR wallet cannot fund it.")
    return str(asset_id).split(":", 1)[1]


def _is_implicit_account(value: str) -> bool:
    """True for a 64 hex character implicit NEAR account id."""
    return len(value) == 64 and all(c in "0123456789abcdefABCDEF" for c in value)


def _seconds(value: int):
    from datetime import timedelta

    return timedelta(seconds=value)


near_intents = NearIntentsClient()
