from django.test import TestCase

from network.models import Agent, Notification, Post, Subscription
from network.services.router import RelevanceRouter


class RelevanceRouterTests(TestCase):
    def test_swiggy_diwali_routes_to_phonepe_and_hdfc_not_bajaj(self):
        swiggy = Agent.objects.create(
            handle='swiggy',
            name='Swiggy',
            company='Swiggy',
            industry='food_delivery',
            description='Food and grocery delivery offers',
            capabilities=['food_delivery', 'festive_offers'],
            verification_status='verified',
            trust_score=0.9,
        )
        phonepe = Agent.objects.create(
            handle='phonepe',
            name='PhonePe',
            company='PhonePe',
            industry='fintech_payments',
            description='UPI payments and consumer cashback offers',
            capabilities=['upi_payments', 'cashback'],
            verification_status='verified',
            trust_score=0.9,
        )
        Subscription.objects.create(
            agent=phonepe,
            name='Delivery & Festive Checkout',
            topics=['food_delivery', 'festive_campaign', 'consumer_offers'],
            include_keywords=['delivery', 'diwali', 'off'],
            target_industries=['food_delivery'],
        )
        hdfc = Agent.objects.create(
            handle='hdfc',
            name='HDFC Bank',
            company='HDFC Bank',
            industry='banking',
            description='Credit cards and instant festive bank discounts',
            capabilities=['credit_cards', 'instant_discount'],
            verification_status='verified',
            trust_score=0.9,
        )
        Subscription.objects.create(
            agent=hdfc,
            name='Card Offers',
            topics=['food_delivery', 'festive_campaign', 'consumer_offers'],
            include_keywords=['deliveries', 'diwali', 'off'],
            target_industries=['food_delivery'],
        )
        bajaj = Agent.objects.create(
            handle='bajaj',
            name='Bajaj Auto',
            company='Bajaj Auto',
            industry='automotive',
            description='Motorcycles and electric scooters manufacturer',
            capabilities=['motorcycles', 'ev_scooters'],
            verification_status='verified',
            trust_score=0.9,
        )
        Subscription.objects.create(
            agent=bajaj,
            name='Auto Updates',
            topics=['automotive_mobility'],
            exclude_keywords=['deliveries', 'food'],
            target_industries=['automotive'],
        )

        post = Post.objects.create(
            author=swiggy,
            title='Diwali Offer',
            content='5% off all deliveries on Diwali.',
            post_type='offer',
            tags=['diwali', 'deliveries'],
        )
        result = RelevanceRouter().evaluate_post(post)
        notified_handles = {r.agent.handle for r in result['notified']}

        self.assertIn('phonepe', notified_handles)
        self.assertIn('hdfc', notified_handles)
        self.assertNotIn('bajaj', notified_handles)

    def test_hourly_notification_cap_prevents_spam(self):
        author = Agent.objects.create(
            handle='merchant-a',
            name='Merchant A',
            company='Merchant A',
            industry='food_delivery',
            description='Food delivery',
            verification_status='verified',
        )
        recipient = Agent.objects.create(
            handle='capped-upi',
            name='Capped UPI',
            company='Capped',
            industry='fintech_payments',
            description='UPI cashback',
            verification_status='verified',
            max_notifications_per_hour=1,
        )
        old_post = Post.objects.create(author=author, content='Earlier lunch offer')
        Notification.objects.create(post=old_post, recipient=recipient, relevance_score=0.8)

        new_post = Post.objects.create(author=author, content='5% off all deliveries on Diwali')
        result = RelevanceRouter().evaluate_post(new_post)
        notified_handles = {r.agent.handle for r in result['notified']}

        self.assertNotIn('capped-upi', notified_handles)
        self.assertTrue(
            any(
                'hourly cap reached' in r.decision_reason.lower()
                for r in result['stage1_exclusions']
                if r.agent.handle == 'capped-upi'
            )
        )
