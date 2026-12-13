from pathlib import Path


def test_review_badge_refreshes_on_events_without_idle_polling():
    # Runs inside the target image too. Keep this check on the served template.
    root = Path(__file__).resolve().parents[1]
    template = (root / "templates" / "index.html").read_text()
    assert "async function refreshReviewBadge()" in template
    assert "visibilitychange', refreshReviewBadge" in template
    assert "pageshow', refreshReviewBadge" in template
    assert "if (badgePending || document.visibilityState === 'hidden') return" in template
    assert "response.ok" in template
    assert "createReviewBadgePoller" not in template
    assert "setInterval" not in template
