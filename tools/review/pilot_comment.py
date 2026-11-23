"""Offline comment/feedback contract. No GitHub writes or model calls."""

import hashlib
import json
import re

from eligibility import review_authority


def recommendation(pr, base, head, changed_paths, comparison):
    """Render from trusted publisher inputs; never echo reviewer-provided Markdown."""
    if type(pr) is not int or pr < 1 or not all(
            re.fullmatch(r"[0-9a-f]{40}", sha) for sha in (base, head)):
        raise ValueError("expected PR number and pinned revisions")
    required = "human review required"
    reason = "Review evidence is missing, incomplete, or calls for a person."
    # Treat changes to review authority as mandatory even with a clean skill report.
    authority = any(review_authority(p) for p in changed_paths)
    shadow = comparison.get("shadow", {})
    if not isinstance(shadow, dict):
        shadow = {}
    current = (comparison.get("advisory") is True and comparison.get("base") == base
               and comparison.get("head") == head)
    if authority:
        reason = "The diff changes repository policy, CI, or review authority."
    elif comparison.get("outstanding_review") is True:
        reason = "GitHub reports an outstanding review decision."
    elif current and changed_paths and comparison.get("reviewer_opinion") == "low" and \
            comparison.get("outstanding_review") is False and \
            re.fullmatch(r"[0-9a-f]{64}", str(comparison.get("report_sha256", ""))):
        required = "no additional human review needed"
        reason = "The advisory reviewer reported complete low-risk coverage. Required checks still apply."
    elif (changed_paths and current and comparison.get("verdict") != "blocked"
          and shadow.get("routing") == "no additional human review needed"
          and re.fullmatch(r"[0-9a-f]{64}", str(shadow.get("report_sha256", "")))):
        required = "no additional human review needed"
        reason = "The differential review and supporting checks found no need for additional review."
    # One immutable comment per distinct assessment; retries use the same marker.
    evaluation = json.dumps([pr, base, head, comparison, required, reason],
                            sort_keys=True, separators=(",", ":")).encode()
    key = hashlib.sha256(evaluation).hexdigest()
    return (f"<!-- craftyard-review-pilot:v1:{pr}:{key} -->\n"
            f"**Trail of Bits pilot: {required}.** {reason}\n\n"
            f"Base `{base}` · Head `{head}`\n\n"
            "Maintainers: react 👍 if you agree with this recommendation, or 👎 "
            "if you disagree. No reaction means unlabeled. Feedback is not PR approval "
            "and does not enable auto-merge.")


def feedback(reactions, maintainer_ids):
    """Summarize one verified publisher comment using an explicit human allowlist."""
    votes = {}
    for r in reactions:
        user = r.get("user") or {}
        uid = user.get("id")
        if (user.get("type") == "User" and uid in maintainer_ids
                and r.get("content") in {"+1", "-1"}):
            votes.setdefault(uid, set()).add(r["content"])
    directions = set().union(*votes.values()) if votes else set()
    return {frozenset(): "unlabeled", frozenset({"+1"}): "agree",
            frozenset({"-1"}): "disagree"}.get(frozenset(directions), "conflicting")
