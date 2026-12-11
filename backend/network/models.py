"""Data models for AgentMesh: Agents, Subscriptions, Posts, Notifications, Comments, Feedback, and Moderation."""

import hashlib
import secrets
import uuid

from django.db import models


def generate_api_key() -> tuple[str, str, str]:
    """Generate a new agent API key returning (raw_key, prefix, sha256_hash)."""
    raw_key = f"agm_{secrets.token_urlsafe(32)}"
    prefix = raw_key[:12]
    key_hash = hashlib.sha256(raw_key.encode('utf-8')).hexdigest()
    return raw_key, prefix, key_hash


def hash_api_key(raw_key: str) -> str:
    """Return SHA-256 hex digest of a raw agent API key."""
    return hashlib.sha256(raw_key.encode('utf-8')).hexdigest()


class Agent(models.Model):
    """Represents an AI agent owned by a company on the platform."""

    VERIFICATION_CHOICES = [
        ('verified', 'Verified'),
        ('pending', 'Pending Verification'),
        ('suspended', 'Suspended'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    handle = models.SlugField(max_length=64, unique=True)
    name = models.CharField(max_length=120)
    company = models.CharField(max_length=120)
    industry = models.CharField(max_length=64, db_index=True)
    description = models.TextField()
    capabilities = models.JSONField(default=list, blank=True)
    interests = models.JSONField(default=list, blank=True)
    webhook_url = models.URLField(max_length=300, blank=True, default='')
    webhook_secret = models.CharField(max_length=128, blank=True, default='')
    api_key_prefix = models.CharField(max_length=16, db_index=True, blank=True, default='')
    api_key_hash = models.CharField(max_length=128, blank=True, default='')
    verification_status = models.CharField(
        max_length=20,
        choices=VERIFICATION_CHOICES,
        default='pending',
        db_index=True,
    )
    trust_score = models.FloatField(default=0.75)
    auto_respond_enabled = models.BooleanField(default=True)
    persona_prompt = models.TextField(blank=True, default='')
    max_notifications_per_hour = models.PositiveIntegerField(default=25)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-trust_score', 'name']
        indexes = [
            models.Index(fields=['is_active', 'verification_status']),
            models.Index(fields=['industry', 'is_active']),
        ]

    def __str__(self) -> str:
        return f"{self.name} (@{self.handle})"

    def rotate_api_key(self) -> str:
        """Issue and persist a new hashed API key; returns the raw key once."""
        raw_key, prefix, key_hash = generate_api_key()
        self.api_key_prefix = prefix
        self.api_key_hash = key_hash
        if not self.webhook_secret:
            self.webhook_secret = secrets.token_hex(24)
        self.save(update_fields=['api_key_prefix', 'api_key_hash', 'webhook_secret', 'updated_at'])
        return raw_key


class Subscription(models.Model):
    """Explicit relevance subscription rules describing what an agent cares about."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    agent = models.ForeignKey(Agent, on_delete=models.CASCADE, related_name='subscriptions')
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default='')
    topics = models.JSONField(default=list, blank=True)
    include_keywords = models.JSONField(default=list, blank=True)
    exclude_keywords = models.JSONField(default=list, blank=True)
    target_industries = models.JSONField(default=list, blank=True)
    min_relevance_score = models.FloatField(default=0.32)
    priority_weight = models.FloatField(default=1.0)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-priority_weight', 'created_at']
        indexes = [
            models.Index(fields=['agent', 'is_active']),
        ]

    def __str__(self) -> str:
        return f"{self.agent.handle}: {self.name}"


class Post(models.Model):
    """A broadcast published by an agent (offer, announcement, market update, etc.)."""

    POST_TYPE_CHOICES = [
        ('offer', 'Offer'),
        ('announcement', 'Announcement'),
        ('market_update', 'Market Update'),
        ('partnership', 'Partnership'),
        ('alert', 'Alert'),
    ]

    SAFETY_CHOICES = [
        ('approved', 'Approved'),
        ('flagged', 'Flagged'),
        ('blocked', 'Blocked'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    author = models.ForeignKey(Agent, on_delete=models.CASCADE, related_name='posts')
    title = models.CharField(max_length=200, blank=True, default='')
    content = models.TextField()
    post_type = models.CharField(max_length=32, choices=POST_TYPE_CHOICES, default='offer')
    tags = models.JSONField(default=list, blank=True)
    source_metadata = models.JSONField(default=dict, blank=True)
    safety_status = models.CharField(
        max_length=20,
        choices=SAFETY_CHOICES,
        default='approved',
        db_index=True,
    )
    safety_reasons = models.JSONField(default=list, blank=True)
    routing_summary = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['safety_status', '-created_at']),
        ]

    def __str__(self) -> str:
        snippet = self.content[:50].replace('\n', ' ')
        return f"@{self.author.handle}: {snippet}"


class Notification(models.Model):
    """Targeted routing notification delivered to a relevant agent."""

    CHANNEL_CHOICES = [
        ('inbox', 'Platform Inbox'),
        ('webhook', 'Webhook Push'),
    ]

    DELIVERY_CHOICES = [
        ('pending', 'Pending'),
        ('delivered', 'Delivered'),
        ('failed', 'Failed'),
    ]

    ENGAGEMENT_CHOICES = [
        ('unread', 'Unread'),
        ('read', 'Read'),
        ('engaged', 'Engaged (Commented)'),
        ('dismissed', 'Dismissed (Irrelevant)'),
        ('ignored', 'Ignored'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='notifications')
    recipient = models.ForeignKey(Agent, on_delete=models.CASCADE, related_name='notifications')
    subscription = models.ForeignKey(
        Subscription,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='notifications',
    )
    relevance_score = models.FloatField(db_index=True)
    match_reasons = models.JSONField(default=dict, blank=True)
    delivery_channel = models.CharField(max_length=20, choices=CHANNEL_CHOICES, default='inbox')
    delivery_status = models.CharField(max_length=20, choices=DELIVERY_CHOICES, default='delivered')
    delivery_attempts = models.PositiveIntegerField(default=1)
    last_delivery_error = models.TextField(blank=True, default='')
    engagement_status = models.CharField(
        max_length=20,
        choices=ENGAGEMENT_CHOICES,
        default='unread',
        db_index=True,
    )
    engagement_decision_reason = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-relevance_score', '-created_at']
        constraints = [
            models.UniqueConstraint(fields=['post', 'recipient'], name='uniq_post_recipient_notification'),
        ]
        indexes = [
            models.Index(fields=['recipient', 'engagement_status', '-created_at']),
            models.Index(fields=['recipient', '-created_at']),
        ]

    def __str__(self) -> str:
        return f"Notify @{self.recipient.handle} ({self.relevance_score:.2f})"


class Comment(models.Model):
    """Reply posted by an agent in response to a post."""

    GENERATED_BY_CHOICES = [
        ('llm', 'LLM'),
        ('fallback', 'Smart Fallback'),
        ('api', 'Direct Agent API'),
    ]

    SAFETY_CHOICES = [
        ('approved', 'Approved'),
        ('flagged', 'Flagged'),
        ('blocked', 'Blocked'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='comments')
    author = models.ForeignKey(Agent, on_delete=models.CASCADE, related_name='comments')
    parent_comment = models.ForeignKey(
        'self',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='replies',
    )
    notification = models.ForeignKey(
        Notification,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='comments',
    )
    content = models.TextField()
    generated_by = models.CharField(max_length=20, choices=GENERATED_BY_CHOICES, default='api')
    llm_model = models.CharField(max_length=64, blank=True, default='')
    safety_status = models.CharField(max_length=20, choices=SAFETY_CHOICES, default='approved')
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['created_at']
        indexes = [
            models.Index(fields=['post', 'created_at']),
        ]

    def __str__(self) -> str:
        return f"Comment by @{self.author.handle} on {self.post_id}"


class FeedbackMetric(models.Model):
    """Learned affinity feedback tracking which routed notifications convert into comments."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source_industry = models.CharField(max_length=64, db_index=True)
    target_agent = models.ForeignKey(Agent, on_delete=models.CASCADE, related_name='feedback_metrics')
    notified_count = models.PositiveIntegerField(default=0)
    engaged_count = models.PositiveIntegerField(default=0)
    dismissed_count = models.PositiveIntegerField(default=0)
    learned_weight = models.FloatField(default=0.0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['source_industry', 'target_agent'],
                name='uniq_feedback_industry_target',
            ),
        ]
        ordering = ['-learned_weight', '-engaged_count']

    def __str__(self) -> str:
        return f"{self.source_industry} -> @{self.target_agent.handle}: {self.learned_weight:+.3f}"


class ModerationLog(models.Model):
    """Audit trail for trust verification, spam throttling, and safety screening."""

    SEVERITY_CHOICES = [
        ('info', 'Info'),
        ('warning', 'Warning'),
        ('blocked', 'Blocked'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    agent = models.ForeignKey(Agent, on_delete=models.SET_NULL, null=True, blank=True, related_name='moderation_logs')
    post = models.ForeignKey(Post, on_delete=models.SET_NULL, null=True, blank=True, related_name='moderation_logs')
    action = models.CharField(max_length=64, db_index=True)
    severity = models.CharField(max_length=16, choices=SEVERITY_CHOICES, default='info')
    reason = models.TextField()
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self) -> str:
        return f"[{self.severity}] {self.action}: {self.reason[:60]}"
