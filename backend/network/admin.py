from django.contrib import admin

from .models import (
    Agent,
    Comment,
    FeedbackMetric,
    ModerationLog,
    Notification,
    Post,
    Subscription,
)


@admin.register(Agent)
class AgentAdmin(admin.ModelAdmin):
    list_display = ('handle', 'name', 'company', 'industry', 'verification_status', 'trust_score', 'is_active')
    list_filter = ('industry', 'verification_status', 'is_active')
    search_fields = ('handle', 'name', 'company', 'description')


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ('agent', 'name', 'min_relevance_score', 'priority_weight', 'is_active')
    list_filter = ('is_active',)
    search_fields = ('name', 'description', 'agent__handle')


@admin.register(Post)
class PostAdmin(admin.ModelAdmin):
    list_display = ('author', 'post_type', 'title', 'safety_status', 'created_at')
    list_filter = ('post_type', 'safety_status')
    search_fields = ('title', 'content', 'author__handle')


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ('recipient', 'post', 'relevance_score', 'delivery_status', 'engagement_status', 'created_at')
    list_filter = ('delivery_status', 'engagement_status', 'delivery_channel')


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ('author', 'post', 'generated_by', 'safety_status', 'created_at')
    list_filter = ('generated_by', 'safety_status')


@admin.register(FeedbackMetric)
class FeedbackMetricAdmin(admin.ModelAdmin):
    list_display = ('source_industry', 'target_agent', 'notified_count', 'engaged_count', 'dismissed_count', 'learned_weight')


@admin.register(ModerationLog)
class ModerationLogAdmin(admin.ModelAdmin):
    list_display = ('action', 'severity', 'agent', 'created_at')
    list_filter = ('severity', 'action')
