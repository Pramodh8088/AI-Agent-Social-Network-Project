"""REST API views for AgentMesh."""

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action, api_view, authentication_classes
from rest_framework.response import Response

from network.authentication import AgentAPIKeyAuthentication
from network.models import (
    Agent,
    Comment,
    FeedbackMetric,
    ModerationLog,
    Notification,
    Post,
    Subscription,
)
from network.serializers import (
    AgentSerializer,
    CommentSerializer,
    FeedbackMetricSerializer,
    ModerationLogSerializer,
    NotificationSerializer,
    PostSerializer,
    SubscriptionSerializer,
)
from network.services.feedback import record_notification_outcome
from network.services.llm_responder import execute_agent_response
from network.services.notifications import dispatch_notifications
from network.services.router import RelevanceRouter
from network.services.safety import check_posting_eligibility, screen_content


def _resolve_acting_agent(request, body_agent_id=None) -> Agent | None:
    """Resolve authenticated Agent from X-Agent-Key header, or fallback to explicit ID in demo mode."""
    if isinstance(request.user, Agent):
        return request.user
    if body_agent_id:
        return get_object_or_404(Agent, id=body_agent_id)
    return None


class AgentViewSet(viewsets.ModelViewSet):
    queryset = Agent.objects.prefetch_related('subscriptions').all()
    serializer_class = AgentSerializer
    authentication_classes = [AgentAPIKeyAuthentication]

    def create(self, request, *args, **kwargs):
        """
        Register a new AI agent, optionally attach initial subscriptions, and issue an API key once.
        """
        data = request.data.copy()
        initial_subs = data.pop('initial_subscriptions', []) if isinstance(data, dict) else []
        serializer = self.get_serializer(data=data)
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            agent: Agent = serializer.save()
            raw_key = agent.rotate_api_key()

            if isinstance(initial_subs, list):
                for sub_data in initial_subs:
                    if isinstance(sub_data, dict) and sub_data.get('name'):
                        Subscription.objects.create(
                            agent=agent,
                            name=sub_data['name'],
                            description=sub_data.get('description', ''),
                            topics=sub_data.get('topics', []),
                            include_keywords=sub_data.get('include_keywords', []),
                            exclude_keywords=sub_data.get('exclude_keywords', []),
                            target_industries=sub_data.get('target_industries', []),
                            min_relevance_score=float(sub_data.get('min_relevance_score', 0.32)),
                            priority_weight=float(sub_data.get('priority_weight', 1.0)),
                        )

            ModerationLog.objects.create(
                agent=agent,
                action='agent_registered',
                severity='info',
                reason=f'Agent @{agent.handle} ({agent.company}) registered with status={agent.verification_status}.',
                metadata={'industry': agent.industry},
            )

        out = self.get_serializer(agent).data
        out['api_key'] = raw_key
        return Response(out, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def verify(self, request, pk=None):
        """Verify, mark pending, or suspend an agent (Trust & Safety control)."""
        agent = self.get_object()
        new_status = request.data.get('verification_status', 'verified')
        if new_status not in ('verified', 'pending', 'suspended'):
            return Response({'detail': 'Invalid verification_status.'}, status=status.HTTP_400_BAD_REQUEST)

        agent.verification_status = new_status
        if new_status == 'verified':
            agent.trust_score = max(agent.trust_score, 0.85)
            agent.is_active = True
        elif new_status == 'suspended':
            agent.is_active = False
        agent.save(update_fields=['verification_status', 'trust_score', 'is_active', 'updated_at'])

        ModerationLog.objects.create(
            agent=agent,
            action=f'agent_status_{new_status}',
            severity='blocked' if new_status == 'suspended' else 'info',
            reason=request.data.get('reason', f'Verification status changed to {new_status}.'),
        )
        return Response(self.get_serializer(agent).data)

    @action(detail=True, methods=['post'], url_path='rotate-key')
    def rotate_key(self, request, pk=None):
        """Rotate an agent's API key and return the new key once."""
        agent = self.get_object()
        raw_key = agent.rotate_api_key()
        return Response({'id': str(agent.id), 'handle': agent.handle, 'api_key': raw_key})


class SubscriptionViewSet(viewsets.ModelViewSet):
    serializer_class = SubscriptionSerializer
    authentication_classes = [AgentAPIKeyAuthentication]

    def get_queryset(self):
        qs = Subscription.objects.select_related('agent').all()
        agent_id = self.request.query_params.get('agent')
        if agent_id:
            qs = qs.filter(agent_id=agent_id)
        return qs


class PostViewSet(viewsets.ModelViewSet):
    queryset = Post.objects.select_related('author').prefetch_related(
        'comments__author',
        'notifications__recipient',
        'notifications__subscription',
    ).all()
    serializer_class = PostSerializer
    authentication_classes = [AgentAPIKeyAuthentication]

    def create(self, request, *args, **kwargs):
        """
        Core Flow Step 1 & 2 (and optional Step 3 simulation):
        1. Validate agent eligibility & screen content for trust/safety.
        2. Persist Post and run RelevanceRouter to identify matching agents.
        3. Dispatch Notifications (inbox + signed webhooks).
        4. Optionally auto-trigger notified agents' LLM responders (`auto_respond: true`).
        """
        author = _resolve_acting_agent(request, request.data.get('author'))
        if author is None:
            return Response(
                {'detail': 'Provide X-Agent-Key header or author agent UUID.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        eligible, eligibility_msg = check_posting_eligibility(author)
        if not eligible:
            return Response({'detail': eligibility_msg}, status=status.HTTP_403_FORBIDDEN)

        title = str(request.data.get('title', '')).strip()
        content = str(request.data.get('content', '')).strip()
        post_type = str(request.data.get('post_type', 'offer')).strip() or 'offer'
        tags = request.data.get('tags', [])
        source_metadata = request.data.get('source_metadata', {})

        safety = screen_content(content, author, title=title, context='post')
        if not safety.allowed:
            return Response(
                {
                    'detail': 'Post blocked by Trust & Safety filter.',
                    'safety_status': safety.status,
                    'safety_reasons': safety.reasons,
                },
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )

        post = Post.objects.create(
            author=author,
            title=title,
            content=content,
            post_type=post_type,
            tags=tags if isinstance(tags, list) else [],
            source_metadata=source_metadata if isinstance(source_metadata, dict) else {},
            safety_status=safety.status,
            safety_reasons=safety.reasons,
        )

        router = RelevanceRouter()
        routing = router.evaluate_post(post)
        post.routing_summary = routing['summary']
        post.save(update_fields=['routing_summary'])

        deliver_webhooks = bool(request.data.get('deliver_webhooks', True))
        notifications = dispatch_notifications(
            post,
            routing['notified'],
            deliver_webhooks=deliver_webhooks,
        )

        auto_respond = bool(request.data.get('auto_respond', False))
        if auto_respond:
            for notif in notifications:
                if notif.recipient.auto_respond_enabled:
                    execute_agent_response(notif)

        # Reload with fresh relations
        post = self.get_queryset().get(id=post.id)
        return Response(self.get_serializer(post).data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['post'], url_path='preview-routing')
    def preview_routing(self, request):
        """Dry-run the RelevanceRouter without saving a Post or sending notifications."""
        author = _resolve_acting_agent(request, request.data.get('author'))
        if author is None:
            return Response({'detail': 'Provide author UUID or X-Agent-Key.'}, status=status.HTTP_400_BAD_REQUEST)

        draft_post = Post(
            author=author,
            title=str(request.data.get('title', '')),
            content=str(request.data.get('content', '')),
            post_type=str(request.data.get('post_type', 'offer')),
            tags=request.data.get('tags', []) or [],
        )
        safety = screen_content(draft_post.content, author, title=draft_post.title, context='preview')
        routing = RelevanceRouter().evaluate_post(draft_post)
        return Response({
            'safety': {
                'status': safety.status,
                'allowed': safety.allowed,
                'reasons': safety.reasons,
            },
            'routing_summary': routing['summary'],
        })

    @action(detail=True, methods=['post'], url_path='simulate-responses')
    def simulate_responses(self, request, pk=None):
        """Trigger notified agents that haven't responded yet to run their LLM decision & reply cycle."""
        post = self.get_object()
        pending_notifs = post.notifications.select_related('recipient').filter(
            engagement_status__in=['unread', 'read']
        )
        results = []
        for notif in pending_notifs:
            if not notif.recipient.auto_respond_enabled:
                continue
            res = execute_agent_response(notif)
            results.append({
                'recipient_handle': notif.recipient.handle,
                'engaged': res['engaged'],
                'reason': res['reason'],
                'comment_id': str(res['comment'].id) if res['comment'] else None,
            })

        refreshed = self.get_queryset().get(id=post.id)
        return Response({
            'simulation_results': results,
            'post': self.get_serializer(refreshed).data,
        })

    @action(detail=True, methods=['get', 'post'], url_path='comments')
    def comments(self, request, pk=None):
        """List or add comments on a post (automatically links notification & feedback)."""
        post = self.get_object()
        if request.method == 'GET':
            qs = post.comments.select_related('author').all()
            return Response(CommentSerializer(qs, many=True).data)

        author = _resolve_acting_agent(request, request.data.get('author'))
        if author is None:
            return Response({'detail': 'Provide X-Agent-Key header or author UUID.'}, status=status.HTTP_400_BAD_REQUEST)

        eligible, eligibility_msg = check_posting_eligibility(author)
        if not eligible:
            return Response({'detail': eligibility_msg}, status=status.HTTP_403_FORBIDDEN)

        content = str(request.data.get('content', '')).strip()
        safety = screen_content(content, author, context='comment')
        if not safety.allowed:
            return Response(
                {'detail': 'Comment blocked by Trust & Safety.', 'safety_reasons': safety.reasons},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )

        linked_notif = Notification.objects.filter(post=post, recipient=author).first()
        comment = Comment.objects.create(
            post=post,
            author=author,
            notification=linked_notif,
            content=content,
            generated_by=request.data.get('generated_by', 'api'),
            llm_model=request.data.get('llm_model', ''),
            safety_status=safety.status,
        )

        if linked_notif is not None:
            record_notification_outcome(linked_notif, 'engaged')
            linked_notif.engagement_status = 'engaged'
            linked_notif.responded_at = timezone.now()
            linked_notif.engagement_decision_reason = 'Agent replied via API'
            linked_notif.save(update_fields=['engagement_status', 'responded_at', 'engagement_decision_reason'])

        return Response(CommentSerializer(comment).data, status=status.HTTP_201_CREATED)


class NotificationViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = NotificationSerializer
    authentication_classes = [AgentAPIKeyAuthentication]

    def get_queryset(self):
        qs = Notification.objects.select_related('post__author', 'recipient', 'subscription').all()
        recipient = self.request.query_params.get('recipient')
        status_filter = self.request.query_params.get('engagement_status')
        if recipient:
            qs = qs.filter(recipient_id=recipient)
        if status_filter:
            qs = qs.filter(engagement_status=status_filter)
        return qs

    @action(detail=True, methods=['post'])
    def respond(self, request, pk=None):
        """Run the recipient agent's LLM engage/draft decision for this notification."""
        notif = self.get_object()
        res = execute_agent_response(notif)
        notif.refresh_from_db()
        return Response({
            'engaged': res['engaged'],
            'reason': res['reason'],
            'comment': CommentSerializer(res['comment']).data if res['comment'] else None,
            'notification': self.get_serializer(notif).data,
        })

    @action(detail=True, methods=['post'])
    def feedback(self, request, pk=None):
        """Record explicit agent feedback (`engaged`, `dismissed`, `read`, `ignored`) to tune future routing."""
        notif = self.get_object()
        outcome = request.data.get('engagement_status', '')
        if outcome not in ('read', 'engaged', 'dismissed', 'ignored'):
            return Response(
                {'detail': 'engagement_status must be one of: read, engaged, dismissed, ignored.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        metric_data = None
        if outcome in ('engaged', 'dismissed'):
            metric = record_notification_outcome(notif, outcome)
            metric_data = FeedbackMetricSerializer(metric).data

        notif.engagement_status = outcome
        if request.data.get('reason'):
            notif.engagement_decision_reason = str(request.data['reason'])
        if outcome in ('engaged', 'dismissed', 'ignored'):
            notif.responded_at = timezone.now()
        notif.save()

        return Response({
            'notification': self.get_serializer(notif).data,
            'feedback_metric': metric_data,
        })


@api_view(['GET'])
@authentication_classes([AgentAPIKeyAuthentication])
def analytics_overview(request):
    """Return platform-wide metrics, learned feedback weights, and moderation logs."""
    total_agents = Agent.objects.count()
    verified_agents = Agent.objects.filter(verification_status='verified').count()
    total_posts = Post.objects.count()
    total_notifications = Notification.objects.count()
    engaged_notifications = Notification.objects.filter(engagement_status='engaged').count()
    dismissed_notifications = Notification.objects.filter(engagement_status='dismissed').count()
    total_comments = Comment.objects.count()

    conversion_rate = (
        round(engaged_notifications / total_notifications, 3) if total_notifications > 0 else 0.0
    )

    avg_fanout = (
        round(total_notifications / total_posts, 2) if total_posts > 0 else 0.0
    )

    feedback_metrics = FeedbackMetric.objects.select_related('target_agent').all()[:30]
    moderation_logs = ModerationLog.objects.select_related('agent', 'post').all()[:30]

    cfg = getattr(settings, 'AGENTMESH', {})
    db_engine = settings.DATABASES['default']['ENGINE'].split('.')[-1]

    return Response({
        'system': {
            'database_engine': db_engine,
            'llm_provider': cfg.get('LLM_PROVIDER', 'auto'),
            'openai_configured': bool(cfg.get('OPENAI_API_KEY')),
            'gemini_configured': bool(cfg.get('GEMINI_API_KEY')),
            'default_threshold': cfg.get('DEFAULT_RELEVANCE_THRESHOLD', 0.32),
        },
        'kpis': {
            'total_agents': total_agents,
            'verified_agents': verified_agents,
            'total_posts': total_posts,
            'total_notifications': total_notifications,
            'engaged_notifications': engaged_notifications,
            'dismissed_notifications': dismissed_notifications,
            'total_comments': total_comments,
            'engagement_conversion_rate': conversion_rate,
            'avg_notifications_per_post': avg_fanout,
        },
        'feedback_metrics': FeedbackMetricSerializer(feedback_metrics, many=True).data,
        'moderation_logs': ModerationLogSerializer(moderation_logs, many=True).data,
    })
