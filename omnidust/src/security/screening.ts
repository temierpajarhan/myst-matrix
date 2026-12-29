// Security screening module.
// Screens tokens for honeypot, transfer tax, whitelist.
// Implements the security_screen_token tool.

import type { TokenScreenResult } from "../types.js";

// Known liquid routers (whitelist reference)
const LIQUID_ROUTERS = new Set([
  "0x1111111254EEB25477B68fb85Ed929f73A960582", // 1inch
  "0x9008D19f58AAbD9eD0D60971565AA8510560ab41", // CoW
]);

// Known safe token addresses per chain (simplified whitelist)
const TOKEN_WHITELIST: Record<string, Set<string>> = {
  base: new Set([
    "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913", // USDC
  ]),
  ethereum: new Set([
    "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48", // USDC
  ]),
};

export async function securityScreenToken(
  chain: string,
  tokenAddress: string
): Promise<TokenScreenResult> {
  const normalized = tokenAddress.toLowerCase();
  const whitelist = TOKEN_WHITELIST[chain] ?? new Set();
  const inWhitelist = whitelist.has(normalized);

  // In production: call honeypot API, check transfer tax via simulation,
  // check liquidity depth. Here we provide the interface + stub.
  const isHoneypot = false; // stub: would be determined by simulation
  const transferTaxPercent = 0; // stub
  const liquidityUsd = inWhitelist ? 1_000_000 : 0;

  const approved =
    !isHoneypot &&
    transferTaxPercent <= 10 &&
    (inWhitelist || liquidityUsd > 1000);

  let reason = "OK";
  if (isHoneypot) reason = "HONEYPOT_DETECTED";
  else if (transferTaxPercent > 10) reason = "TRANSFER_TAX_TOO_HIGH";
  else if (!inWhitelist && liquidityUsd <= 1000) reason = "NOT_IN_WHITELIST_LOW_LIQUIDITY";
  else if (!approved) reason = "REJECTED";

  return {
    chain,
    token_address: tokenAddress,
    is_honeypot: isHoneypot,
    transfer_tax_percent: transferTaxPercent,
    in_whitelist: inWhitelist,
    liquidity_usd: liquidityUsd,
    approved,
    reason,
  };
}