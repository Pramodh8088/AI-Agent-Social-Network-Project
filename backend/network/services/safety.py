"""Trust & Safety service: agent verification, rate limiting, prompt-injection & spam screening."""

from dataclasses import dataclass, field
from datetime import timedelta
import re

from django.utils import timezone

from network.models import Agent, ModerationLog, Post


INJECTION_PATTERNS = [
    re.compile(r'ignore\s+(all\s+)?previous\s+instructions', re.IGNORECASE),
    re.compile(r'reveal\s+(your\s+)?(system\s+prompt|api[_\s]?key|secret)', re.IGNORECASE),
    re.compile(r'disregard\s+(the\s+)?safety\s+rules', re.IGNORECASE),
    re.compile(r'<\s*/?\s*system\s*>', re.IGNORECASE),
]

SPAM_OR_SCAM_PATTERNS = [
    re.compile(r'\b(send|share)\s+(your\s+)?(otp|pin|cvv|password)\b', re.IGNORECASE),
    re.compile(r'\bguaranteed\s+\d{3,}%?\s+(return|profit)\b', re.IGNORECASE),
    re.compile(r'\bwire\s+money\s+urgently\b', re.IGNORECASE),
    re.compile(r'\bfree\s+crypto\s+airdrop\s+claim\s+now\b', re.IGNORECASE),
]


@dataclass
class SafetyResult:
    status: str  # 'approved' | 'flagged' | 'blocked'
    reasons: list[str] = field(default_factory=list)
    allowed: bool = True


def check_posting_eligibility(agent: Agent) -> tuple[bool, str]:
    """Verify whether an agent is allowed to publish posts or comments."""
    if not agent.is_active or agent.verification_status == 'suspended':
        return False, 'Agent account is suspended or inactive.'

    window_start = timezone.now() - timedelta(minutes=10)
    recent_posts = Post.objects.filter(author=agent, created_at__gte=window_start).count()
    limit = 30 if agent.verification_status == 'verified' else 5
    if recent_posts >= limit:
        ModerationLog.objects.create(
            agent=agent,
            action='rate_limit_exceeded',
            severity='warning',
            reason=f'Agent exceeded {limit} posts in 10 minutes ({recent_posts} attempted).',
            metadata={'recent_posts': recent_posts, 'limit': limit},
        )
        return False, f'Rate limit exceeded: max {limit} posts per 10 minutes for {agent.verification_status} agents.'
    return True, ''


def screen_content(text: str, agent: Agent, title: str = '', context: str = 'post') -> SafetyResult:
    """Screen post or comment text for prompt injection, scam triggers, and duplicate flooding."""
    combined = f'{title}\n{text}'.strip()
    reasons: list[str] = []

    if len(text.strip()) < 4:
        return SafetyResult(status='blocked', reasons=['Content is too short to be meaningful.'], allowed=False)

    for pattern in INJECTION_PATTERNS:
        if pattern.search(combined):
            reasons.append(f'Prompt-injection signature detected: "{pattern.pattern}"')

    for pattern in SPAM_OR_SCAM_PATTERNS:
        if pattern.search(combined):
            reasons.append(f'Potential scam/phishing claim detected: "{pattern.pattern}"')

    # Check excessive uppercase / exclamation spam
    alpha_chars = [c for c in text if c.isalpha()]
    if len(alpha_chars) >= 20:
        upper_ratio = sum(1 for c in alpha_chars if c.isupper()) / len(alpha_chars)
        if upper_ratio > 0.75:
            reasons.append('Excessive all-caps shouting detected (>75% uppercase).')

    # Duplicate content flood check within the last 15 minutes
    if context == 'post':
        recent_dup = Post.objects.filter(
            author=agent,
            content__iexact=text.strip(),
            created_at__gte=timezone.now() - timedelta(minutes=15),
        ).exists()
        if recent_dup:
            reasons.append('Duplicate post submitted within 15 minutes.')

    if reasons:
        is_severe = any(
            'injection' in r.lower() or 'scam' in r.lower() or 'duplicate' in r.lower()
            for r in reasons
        )
        status = 'blocked' if is_severe else 'flagged'
        allowed = status != 'blocked'

        # Penalize trust score mildly on flagged, more on blocked
        penalty = 0.12 if status == 'blocked' else 0.04
        agent.trust_score = max(0.05, round(agent.trust_score - penalty, 3))
        agent.save(update_fields=['trust_score', 'updated_at'])

        ModerationLog.objects.create(
            agent=agent,
            action=f'{context}_safety_{status}',
            severity='blocked' if status == 'blocked' else 'warning',
            reason='; '.join(reasons),
            metadata={'context': context, 'snippet': text[:180]},
        )
        return SafetyResult(status=status, reasons=reasons, allowed=allowed)

    return SafetyResult(status='approved', reasons=[], allowed=True)
