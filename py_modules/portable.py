"""The v1 Heroic backup contract. Only explicitly supported fields can travel."""
from __future__ import annotations

import json
import re
from typing import Any

INBOX = ".decky-sync-heroic"
KINDS = ("matches", "collections")
CATEGORIES = ("manual", "auto", "manual_unmatched", "preferences", "collections", "favorite", "hidden")
MAX_BYTES = 4 * 1024 * 1024
KEY = re.compile(r"(legendary|gog|nile):[A-Za-z0-9_.-]{1,200}")


def heroic(*names: object) -> bool:
    return any(re.sub("[^a-z0-9]", "", str(name).lower()) in
               ("deckyheroicintegration", "heroicintegration") for name in names)


def protected_settings(folder: str, *names: object) -> bool:
    return folder.lower() == INBOX or heroic(folder, *names)


def encode(doc: dict[str, Any]) -> bytes:
    data = json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    if len(data) > MAX_BYTES:
        raise ValueError("Heroic backup exceeds 4 MiB.")
    return data


def select(kind: str, raw: Any, categories: list[str] | tuple[str, ...] = CATEGORIES) -> dict[str, Any]:
    """Validate a document and project independent choices, even on the same game."""
    def require(condition: bool) -> None:
        if not condition:
            raise ValueError("Invalid or unsupported Heroic backup. Back up the source device again.")

    fmt = f"decky-heroic-integration.{kind}"
    require(kind in KINDS and isinstance(raw, dict) and raw.get("format") == fmt
            and type(raw.get("version")) is int and raw["version"] == 1)
    games = raw.get("games")
    require(isinstance(games, dict) and len(games) <= 20000)
    out: dict[str, Any] = {"format": fmt, "version": 1, "games": {}}
    names: dict[str, str] = {}
    used: set[str] = set()
    if kind == "collections":
        cols = raw.get("collections")
        require(isinstance(cols, list) and len(cols) <= 1000)
        for col in cols:
            require(isinstance(col, dict) and all(isinstance(col.get(k), str) and
                    0 < len(col[k].strip()) <= 200 for k in ("id", "name")))
            require(col["id"] not in names)
            names[col["id"]] = col["name"]

    for key, src in games.items():
        require(isinstance(key, str) and bool(KEY.fullmatch(key)) and isinstance(src, dict))
        game: dict[str, Any] = {}
        if kind == "matches":
            match = src.get("match")
            require(match in (None, "manual", "manual_unmatched", "auto"))
            if match in categories:
                game["match"] = match
                if match != "manual_unmatched":
                    app = src.get("steamAppId")
                    require(type(app) is int and 0 < app <= 0xffffffff)
                    game["steamAppId"] = app
                    if isinstance(src.get("steamTitle"), str):
                        game["steamTitle"] = src["steamTitle"][:300]
                    score = src.get("confidence")
                    if match == "auto" and type(score) in (int, float) and 0 <= score <= 1:
                        game["confidence"] = score
            if "preferences" in categories:
                if src.get("skipSync") is True:
                    game["skipSync"] = True
                elif src.get("allowSync") is True:
                    game["allowSync"] = True
        else:
            refs = src.get("collections")
            require(isinstance(refs, list) and all(isinstance(c, str) and c in names for c in refs))
            refs = sorted(set(refs)) if "collections" in categories else []
            used.update(refs)
            for flag in ("favorite", "hidden"):
                if flag in categories and src.get(flag) is True:
                    game[flag] = True
            if refs or game:
                game["collections"] = refs
        if game:
            out["games"][key] = game
    if kind == "collections":
        out["collections"] = [{"id": c, "name": names[c]} for c in sorted(used)]
    return out


def choices(documents: dict[str, Any]) -> dict[str, set[tuple[str, object]]]:
    """Compare what would be restored, ignoring timestamps, IDs of collections and display titles."""
    values: dict[str, set[tuple[str, object]]] = {k: set() for k in CATEGORIES}
    for key, g in documents["matches"]["games"].items():
        if "match" in g:
            values[g["match"]].add((key, g.get("steamAppId")))
        if g.get("skipSync") or g.get("allowSync"):
            values["preferences"].add((key, bool(g.get("skipSync"))))
    cols = documents["collections"]
    names = {c["id"]: c["name"].casefold() for c in cols["collections"]}
    for key, g in cols["games"].items():
        for cid in g["collections"]:
            values["collections"].add((key, names[cid]))
        for flag in ("favorite", "hidden"):
            if g.get(flag):
                values[flag].add((key, True))
    return values
