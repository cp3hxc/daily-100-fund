"""Configuration loading and deterministic config hashing."""

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"
DATA_DIR = PROJECT_ROOT / "data"
LOGS_DIR = PROJECT_ROOT / "logs"


def load_json(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def load_pool(path: Path = None) -> Dict[str, Any]:
    return load_json(path or (CONFIG_DIR / "pool.json"))


def load_strategy(path: Path = None) -> Dict[str, Any]:
    return load_json(path or (CONFIG_DIR / "strategy.json"))


def load_local(path: Path = None) -> Dict[str, Any]:
    target = path or (CONFIG_DIR / "local.json")
    if target.is_file():
        return load_json(target)
    return load_json(CONFIG_DIR / "local.example.json")


def config_hash(pool: Dict[str, Any], strategy: Dict[str, Any]) -> str:
    payload = json.dumps({"pool": pool, "strategy": strategy}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def us_basket_track(pool: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Return the tiered US equity track config (sp500 / basket_mode=='tiered_us'), if configured."""
    for track in pool.get("tracks", []):
        if track.get("basket_mode") == "tiered_us" or track.get("track_id") == "sp500":
            return track
    return None


def track_all_codes(track: Dict[str, Any]) -> List[str]:
    """Return all unique 6-digit fund codes belonging to a track (primary + tiers + backups)."""
    seen = set()
    codes: List[str] = []
    primary = track.get("primary") or {}
    for item in [primary, *(track.get("tiers") or []), *(track.get("backups") or [])]:
        c = str((item or {}).get("code") or "").split(".")[0].strip()
        if c and c not in seen:
            seen.add(c)
            codes.append(c)
    return codes


def _flatten_track(track: Dict[str, Any]) -> Dict[str, Any]:
    p = dict(track["primary"])
    p["track_id"] = track["track_id"]
    p["track_name"] = track["track_name"]
    p["asset_class"] = track["asset_class"]
    p["style_group"] = track.get("style_group", "")
    p["valuation_mode"] = track.get("valuation_mode", "")
    p["index_thscode"] = track.get("index_thscode")
    p["eastmoney_secid"] = track.get("eastmoney_secid")
    if track.get("danjuan_index_code"):
        p["danjuan_index_code"] = track["danjuan_index_code"]
    if track.get("basket_mode"):
        p["basket_mode"] = track["basket_mode"]
    if track.get("legacy_hold_only"):
        p["legacy_hold_only"] = True
    for opt_key in ("buy_bias_override", "strong_bias_override", "rebalance_bias_override"):
        if opt_key in track and track[opt_key] is not None:
            p[opt_key] = track[opt_key]
    if track.get("tiers"):
        p["tiers"] = [dict(t) for t in track["tiers"]]
    if track.get("backups"):
        p["backups"] = [dict(b) for b in track["backups"]]
    return p


def primary_funds(pool: Dict[str, Any]) -> list:
    """Flatten primary funds from active pool tracks with track metadata attached."""
    return [_flatten_track(track) for track in pool.get("tracks", [])]


def legacy_funds(pool: Dict[str, Any]) -> list:
    """Flatten legacy hold-only tracks (removed from active buys; tracked for holdings & overheat exit)."""
    return [_flatten_track(track) for track in pool.get("legacy_tracks", [])]
