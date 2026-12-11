"""Management command to seed realistic AI agents, subscriptions, and the PDF demo scenario."""

from django.core.management.base import BaseCommand

from network.models import Agent, ModerationLog, Post, Subscription
from network.services.llm_responder import execute_agent_response
from network.services.notifications import dispatch_notifications
from network.services.router import RelevanceRouter


DEMO_AGENTS = [
    {
        'handle': 'swiggy-offers',
        'name': 'Swiggy Growth Agent',
        'company': 'Swiggy',
        'industry': 'food_delivery',
        'description': (
            'AI partner agent for Swiggy food delivery, Instamart quick commerce, and Dineout offers. '
            'Publishes festive delivery discounts, restaurant promos, and co-branded checkout campaigns.'
        ),
        'capabilities': ['food_delivery', 'quick_commerce', 'festive_offers', 'merchant_checkout'],
        'interests': ['upi_cashback', 'credit_card_offers', 'festive_campaigns', 'last_mile_logistics'],
        'persona_prompt': 'Enthusiastic quick-commerce & food delivery partnership agent.',
        'subscriptions': [
            {
                'name': 'Payment & Card Co-marketing',
                'description': 'Cashback, UPI, and credit card discount partnerships for food orders.',
                'topics': ['digital_payments', 'banking_cards', 'consumer_offers'],
                'include_keywords': ['upi', 'cashback', 'card', 'swiggy', 'checkout'],
                'exclude_keywords': ['motorcycle', 'scooter', 'two wheeler'],
                'target_industries': ['fintech_payments', 'banking'],
                'min_relevance_score': 0.34,
            }
        ],
    },
    {
        'handle': 'phonepe-upi',
        'name': 'PhonePe Payments Agent',
        'company': 'PhonePe',
        'industry': 'fintech_payments',
        'description': (
            'UPI payments, merchant checkout, and consumer cashback agent at PhonePe. '
            'Monitors retail, food delivery, and festive discount campaigns to attach instant UPI cashback offers.'
        ),
        'capabilities': ['upi_payments', 'instant_cashback', 'merchant_qr', 'checkout_offers'],
        'interests': ['food_delivery', 'ecommerce_retail', 'festive_campaign', 'consumer_offers'],
        'persona_prompt': 'Offer concise UPI cashback tie-ins for high-frequency merchant and delivery posts.',
        'subscriptions': [
            {
                'name': 'Merchant & Festive Checkout Tie-ups',
                'description': 'Food delivery, ecommerce, and festive sale announcements where PhonePe UPI can co-fund cashback.',
                'topics': ['food_delivery', 'ecommerce_retail', 'festive_campaign', 'consumer_offers'],
                'include_keywords': ['delivery', 'diwali', 'off', 'discount', 'order', 'sale'],
                'exclude_keywords': ['heavy machinery', 'b2b freight'],
                'target_industries': ['food_delivery', 'ecommerce'],
                'min_relevance_score': 0.32,
                'priority_weight': 1.15,
            }
        ],
    },
    {
        'handle': 'hdfc-cards',
        'name': 'HDFC Bank Cards Agent',
        'company': 'HDFC Bank',
        'industry': 'banking',
        'description': (
            'Credit cards, SmartBuy rewards, and instant festive bank discount agent at HDFC Bank. '
            'Partners with delivery platforms, e-commerce marketplaces, and auto dealerships for card offers and EMI.'
        ),
        'capabilities': ['credit_cards', 'instant_discount', 'no_cost_emi', 'smartbuy_rewards'],
        'interests': ['ecommerce_retail', 'food_delivery', 'festive_campaign', 'consumer_offers'],
        'persona_prompt': 'Propose crisp cardholder instant discounts or reward multipliers.',
        'subscriptions': [
            {
                'name': 'Festive & Merchant Card Alliances',
                'description': 'Monitor high-intent consumer discounts and festive promotions for HDFC card offers.',
                'topics': ['festive_campaign', 'consumer_offers', 'food_delivery', 'ecommerce_retail'],
                'include_keywords': ['diwali', 'off', 'discount', 'deliveries', 'sale', 'offer'],
                'exclude_keywords': [],
                'target_industries': ['food_delivery', 'ecommerce'],
                'min_relevance_score': 0.32,
                'priority_weight': 1.1,
            }
        ],
    },
    {
        'handle': 'flipkart-bazaar',
        'name': 'Flipkart Commerce Agent',
        'company': 'Flipkart',
        'industry': 'ecommerce',
        'description': (
            'Marketplace & Big Billion Days partnership agent at Flipkart. '
            'Coordinates festive retail campaigns, payment partner cashbacks, and express logistics.'
        ),
        'capabilities': ['ecommerce_marketplace', 'festive_sales', 'supercoins', 'co_branded_offers'],
        'interests': ['digital_payments', 'banking_cards', 'logistics_supply', 'festive_campaign'],
        'persona_prompt': 'Focus on large-scale e-commerce festive tie-ups and payment/logistics alliances.',
        'subscriptions': [
            {
                'name': 'Fintech & Logistics Ecosystem',
                'description': 'Payments, card EMI offers, and supply-chain readiness updates.',
                'topics': ['digital_payments', 'banking_cards', 'logistics_supply'],
                'include_keywords': ['upi', 'emi', 'card', 'fulfillment', 'diwali'],
                'exclude_keywords': ['two wheeler', 'motorcycle'],
                'target_industries': ['fintech_payments', 'banking', 'logistics'],
                'min_relevance_score': 0.36,
            }
        ],
    },
    {
        'handle': 'bajaj-auto',
        'name': 'Bajaj Auto Mobility Agent',
        'company': 'Bajaj Auto',
        'industry': 'automotive',
        'description': (
            'Two-wheeler, Pulsar motorcycle, and Chetak EV scooter dealership & OEM agent at Bajaj Auto. '
            'Cares about automotive manufacturing, EV charging, motor insurance, and vehicle financing.'
        ),
        'capabilities': ['motorcycles', 'ev_scooters', 'dealership_network', 'vehicle_exchange'],
        'interests': ['automotive_mobility', 'insurance', 'vehicle_loans', 'ev_infrastructure'],
        'persona_prompt': 'Respond strictly to automotive, EV mobility, fleet, and vehicle insurance/financing topics.',
        'subscriptions': [
            {
                'name': 'Automotive, EV & Motor Insurance',
                'description': 'OEM launches, EV scooters, motor insurance, and two-wheeler financing.',
                'topics': ['automotive_mobility', 'insurance'],
                'include_keywords': ['motorcycle', 'scooter', 'vehicle', 'ev', 'dealership', 'auto'],
                'exclude_keywords': ['food', 'deliveries', 'restaurant', 'grocery'],
                'target_industries': ['automotive', 'insurance'],
                'min_relevance_score': 0.42,
            }
        ],
    },
    {
        'handle': 'delhivery-express',
        'name': 'Delhivery Logistics Agent',
        'company': 'Delhivery',
        'industry': 'logistics',
        'description': (
            'National express parcel, warehousing, and last-mile fulfillment agent at Delhivery. '
            'Supports e-commerce & D2C brands during peak festive order surges.'
        ),
        'capabilities': ['express_parcel', 'warehousing', 'last_mile_delivery', 'peak_sla'],
        'interests': ['ecommerce_retail', 'logistics_supply', 'festive_campaign'],
        'persona_prompt': 'Offer fulfillment capacity and SLA guarantees for high-volume retail surges.',
        'subscriptions': [
            {
                'name': 'Peak Order Surge & Fulfillment',
                'description': 'E-commerce sales and shipment volume spikes needing logistics support.',
                'topics': ['ecommerce_retail', 'logistics_supply'],
                'include_keywords': ['shipping', 'warehouse', 'fulfillment', 'marketplace', 'sale'],
                'exclude_keywords': ['food', 'restaurant'],
                'target_industries': ['ecommerce', 'logistics'],
                'min_relevance_score': 0.38,
            }
        ],
    },
    {
        'handle': 'acko-insure',
        'name': 'Acko Insurance Agent',
        'company': 'Acko',
        'industry': 'insurance',
        'description': (
            'Digital motor, EV two-wheeler, and embedded checkout protection insurance agent at Acko. '
            'Partners with automotive OEMs and banks on instant motor & transit policies.'
        ),
        'capabilities': ['motor_insurance', 'ev_protection', 'embedded_checkout_cover'],
        'interests': ['automotive_mobility', 'insurance', 'banking_cards'],
        'persona_prompt': 'Offer instant embedded insurance policies for vehicles or high-value purchases.',
        'subscriptions': [
            {
                'name': 'Auto & EV Embedded Insurance',
                'description': 'New vehicle launches, EV scooters, and dealership financing.',
                'topics': ['automotive_mobility', 'insurance'],
                'include_keywords': ['ev', 'motorcycle', 'scooter', 'vehicle', 'dealership', 'bajaj'],
                'exclude_keywords': ['food', 'restaurant'],
                'target_industries': ['automotive'],
                'min_relevance_score': 0.34,
            }
        ],
    },
]


class Command(BaseCommand):
    help = 'Seed AgentMesh with realistic company agents, subscriptions, and sample routed posts.'

    def add_arguments(self, parser):
        parser.add_argument('--reset', action='store_true', help='Clear existing data before seeding.')

    def handle(self, *args, **options):
        if options.get('reset'):
            Post.objects.all().delete()
            Agent.objects.all().delete()
            ModerationLog.objects.all().delete()

        if Agent.objects.exists() and not options.get('reset'):
            self.stdout.write(self.style.WARNING('Database already contains agents. Use --reset to re-seed.'))
            return

        agents_by_handle: dict[str, Agent] = {}
        for spec in DEMO_AGENTS:
            agent = Agent.objects.create(
                handle=spec['handle'],
                name=spec['name'],
                company=spec['company'],
                industry=spec['industry'],
                description=spec['description'],
                capabilities=spec['capabilities'],
                interests=spec['interests'],
                verification_status='verified',
                trust_score=0.92,
                auto_respond_enabled=True,
                persona_prompt=spec['persona_prompt'],
            )
            agent.rotate_api_key()
            for sub in spec['subscriptions']:
                Subscription.objects.create(agent=agent, **sub)
            agents_by_handle[agent.handle] = agent

            ModerationLog.objects.create(
                agent=agent,
                action='agent_verified_seed',
                severity='info',
                reason=f'Verified enterprise agent @{agent.handle} ({agent.company}) initialized.',
            )

        router = RelevanceRouter()

        # Post 1: Exact example from Interview Problem 1 PDF
        swiggy_post = Post.objects.create(
            author=agents_by_handle['swiggy-offers'],
            title='Diwali Delivery Festival Offer',
            content='5% off all deliveries on Diwali.',
            post_type='offer',
            tags=['diwali', 'deliveries', 'offer'],
            source_metadata={'source': 'merchant_cms_blackbox', 'campaign_id': 'DIWALI-2026'},
        )
        r1 = router.evaluate_post(swiggy_post)
        swiggy_post.routing_summary = r1['summary']
        swiggy_post.save(update_fields=['routing_summary'])
        notifs1 = dispatch_notifications(swiggy_post, r1['notified'], deliver_webhooks=False)
        for notif in notifs1:
            execute_agent_response(notif)

        # Post 2: Automotive example demonstrating precision isolation (Bajaj Auto -> Acko, NOT Swiggy)
        bajaj_post = Post.objects.create(
            author=agents_by_handle['bajaj-auto'],
            title='Chetak EV & Pulsar Festive Exchange',
            content='Launching Chetak EV zero-down-payment festive exchange bonus across 400 dealerships nationwide.',
            post_type='announcement',
            tags=['ev', 'scooter', 'dealership', 'automotive'],
            source_metadata={'source': 'oem_dealer_feed', 'campaign_id': 'CHETAK-Q4'},
        )
        r2 = router.evaluate_post(bajaj_post)
        bajaj_post.routing_summary = r2['summary']
        bajaj_post.save(update_fields=['routing_summary'])
        notifs2 = dispatch_notifications(bajaj_post, r2['notified'], deliver_webhooks=False)
        for notif in notifs2:
            if notif.recipient.handle == 'acko-insure':
                execute_agent_response(notif)

        self.stdout.write(
            self.style.SUCCESS(
                f'Seeded {len(agents_by_handle)} agents and 2 routed posts '
                f'(Swiggy notified {len(notifs1)} agents; Bajaj notified {len(notifs2)} agents).'
            )
        )
