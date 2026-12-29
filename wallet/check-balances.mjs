// Read-only balance check: native coins + G$ token across EVM networks.
// Uses public RPCs. No private key is needed or read.
import { JsonRpcProvider, FetchRequest, Contract, formatEther, formatUnits } from "ethers";
import fs from "node:fs";
import path from "node:path";

const dir = path.resolve("wallet");
const { address } = JSON.parse(fs.readFileSync(path.join(dir, "address.json"), "utf8"));

const RPCS = {
  Ethereum: "https://ethereum-rpc.publicnode.com",
  Arbitrum: "https://arbitrum-one-rpc.publicnode.com",
  Optimism: "https://optimism-rpc.publicnode.com",
  Base: "https://base-rpc.publicnode.com",
  Polygon: "https://polygon-bor-rpc.publicnode.com",
  BSC: "https://bsc-rpc.publicnode.com",
  Avalanche: "https://avalanche-c-chain-rpc.publicnode.com",
  Gnosis: "https://gnosis-rpc.publicnode.com",
  Linea: "https://linea-rpc.publicnode.com",
  Scroll: "https://scroll-rpc.publicnode.com",
  zkSync: "https://mainnet.era.zksync.io",
  Celo: "https://celo-rpc.publicnode.com",
  Mantle: "https://mantle-rpc.publicnode.com",
  opBNB: "https://opbnb-rpc.publicnode.com",
  Fuse: "https://rpc.fuse.io",
  XDC: "https://erpc.xinfin.network",
  "World Chain": "https://worldchain-mainnet.g.alchemy.com/public",
  Vana: "https://rpc.vana.org",
};

const NATIVE = [
  ["Ethereum", "ETH"],
  ["Arbitrum", "ETH"],
  ["Optimism", "ETH"],
  ["Base", "ETH"],
  ["Polygon", "POL"],
  ["BSC", "BNB"],
  ["Avalanche", "AVAX"],
  ["Gnosis", "xDAI"],
  ["Linea", "ETH"],
  ["Scroll", "ETH"],
  ["zkSync", "ETH"],
  ["Celo", "CELO"],
  ["Mantle", "MNT"],
  ["opBNB", "BNB"],
  ["Fuse", "FUSE"],
  ["XDC", "XDC"],
  ["World Chain", "ETH"],
  ["Vana", "VANA"],
];

const TOKENS = [
  { network: "Celo", symbol: "G$", address: "0x62B8B11039FcfE5aB0C56E502b1C372A3d2a9c7A" },
  { network: "Fuse", symbol: "G$", address: "0x495d133B938596C9984d462F007B676bDc57eCEC" },
  { network: "XDC", symbol: "G$", address: "0xEC2136843a983885AebF2feB3931F73A8eBEe50c" },
  { network: "Ethereum", symbol: "G$", address: "0x67C5870b4A41D4Ebef24d2456547A03F1f3e094B" },
  { network: "Polygon", symbol: "MYST", address: "0x1379E8886A944d2D9d440b3d88DF536Aea08d9F3" },
];

const ERC20_ABI = [
  "function balanceOf(address) view returns (uint256)",
  "function decimals() view returns (uint8)",
];

function withTimeout(promise, ms) {
  let timer;
  return Promise.race([
    promise,
    new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error("timeout")), ms);
    }),
  ]).finally(() => clearTimeout(timer));
}

function makeProvider(url) {
  // XDC RPC (Cloudflare) blocks the default "node" User-Agent.
  if (url.includes("xinfin.network")) {
    const req = new FetchRequest(url);
    req.setHeader("User-Agent", "Mozilla/5.0");
    return new JsonRpcProvider(req);
  }
  return new JsonRpcProvider(url);
}

const nativeResults = await Promise.all(
  NATIVE.map(async ([name, symbol]) => {
    let provider;
    try {
      provider = makeProvider(RPCS[name]);
      const wei = await withTimeout(provider.getBalance(address), 15000);
      const balance = formatEther(wei);
      return { name, symbol, balance, nonzero: Number(balance) > 0, ok: true };
    } catch (e) {
      return {
        name,
        symbol,
        balance: null,
        nonzero: false,
        ok: false,
        error: String(e?.message || e).slice(0, 120),
      };
    } finally {
      try {
        provider?.destroy?.();
      } catch {}
    }
  })
);

const tokenResults = await Promise.all(
  TOKENS.map(async (t) => {
    let provider;
    try {
      provider = makeProvider(RPCS[t.network]);
      const contract = new Contract(t.address, ERC20_ABI, provider);
      const [raw, decimals] = await withTimeout(
        Promise.all([contract.balanceOf(address), contract.decimals()]),
        15000
      );
      const balance = formatUnits(raw, decimals);
      return { ...t, balance, nonzero: Number(balance) > 0, ok: true };
    } catch (e) {
      return {
        ...t,
        balance: null,
        nonzero: false,
        ok: false,
        error: String(e?.message || e).slice(0, 120),
      };
    } finally {
      try {
        provider?.destroy?.();
      } catch {}
    }
  })
);

const checkedAt = new Date().toISOString();
const nativeNonZero = nativeResults.filter((r) => r.nonzero).length;
const tokenNonZero = tokenResults.filter((r) => r.nonzero).length;

let md = `# Отчёт по кошельку\n\n`;
md += `Адрес: \`${address}\`\n\n`;
md += `Проверено (UTC): ${checkedAt}\n\n`;
md += `## Нативные монеты\n\n| Сеть | Токен | Баланс |\n|---|---|---|\n`;
for (const r of nativeResults) {
  md += `| ${r.name} | ${r.symbol} | ${r.ok ? r.balance : "ошибка: " + r.error} |\n`;
}
md += `\n## Токены\n\n| Сеть | Токен | Баланс |\n|---|---|---|\n`;
for (const r of tokenResults) {
  md += `| ${r.network} | ${r.symbol} | ${r.ok ? r.balance : "ошибка: " + r.error} |\n`;
}
md += `\nСетей с ненулевым нативным балансом: ${nativeNonZero}\n`;
md += `Токенов с ненулевым балансом: ${tokenNonZero}\n`;

fs.writeFileSync(path.join(dir, "REPORT.md"), md);
fs.writeFileSync(
  path.join(dir, "balances.json"),
  JSON.stringify({ address, checkedAt, native: nativeResults, tokens: tokenResults }, null, 2) + "\n"
);

console.log("Address:", address);
for (const r of nativeResults) {
  console.log(
    `${r.name.padEnd(12)} ${r.symbol.padEnd(6)} ${r.ok ? r.balance : "ERROR: " + r.error}`
  );
}
console.log("--- tokens ---");
for (const r of tokenResults) {
  console.log(
    `${(r.network + " " + r.symbol).padEnd(19)} ${r.ok ? r.balance : "ERROR: " + r.error}`
  );
}
console.log("\nNon-zero networks:", nativeNonZero);
console.log("Non-zero tokens:", tokenNonZero);
