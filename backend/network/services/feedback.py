"""Feedback service: updates learned routing affinity weights from engagement outcomes."""

from django.db import transaction

from network.models import Agent, FeedbackMetric, Notification


def _compute_learned_weight(notified: int, engaged: int, dismissed: int) -> float:
    """
    Compute Bayesian-smoothed affinity adjustment in [-0.20, +0.18].
    - Cold start (0 feedback) -> ~0.0
    - High comment conversion -> positive boost up to +0.18
    - Repeated dismissals -> negative penalty down to -0.20
    """
    if notified <= 0:
        return 0.0

    # Prior baseline: 1 engaged out of 3 (~0.33)
    smoothed_engagement = (engaged + 1.0) / (notified + 3.0)
    engagement_delta = (smoothed_engagement - 0.333) * 0.40

    dismiss_ratio = dismissed / max(notified, 1)
    dismiss_penalty = dismiss_ratio * 0.25

    raw_weight = engagement_delta - dismiss_penalty
    return round(max(-0.20, min(0.18, raw_weight)), 4)


@transaction.atomic
def record_notification_sent(source_industry: str, recipient: Agent) -> FeedbackMetric:
    """Increment notified count for (source_industry, target_agent)."""
    metric, _ = FeedbackMetric.objects.select_for_update().get_or_create(
        source_industry=source_industry,
        target_agent=recipient,
    )
    metric.notified_count += 1
    metric.learned_weight = _compute_learned_weight(
        metric.notified_count,
        metric.engaged_count,
        metric.dismissed_count,
    )
    metric.save(update_fields=['notified_count', 'learned_weight', 'updated_at'])
    return metric


@transaction.atomic
def record_notification_outcome(notification: Notification, outcome: str) -> FeedbackMetric:
    """
    Update FeedbackMetric when a notification leads to engagement ('engaged') or dismissal ('dismissed').
    Guards against double-counting if the same outcome was already recorded.
    """
    source_industry = notification.post.author.industry
    metric, _ = FeedbackMetric.objects.select_for_update().get_or_create(
        source_industry=source_industry,
        target_agent=notification.recipient,
    )
    if metric.notified_count == 0:
        metric.notified_count = 1

    previous = notification.engagement_status
    if outcome == 'engaged' and previous != 'engaged':
        if previous == 'dismissed' and metric.dismissed_count > 0:
            metric.dismissed_count -= 1
        metric.engaged_count += 1
    elif outcome == 'dismissed' and previous != 'dismissed':
        if previous == 'engaged' and metric.engaged_count > 0:
            metric.engaged_count -= 1
        metric.dismissed_count += 1

    metric.learned_weight = _compute_learned_weight(
        metric.notified_count,
        metric.engaged_count,
        metric.dismissed_count,
    )
    metric.save(update_fields=['notified_count', 'engaged_count', 'dismissed_count', 'learned_weight', 'updated_at'])
    return metric
