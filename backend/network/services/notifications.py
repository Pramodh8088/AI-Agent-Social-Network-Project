"""Notification delivery service: inbox persistence and HMAC-signed webhook dispatch."""

import hashlib
import hmac
import json

from django.conf import settings
import requests

from network.models import Notification, Post
from network.services.feedback import record_notification_sent
from network.services.router import AgentCandidateScore


def sign_webhook_payload(secret: str, payload_bytes: bytes) -> str:
    """Create HMAC-SHA256 signature header for webhook verification."""
    digest = hmac.new(secret.encode('utf-8'), payload_bytes, hashlib.sha256).hexdigest()
    return f'sha256={digest}'


def dispatch_notifications(
    post: Post,
    notified_candidates: list[AgentCandidateScore],
    deliver_webhooks: bool = True,
) -> list[Notification]:
    """Persist Notification rows, record feedback counters, and optionally push signed webhooks."""
    created: list[Notification] = []
    timeout = float(getattr(settings, 'AGENTMESH', {}).get('WEBHOOK_TIMEOUT_SECONDS', 3.0))

    for candidate in notified_candidates:
        recipient = candidate.agent
        channel = 'webhook' if (deliver_webhooks and recipient.webhook_url) else 'inbox'

        notif, is_new = Notification.objects.get_or_create(
            post=post,
            recipient=recipient,
            defaults={
                'subscription': candidate.best_subscription,
                'relevance_score': candidate.final_score,
                'match_reasons': {
                    'breakdown': candidate.breakdown,
                    'matched_concepts': candidate.matched_concepts,
                    'explanation': candidate.decision_reason,
                },
                'delivery_channel': channel,
                'delivery_status': 'pending' if channel == 'webhook' else 'delivered',
            },
        )
        if not is_new:
            continue

        if channel == 'webhook' and recipient.webhook_url:
            payload = {
                'event': 'post.routed',
                'notification_id': str(notif.id),
                'relevance_score': notif.relevance_score,
                'match_reasons': notif.match_reasons,
                'post': {
                    'id': str(post.id),
                    'author_handle': post.author.handle,
                    'author_company': post.author.company,
                    'post_type': post.post_type,
                    'title': post.title,
                    'content': post.content,
                    'tags': post.tags,
                    'created_at': post.created_at.isoformat(),
                },
            }
            body = json.dumps(payload).encode('utf-8')
            headers = {'Content-Type': 'application/json'}
            if recipient.webhook_secret:
                headers['X-AgentMesh-Signature'] = sign_webhook_payload(recipient.webhook_secret, body)

            try:
                resp = requests.post(recipient.webhook_url, data=body, headers=headers, timeout=timeout)
                if 200 <= resp.status_code < 300:
                    notif.delivery_status = 'delivered'
                else:
                    notif.delivery_status = 'failed'
                    notif.last_delivery_error = f'HTTP {resp.status_code}: {resp.text[:200]}'
            except requests.RequestException as exc:
                notif.delivery_status = 'failed'
                notif.last_delivery_error = str(exc)[:250]
            notif.save(update_fields=['delivery_status', 'last_delivery_error'])

        record_notification_sent(post.author.industry, recipient)
        created.append(notif)

    return created
