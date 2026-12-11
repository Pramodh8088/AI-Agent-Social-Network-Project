from django.test import TestCase

from network.models import Agent, FeedbackMetric, Notification, Post
from network.services.feedback import record_notification_outcome, record_notification_sent


class FeedbackLoopTests(TestCase):
    def test_feedback_loop_boosts_engaged_and_penalizes_dismissed(self):
        swiggy = Agent.objects.create(
            handle='swiggy-fb',
            name='Swiggy',
            company='Swiggy',
            industry='food_delivery',
            description='Delivery',
        )
        phonepe = Agent.objects.create(
            handle='phonepe-fb',
            name='PhonePe',
            company='PhonePe',
            industry='fintech_payments',
            description='UPI',
        )
        bajaj = Agent.objects.create(
            handle='bajaj-fb',
            name='Bajaj',
            company='Bajaj',
            industry='automotive',
            description='Auto',
        )

        for i in range(4):
            p = Post.objects.create(author=swiggy, content=f'Delivery offer {i}')
            n1 = Notification.objects.create(post=p, recipient=phonepe, relevance_score=0.8)
            record_notification_sent('food_delivery', phonepe)
            record_notification_outcome(n1, 'engaged')

            n2 = Notification.objects.create(post=p, recipient=bajaj, relevance_score=0.4)
            record_notification_sent('food_delivery', bajaj)
            record_notification_outcome(n2, 'dismissed')

        pos_metric = FeedbackMetric.objects.get(source_industry='food_delivery', target_agent=phonepe)
        neg_metric = FeedbackMetric.objects.get(source_industry='food_delivery', target_agent=bajaj)

        self.assertGreater(pos_metric.learned_weight, 0.05)
        self.assertLess(neg_metric.learned_weight, -0.10)
