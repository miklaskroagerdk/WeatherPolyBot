from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

from weatherpolybot.config import Settings

logger = logging.getLogger(__name__)


class Trader:
    """Wrapper around py-clob-client for Polymarket trading."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.dry_run = settings.dry_run
        self._client = None
        self._trade_log_path = Path("trades.jsonl")

    def _get_client(self):
        if self._client is not None:
            return self._client

        if not self.settings.polymarket_private_key:
            raise ValueError(
                "POLYMARKET_PRIVATE_KEY is required for trading. "
                "Set it in .env or use --dry-run mode."
            )

        try:
            from py_clob_client.client import ClobClient

            self._client = ClobClient(
                host="https://clob.polymarket.com",
                chain_id=self.settings.polymarket_chain_id,
                key=self.settings.polymarket_private_key,
                creds={
                    "apiKey": self.settings.polymarket_api_key,
                    "secret": self.settings.polymarket_api_secret,
                    "passphrase": self.settings.polymarket_api_passphrase,
                },
            )
            return self._client
        except ImportError:
            raise ImportError(
                "py-clob-client is required for trading. "
                "Install with: pip install py-clob-client"
            )

    def place_limit_order(
        self,
        token_id: str,
        side: str,
        size: float,
        price: float,
    ) -> dict:
        """
        Place a limit order on Polymarket.

        Args:
            token_id: The token ID for the outcome (YES or NO token)
            side: "BUY" or "SELL"
            size: Amount in USDC
            price: Limit price (0-1)

        Returns:
            Order result dict
        """
        order_info = {
            "token_id": token_id,
            "side": side,
            "size": size,
            "price": price,
            "timestamp": datetime.utcnow().isoformat(),
            "dry_run": self.dry_run,
        }

        if self.dry_run:
            logger.info(f"[DRY RUN] Would place order: {order_info}")
            self._log_trade(order_info)
            return {"status": "dry_run", **order_info}

        client = self._get_client()
        try:
            from py_clob_client.order_builder.constants import BUY, SELL

            order_side = BUY if side.upper() == "BUY" else SELL
            resp = client.create_and_post_order({
                "token_id": token_id,
                "side": order_side,
                "size": size,
                "price": price,
            })
            order_info["response"] = resp
            order_info["status"] = "placed"
            self._log_trade(order_info)
            return order_info
        except Exception as e:
            order_info["status"] = "error"
            order_info["error"] = str(e)
            self._log_trade(order_info)
            raise

    def get_order_book(self, token_id: str) -> dict:
        """Get the order book for a token."""
        client = self._get_client()
        return client.get_order_book(token_id)

    def get_open_orders(self) -> list:
        """Get all open orders."""
        client = self._get_client()
        return client.get_orders()

    def cancel_order(self, order_id: str) -> bool:
        """Cancel an open order."""
        client = self._get_client()
        resp = client.cancel(order_id)
        return resp is not None

    def _log_trade(self, trade_info: dict):
        """Append trade to JSONL log file."""
        with open(self._trade_log_path, "a") as f:
            f.write(json.dumps(trade_info) + "\n")
