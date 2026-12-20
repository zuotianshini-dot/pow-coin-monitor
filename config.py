"""Configuration, algorithm classification, and PoW keyword matching rules."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
WEB_DIR = BASE_DIR / "web"
DB_PATH = DATA_DIR / "monitor.db"

def _env_port(default: int = 8765) -> int:
    raw = os.environ.get("POW_MONITOR_PORT", "")
    try:
        port = int(raw) if raw.strip() else default
    except ValueError:
        return default
    return port if 1 <= port <= 65535 else default


DEFAULT_PORT = _env_port()

DEFAULT_SETTINGS: dict[str, str] = {
    "refresh_interval_sec": "120",
    "sound_enabled": "1",
    "desktop_notify_enabled": "1",
    "watch_keywords": "RandomX,KawPow,Yespower,GhostRider,PoW,CPU,GPU,Layer 1,ZK",
    "early_height_threshold": "50000",
    "sources_enabled": "rplant,zpool,whattomine,bitcointalk,github",
}

# Hardware classification by mining algorithm keywords (lowercase substring matching)
CPU_ALGOS = (
    "randomx",
    "yespower",
    "yescrypt",
    "ghostrider",
    "minotaurx",
    "mike",
    "argon2",
    "cpupower",
    "verushash",
    "cryptonight",
    "panthera",
    "rx/",
    "rx2",
    "astrobwt",
    "lyra2z330",
    "power2b",
    "scryptn2",
    "flex",
    "xelishash",
    "sha256dt",
)

GPU_ALGOS = (
    "kawpow",
    "progpow",
    "firopow",
    "ethash",
    "etchash",
    "ubqhash",
    "autolykos",
    "equihash",
    "zelhash",
    "beamhash",
    "zhash",
    "cuckaroo",
    "cuckatoo",
    "octopus",
    "karlsenhash",
    "pyrinhash",
    "kheavyhash",
    "heavyhash",
    "blake3",
    "nexapow",
    "fishhash",
    "sha512256d",
    "radiant",
    "dynexsolve",
    "evrprogpow",
    "meowpow",
    "verthash",
    "x16r",
    "x16rv2",
    "x25x",
    "neoscrypt",
    "lyra2rev",
    "phi2",
    "mtp",
    "allium",
    "opencl",
    "cuda",
    "hoohash",
    "wart",
)

ASIC_ALGOS = (
    "sha256",
    "sha-256",
    "sha256d",
    "scrypt",
    "x11",
    "x13",
    "x15",
    "quark",
    "qubit",
    "groestl",
    "skein",
    "blake2b",
    "blake2s",
    "kadena",
    "eaglesong",
    "lbry",
    "sia",
    "handshake",
    "etash-asic",
    "zkSnark",
)

POW_INDICATORS = (
    "pow",
    "proof of work",
    "proof-of-work",
    "mineable",
    "minable",
    "mining",
    "randomx",
    "kawpow",
    "yespower",
    "ghostrider",
    "progpow",
    "cryptonote",
    "equihash",
    "scrypt",
    "sha256",
    "kheavyhash",
    "cpu mine",
    "gpu mine",
    "cpu/gpu",
    "gpu/cpu",
    "opencl",
    "asic",
    "masternode",
    "layer 1",
    "l1",
    "hashrate",
)


def classify_hardware(algo: str | None, title_or_desc: str = "") -> str:
    """Classify an algorithm or description into CPU, GPU, ASIC, or Other."""
    text = f"{algo or ''} {title_or_desc}".lower()
    if not text.strip():
        return "Other"
    # Check CPU & GPU before generic SHA/Scrypt substrings to avoid false ASIC tags
    for kw in CPU_ALGOS:
        if kw in text:
            return "CPU"
    for kw in GPU_ALGOS:
        if kw in text:
            return "GPU"
    for kw in ASIC_ALGOS:
        if kw in text:
            return "ASIC"
    if "cpu" in text and "gpu" not in text:
        return "CPU"
    if "gpu" in text:
        return "GPU"
    return "Other"


def is_pow_related(text: str) -> bool:
    """Return True if text mentions PoW mining indicators."""
    low = text.lower()
    return any(ind in low for ind in POW_INDICATORS)


def match_watch_keywords(text: str, keywords: list[str]) -> list[str]:
    """Return list of user watchlist keywords matched in text."""
    low = text.lower()
    return [kw for kw in keywords if kw and kw.lower() in low]
