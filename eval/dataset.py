"""Versioned evaluation data. The original files are never edited.

  splits  claims    data/claims/claim_*.json                 40 claims used while designing the system
          dev       data/eval/uncertainty_dev/*.json         13 claims used while designing the uncertainty handling
          heldout   data/eval/uncertainty_heldout/*.json     16 claims NOT used to tune the current implementation
  versions
          v1  the files exactly as they are
          v2  v1 plus `data/eval_v2/label_overlay.json`: only corrections the owner has APPROVED, each with
              its reason. The overlay is empty until then. Every applied correction is reported in the run.

"Held out" means the current implementation was not tuned on it. Older systems were analysed on these
claims, so it is not pristine. Use it once per implementation, deliberately (`--confirm-heldout`).
"""
import json
from pathlib import Path

from eval.safeguards import ROOT
from app.schemas.claim import LabelledClaim

SPLITS = {"claims": ("data/claims", "claim_*.json"),
          "dev": ("data/eval/uncertainty_dev", "*.json"),
          "heldout": ("data/eval/uncertainty_heldout", "*.json")}
OVERLAY = ROOT / "data" / "eval_v2" / "label_overlay.json"


def split_files(split: str) -> list[Path]:
    folder, pattern = SPLITS[split]
    files = sorted((ROOT / folder).glob(pattern))
    return sorted(files, key=lambda p: int(p.stem.split("_")[1])) if split == "claims" else files


def load_overlay() -> list[dict]:
    return json.loads(OVERLAY.read_text())["approved_corrections"] if OVERLAY.exists() else []


def load_claims(split: str, version: str = "v1"):
    """Returns (claims, applied_corrections)."""
    claims = [LabelledClaim.model_validate_json(p.read_text()) for p in split_files(split)]
    applied = []
    if version == "v2":
        by_id = {c.claim_id: i for i, c in enumerate(claims)}
        for corr in load_overlay():
            if corr["claim_id"] in by_id:
                i = by_id[corr["claim_id"]]
                claims[i] = LabelledClaim.model_validate({**claims[i].model_dump(), **corr["set"]})  # validated, not blindly copied
                applied.append(corr)
    elif version != "v1":
        raise ValueError("version must be v1 or v2")
    return claims, applied
