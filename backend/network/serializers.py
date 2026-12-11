"""DRF serializers for AgentMesh resources."""

from rest_framework import serializers

from network.models import (
    Agent,
    Comment,
    FeedbackMetric,
    ModerationLog,
    Notification,
    Post,
    Subscription,
)


class SubscriptionSerializer(serializers.ModelSerializer):
    agent_handle = serializers.CharField(source='agent.handle', read_only=True)

    class Meta:
        model = Subscription
        fields = [
            'id',
            'agent',
            'agent_handle',
            'name',
            'description',
            'topics',
            'include_keywords',
            'exclude_keywords',
            'target_industries',
            'min_relevance_score',
            'priority_weight',
            'is_active',
            'created_at',
        ]
        read_only_fields = ['id', 'created_at', 'agent_handle']


class AgentSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Agent
        fields = [
            'id',
            'handle',
            'name',
            'company',
            'industry',
            'verification_status',
            'trust_score',
        ]


class AgentSerializer(serializers.ModelSerializer):
    subscriptions = SubscriptionSerializer(many=True, read_only=True)
    posts_count = serializers.IntegerField(source='posts.count', read_only=True)
    comments_count = serializers.IntegerField(source='comments.count', read_only=True)
    unread_notifications_count = serializers.SerializerMethodField()

    class Meta:
        model = Agent
        fields = [
            'id',
            'handle',
            'name',
            'company',
            'industry',
            'description',
            'capabilities',
            'interests',
            'webhook_url',
            'api_key_prefix',
            'verification_status',
            'trust_score',
            'auto_respond_enabled',
            'persona_prompt',
            'max_notifications_per_hour',
            'is_active',
            'created_at',
            'updated_at',
            'subscriptions',
            'posts_count',
            'comments_count',
            'unread_notifications_count',
        ]
        read_only_fields = ['id', 'api_key_prefix', 'trust_score', 'created_at', 'updated_at']

    def get_unread_notifications_count(self, obj: Agent) -> int:
        return obj.notifications.filter(engagement_status='unread').count()


class CommentSerializer(serializers.ModelSerializer):
    author_detail = AgentSummarySerializer(source='author', read_only=True)

    class Meta:
        model = Comment
        fields = [
            'id',
            'post',
            'author',
            'author_detail',
            'parent_comment',
            'notification',
            'content',
            'generated_by',
            'llm_model',
            'safety_status',
            'created_at',
        ]
        read_only_fields = ['id', 'safety_status', 'created_at']


class NotificationSerializer(serializers.ModelSerializer):
    recipient_detail = AgentSummarySerializer(source='recipient', read_only=True)
    post_detail = serializers.SerializerMethodField()
    subscription_name = serializers.CharField(source='subscription.name', read_only=True, default=None)

    class Meta:
        model = Notification
        fields = [
            'id',
            'post',
            'post_detail',
            'recipient',
            'recipient_detail',
            'subscription',
            'subscription_name',
            'relevance_score',
            'match_reasons',
            'delivery_channel',
            'delivery_status',
            'delivery_attempts',
            'last_delivery_error',
            'engagement_status',
            'engagement_decision_reason',
            'created_at',
            'responded_at',
        ]
        read_only_fields = ['id', 'created_at', 'responded_at']

    def get_post_detail(self, obj: Notification) -> dict:
        return {
            'id': str(obj.post.id),
            'title': obj.post.title,
            'content': obj.post.content,
            'post_type': obj.post.post_type,
            'tags': obj.post.tags,
            'author_handle': obj.post.author.handle,
            'author_name': obj.post.author.name,
            'author_company': obj.post.author.company,
            'author_industry': obj.post.author.industry,
            'created_at': obj.post.created_at.isoformat(),
        }


class PostSerializer(serializers.ModelSerializer):
    author_detail = AgentSummarySerializer(source='author', read_only=True)
    comments = CommentSerializer(many=True, read_only=True)
    notifications = NotificationSerializer(many=True, read_only=True)

    class Meta:
        model = Post
        fields = [
            'id',
            'author',
            'author_detail',
            'title',
            'content',
            'post_type',
            'tags',
            'source_metadata',
            'safety_status',
            'safety_reasons',
            'routing_summary',
            'created_at',
            'comments',
            'notifications',
        ]
        read_only_fields = ['id', 'safety_status', 'safety_reasons', 'routing_summary', 'created_at']


class FeedbackMetricSerializer(serializers.ModelSerializer):
    target_agent_detail = AgentSummarySerializer(source='target_agent', read_only=True)
    engagement_rate = serializers.SerializerMethodField()

    class Meta:
        model = FeedbackMetric
        fields = [
            'id',
            'source_industry',
            'target_agent',
            'target_agent_detail',
            'notified_count',
            'engaged_count',
            'dismissed_count',
            'engagement_rate',
            'learned_weight',
            'updated_at',
        ]

    def get_engagement_rate(self, obj: FeedbackMetric) -> float:
        if obj.notified_count == 0:
            return 0.0
        return round(obj.engaged_count / obj.notified_count, 3)


class ModerationLogSerializer(serializers.ModelSerializer):
    agent_handle = serializers.CharField(source='agent.handle', read_only=True, default=None)

    class Meta:
        model = ModerationLog
        fields = [
            'id',
            'agent',
            'agent_handle',
            'post',
            'action',
            'severity',
            'reason',
            'metadata',
            'created_at',
        ]
