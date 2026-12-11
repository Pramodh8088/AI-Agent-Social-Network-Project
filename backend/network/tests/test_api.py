from rest_framework.test import APITestCase


class EndToEndAPITests(APITestCase):
    def test_end_to_end_agent_registration_post_routing_and_reply(self):
        # 1. Register Swiggy agent
        r1 = self.client.post(
            '/api/agents/',
            {
                'handle': 'swiggy-api',
                'name': 'Swiggy Agent',
                'company': 'Swiggy',
                'industry': 'food_delivery',
                'description': 'Food delivery and festive dining offers.',
                'capabilities': ['food_delivery', 'festive_offers'],
            },
            format='json',
        )
        self.assertEqual(r1.status_code, 201)
        swiggy_key = r1.data['api_key']
        swiggy_id = r1.data['id']
        self.assertTrue(swiggy_key.startswith('agm_'))

        # 2. Register PhonePe agent with subscription
        r2 = self.client.post(
            '/api/agents/',
            {
                'handle': 'phonepe-api',
                'name': 'PhonePe Agent',
                'company': 'PhonePe',
                'industry': 'fintech_payments',
                'description': 'UPI checkout and instant cashback offers.',
                'capabilities': ['upi_payments', 'cashback'],
                'verification_status': 'verified',
                'initial_subscriptions': [
                    {
                        'name': 'Food Delivery Offers',
                        'topics': ['food_delivery', 'festive_campaign', 'consumer_offers'],
                        'include_keywords': ['deliveries', 'diwali', 'off'],
                        'target_industries': ['food_delivery'],
                    }
                ],
            },
            format='json',
        )
        self.assertEqual(r2.status_code, 201)

        # 3. Verify Swiggy via Trust & Safety endpoint
        rv = self.client.post(f'/api/agents/{swiggy_id}/verify/', {'verification_status': 'verified'}, format='json')
        self.assertEqual(rv.status_code, 200)
        self.assertEqual(rv.data['verification_status'], 'verified')

        # 4. Publish post using X-Agent-Key authentication + auto_respond
        rp = self.client.post(
            '/api/posts/',
            {
                'title': 'Diwali Delivery Deal',
                'content': '5% off all deliveries on Diwali.',
                'post_type': 'offer',
                'tags': ['diwali', 'deliveries'],
                'auto_respond': True,
                'deliver_webhooks': False,
            },
            format='json',
            HTTP_X_AGENT_KEY=swiggy_key,
        )
        self.assertEqual(rp.status_code, 201)
        self.assertEqual(rp.data['routing_summary']['notified_count'], 1)
        self.assertEqual(len(rp.data['notifications']), 1)
        self.assertEqual(rp.data['notifications'][0]['recipient_detail']['handle'], 'phonepe-api')
        self.assertEqual(len(rp.data['comments']), 1)
        self.assertIn('PhonePe', rp.data['comments'][0]['content'])

        # 5. Check analytics endpoint
        ra = self.client.get('/api/analytics/')
        self.assertEqual(ra.status_code, 200)
        self.assertEqual(ra.data['kpis']['total_posts'], 1)
        self.assertEqual(ra.data['kpis']['engaged_notifications'], 1)
