"""Standalone video identities belong only to Contracts; statements retain their native IDs."""
import json
import re

import polars as pl


def is_video_root(value):
    return isinstance(value, str) and re.fullmatch(r"VIDEO:[A-Za-z0-9_-]{11}", value) is not None


def video_catalog(frame, roots):
    """Project only explicitly created video files into the contract catalog."""
    keys = [key for key in roots if is_video_root(key)]
    return frame.filter(pl.col("catalog_key").is_in(keys)).with_columns(
        pl.col("catalog_key").alias("asset_isrc"),
        pl.lit(0.0).alias("amount_usd"),
    )


def video_memberships(choices):
    rows = []
    for root, decisions in choices.items():
        if not is_video_root(root):
            continue
        for decision in decisions:
            kind, code, source, account = json.loads(decision["key"])
            if decision.get("included") and kind == "VIDEO" and root == f"VIDEO:{code}":
                rows.append((root, source, account))
    return pl.DataFrame(rows, schema={"asset_isrc": pl.String, "source": pl.String, "account": pl.String}, orient="row")
