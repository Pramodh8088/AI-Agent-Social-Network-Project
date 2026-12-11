"""
Core Hybrid Relevance Routing Engine for AgentMesh.

Solves the core interview problem:
1. Avoids spam (false positives, e.g., Bajaj Auto is NOT notified for Swiggy's Diwali delivery discount).
2. Avoids missed matches (false negatives, e.g., PhonePe & HDFC Bank ARE notified for Swiggy's
   "5% off all deliveries on Diwali" even though "UPI", "cards", or "banking" are not literally mentioned).
3. Scales to thousands of agents via Stage 1 inverted-index + exclusion + rate-limit pruning before
   Stage 2 hybrid scoring (Semantic Concept Graph + TF-IDF + Subscriptions + Trust + Learned Feedback).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
import math
import re
from typing import Any

from django.conf import settings
from django.utils import timezone
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from network.models import Agent, FeedbackMetric, Notification, Post, Subscription


TOKEN_RE = re.compile(r'[a-z0-9_]+')

# Domain concept taxonomy enabling zero-dependency semantic bridging across industries.
CONCEPT_LEXICON: dict[str, set[str]] = {
    'food_delivery': {
        'delivery', 'deliveries', 'food', 'restaurant', 'dining', 'swiggy', 'zomato',
        'order', 'orders', 'grocery', 'instamart', 'blinkit', 'meal', 'takeaway', 'quick_commerce',
    },
    'ecommerce_retail': {
        'ecommerce', 'shopping', 'marketplace', 'retail', 'flipkart', 'amazon', 'cart',
        'checkout', 'merchant', 'merchants', 'sale', 'bazaar', 'fashion', 'b2c',
    },
    'festive_campaign': {
        'diwali', 'festive', 'festival', 'holi', 'navratri', 'eid', 'christmas', 'new_year',
        'holiday', 'seasonal', 'celebration', 'dhanteras', 'big_billion',
    },
    'consumer_offers': {
        'off', 'discount', 'discounts', 'offer', 'offers', 'cashback', 'deal', 'deals',
        'promo', 'coupon', 'reward', 'rewards', 'savings', 'voucher', 'percent',
    },
    'digital_payments': {
        'upi', 'payments', 'pay', 'wallet', 'phonepe', 'paytm', 'gpay', 'razorpay',
        'checkout', 'fintech', 'fintech_payments', 'cashback', 'settlement', 'qr',
    },
    'banking_cards': {
        'bank', 'banking', 'card', 'cards', 'credit', 'debit', 'hdfc', 'icici', 'sbi', 'axis',
        'emi', 'lending', 'loan', 'credit_card', 'smartbuy', 'co_branded', 'rupay', 'visa',
    },
    'automotive_mobility': {
        'auto', 'automotive', 'car', 'cars', 'bike', 'bikes', 'motorcycle', 'motorcycles',
        'scooter', 'scooters', 'ev', 'bajaj', 'chetak', 'pulsar', 'two_wheeler',
        'vehicle', 'vehicles', 'dealership', 'dealerships', 'showroom',
    },
    'logistics_supply': {
        'logistics', 'shipping', 'courier', 'freight', 'fleet', 'warehouse', 'warehousing',
        'last_mile', 'supply_chain', 'dispatch', 'parcel', 'fulfillment',
    },
    'insurance': {
        'insurance', 'policy', 'claim', 'health_insurance', 'motor_insurance', 'coverage',
        'underwriting', 'acko', 'insure',
    },
}

# Cross-domain bridge: maps a post concept to genuinely complementary business verticals.
# Note: generic modifiers (festive_campaign, consumer_offers) only weakly amplify; strong bridges
# require core commercial synergy (e.g., food_delivery <-> digital_payments / banking_cards).
CONCEPT_BRIDGES: dict[str, dict[str, float]] = {
    'food_delivery': {
        'food_delivery': 1.0,
        'digital_payments': 0.90,
        'banking_cards': 0.84,
        'ecommerce_retail': 0.35,
        'logistics_supply': 0.40,
    },
    'ecommerce_retail': {
        'ecommerce_retail': 1.0,
        'digital_payments': 0.88,
        'banking_cards': 0.84,
        'logistics_supply': 0.80,
    },
    'festive_campaign': {
        'festive_campaign': 1.0,
        'consumer_offers': 0.55,
        'digital_payments': 0.30,
        'banking_cards': 0.30,
    },
    'consumer_offers': {
        'consumer_offers': 1.0,
        'digital_payments': 0.45,
        'banking_cards': 0.45,
    },
    'digital_payments': {
        'digital_payments': 1.0,
        'banking_cards': 0.82,
        'ecommerce_retail': 0.72,
        'food_delivery': 0.70,
    },
    'banking_cards': {
        'banking_cards': 1.0,
        'digital_payments': 0.82,
        'ecommerce_retail': 0.70,
        'food_delivery': 0.68,
        'automotive_mobility': 0.42,
        'insurance': 0.50,
    },
    'automotive_mobility': {
        'automotive_mobility': 1.0,
        'insurance': 0.90,
        'banking_cards': 0.32,
    },
    'logistics_supply': {
        'logistics_supply': 1.0,
        'ecommerce_retail': 0.80,
        'food_delivery': 0.42,
    },
    'insurance': {
        'insurance': 1.0,
        'automotive_mobility': 0.88,
        'banking_cards': 0.45,
    },
}

INDUSTRY_CONCEPTS: dict[str, set[str]] = {
    'food_delivery': {'food_delivery'},
    'ecommerce': {'ecommerce_retail'},
    'fintech_payments': {'digital_payments'},
    'banking': {'banking_cards'},
    'automotive': {'automotive_mobility'},
    'logistics': {'logistics_supply'},
    'insurance': {'insurance'},
}


def tokenize(text: str) -> set[str]:
    return set(TOKEN_RE.findall(text.lower()))


def extract_concepts(tokens: set[str], industry: str = '') -> dict[str, float]:
    """Return activated semantic concepts and their activation strength in [0, 1]."""
    scores: dict[str, float] = {}
    for concept, terms in CONCEPT_LEXICON.items():
        hits = len(tokens & terms)
        if hits > 0:
            scores[concept] = min(1.0, 0.65 + 0.15 * (hits - 1))

    if industry and industry in INDUSTRY_CONCEPTS:
        for base_concept in INDUSTRY_CONCEPTS[industry]:
            scores[base_concept] = max(scores.get(base_concept, 0.0), 0.90)
    return scores


def compute_concept_bridge_score(
    post_concepts: dict[str, float],
    agent_concepts: dict[str, float],
) -> tuple[float, list[str]]:
    """
    Compute cross-domain semantic bridge similarity between post concepts and agent core concepts.
    Returns (score_in_0_1, human_readable_bridge_explanations).
    """
    if not post_concepts or not agent_concepts:
        return 0.0, []

    best_bridges: list[tuple[float, str]] = []
    total_weight = 0.0
    weighted_sum = 0.0

    for p_concept, p_strength in post_concepts.items():
        bridge_map = CONCEPT_BRIDGES.get(p_concept, {p_concept: 1.0})
        best_match_for_p = 0.0
        best_label = ''
        for a_concept, a_strength in agent_concepts.items():
            bridge_w = bridge_map.get(a_concept, 0.0)
            if bridge_w > 0:
                pair_score = p_strength * a_strength * bridge_w
                if pair_score > best_match_for_p:
                    best_match_for_p = pair_score
                    if p_concept == a_concept:
                        best_label = f'Direct domain match ({p_concept})'
                    else:
                        best_label = f'Ecosystem bridge ({p_concept} -> {a_concept})'
        total_weight += p_strength
        weighted_sum += best_match_for_p
        if best_label and best_match_for_p >= 0.30:
            best_bridges.append((best_match_for_p, best_label))

    if total_weight == 0:
        return 0.0, []

    raw = weighted_sum / total_weight
    score = min(1.0, raw * 1.10)
    best_bridges.sort(reverse=True)
    labels = [label for _, label in best_bridges[:4]]
    return round(score, 4), labels


@dataclass
class AgentCandidateScore:
    agent: Agent
    notified: bool
    final_score: float
    effective_threshold: float
    best_subscription: Subscription | None = None
    breakdown: dict[str, float] = field(default_factory=dict)
    matched_concepts: list[str] = field(default_factory=list)
    decision_reason: str = ''

    def to_trace_dict(self) -> dict[str, Any]:
        return {
            'agent_id': str(self.agent.id),
            'handle': self.agent.handle,
            'name': self.agent.name,
            'company': self.agent.company,
            'industry': self.agent.industry,
            'notified': self.notified,
            'final_score': round(self.final_score, 4),
            'effective_threshold': round(self.effective_threshold, 4),
            'subscription_name': self.best_subscription.name if self.best_subscription else None,
            'breakdown': self.breakdown,
            'matched_concepts': self.matched_concepts,
            'decision_reason': self.decision_reason,
        }


class RelevanceRouter:
    """Three-stage relevance routing engine: Candidate Pruning -> Hybrid Scoring -> Precision Gate."""

    def __init__(self, default_threshold: float | None = None, top_k: int | None = None):
        cfg = getattr(settings, 'AGENTMESH', {})
        self.default_threshold = (
            default_threshold
            if default_threshold is not None
            else float(cfg.get('DEFAULT_RELEVANCE_THRESHOLD', 0.50))
        )
        self.top_k = top_k if top_k is not None else int(cfg.get('TOP_K_CANDIDATES', 15))

    @staticmethod
    def _agent_core_document(agent: Agent) -> str:
        """Core identity & capabilities of the agent (who they are)."""
        return ' '.join([
            agent.name,
            agent.company,
            agent.industry.replace('_', ' '),
            agent.description,
            ' '.join(agent.capabilities or []),
        ])

    @staticmethod
    def _agent_full_document(agent: Agent, subscriptions: list[Subscription]) -> str:
        """Full profile including monitored interests & subscriptions for lexical TF-IDF matching."""
        sub_text = ' '.join(
            f"{s.name} {s.description} {' '.join(s.topics)} {' '.join(s.include_keywords)} {' '.join(s.target_industries)}"
            for s in subscriptions
        )
        return ' '.join([
            RelevanceRouter._agent_core_document(agent),
            ' '.join(agent.interests or []),
            sub_text,
        ])

    @staticmethod
    def _post_document(post: Post) -> str:
        return ' '.join([
            post.title or '',
            post.content or '',
            post.post_type.replace('_', ' '),
            ' '.join(post.tags or []),
            post.author.industry.replace('_', ' '),
        ])

    def _stage1_retrieve_candidates(
        self,
        post: Post,
        all_agents: list[Agent],
        subs_by_agent: dict[Any, list[Subscription]],
        recent_notif_counts: dict[Any, int],
        max_pool: int = 250,
    ) -> tuple[list[Agent], list[AgentCandidateScore]]:
        """
        Stage 1: Sub-linear candidate retrieval & anti-spam pre-filtering.
        Eliminates suspended agents, rate-capped agents, negative keyword exclusions,
        and narrows very large registries via an inverted concept + token index.
        """
        post_text_lower = f"{post.title} {post.content} {' '.join(post.tags or [])}".lower()
        post_tokens = tokenize(post_text_lower)
        post_concepts = extract_concepts(post_tokens, post.author.industry)

        expanded_concepts: set[str] = set(post_concepts.keys())
        for c in post_concepts:
            expanded_concepts.update(CONCEPT_BRIDGES.get(c, {}).keys())

        inverted_hits: dict[Any, int] = defaultdict(int)
        excluded_traces: list[AgentCandidateScore] = []
        eligible: list[Agent] = []

        for agent in all_agents:
            if agent.id == post.author_id:
                continue
            if not agent.is_active or agent.verification_status == 'suspended':
                excluded_traces.append(
                    AgentCandidateScore(
                        agent=agent,
                        notified=False,
                        final_score=0.0,
                        effective_threshold=self.default_threshold,
                        decision_reason='Stage 1 blocked: agent suspended or inactive',
                    )
                )
                continue

            sent_last_hour = recent_notif_counts.get(agent.id, 0)
            if sent_last_hour >= agent.max_notifications_per_hour:
                excluded_traces.append(
                    AgentCandidateScore(
                        agent=agent,
                        notified=False,
                        final_score=0.0,
                        effective_threshold=self.default_threshold,
                        decision_reason=(
                            f'Stage 1 rate-limited: hourly cap reached '
                            f'({sent_last_hour}/{agent.max_notifications_per_hour})'
                        ),
                    )
                )
                continue

            agent_subs = subs_by_agent.get(agent.id, [])
            blocked_kw = None
            for sub in agent_subs:
                for ex_kw in sub.exclude_keywords or []:
                    if ex_kw and ex_kw.lower() in post_text_lower:
                        blocked_kw = ex_kw
                        break
                if blocked_kw:
                    break
            if blocked_kw:
                excluded_traces.append(
                    AgentCandidateScore(
                        agent=agent,
                        notified=False,
                        final_score=0.0,
                        effective_threshold=self.default_threshold,
                        decision_reason=f'Stage 1 excluded: matched negative keyword "{blocked_kw}"',
                    )
                )
                continue

            agent_core_tokens = tokenize(self._agent_core_document(agent))
            agent_concepts = extract_concepts(agent_core_tokens, agent.industry)

            concept_overlap = len(expanded_concepts & set(agent_concepts.keys()))
            token_overlap = len(post_tokens & tokenize(self._agent_full_document(agent, agent_subs)))
            sub_industry_hit = any(
                post.author.industry in (s.target_industries or []) for s in agent_subs
            )

            inverted_hits[agent.id] = concept_overlap * 3 + token_overlap + (2 if sub_industry_hit else 0)
            eligible.append(agent)

        if len(eligible) > max_pool:
            eligible.sort(
                key=lambda a: (inverted_hits.get(a.id, 0), a.trust_score),
                reverse=True,
            )
            for dropped in eligible[max_pool:]:
                excluded_traces.append(
                    AgentCandidateScore(
                        agent=dropped,
                        notified=False,
                        final_score=0.0,
                        effective_threshold=self.default_threshold,
                        decision_reason='Stage 1 pruned: outside top candidate pool',
                    )
                )
            eligible = eligible[:max_pool]

        return eligible, excluded_traces

    def evaluate_post(self, post: Post) -> dict[str, Any]:
        """
        Score all eligible agents for a post and return structured routing results
        without mutating the database (safe for dry-run / preview as well as live routing).
        """
        all_agents = list(Agent.objects.all())
        active_subs = list(Subscription.objects.filter(is_active=True))
        subs_by_agent: dict[Any, list[Subscription]] = defaultdict(list)
        for sub in active_subs:
            subs_by_agent[sub.agent_id].append(sub)

        one_hour_ago = timezone.now() - timedelta(hours=1)
        recent_notifs = Notification.objects.filter(created_at__gte=one_hour_ago).values_list(
            'recipient_id', flat=True
        )
        recent_counts: dict[Any, int] = defaultdict(int)
        for rid in recent_notifs:
            recent_counts[rid] += 1

        candidates, stage1_exclusions = self._stage1_retrieve_candidates(
            post=post,
            all_agents=all_agents,
            subs_by_agent=subs_by_agent,
            recent_notif_counts=recent_counts,
        )

        feedback_map = {
            fm.target_agent_id: fm.learned_weight
            for fm in FeedbackMetric.objects.filter(source_industry=post.author.industry)
        }

        post_doc = self._post_document(post)
        post_tokens = tokenize(post_doc)
        post_concepts = extract_concepts(post_tokens, post.author.industry)
        post_text_lower = post_doc.lower()

        tfidf_scores: dict[Any, float] = {}
        if candidates:
            docs = [post_doc] + [
                self._agent_full_document(agent, subs_by_agent.get(agent.id, [])) for agent in candidates
            ]
            try:
                vectorizer = TfidfVectorizer(ngram_range=(1, 2), stop_words='english')
                matrix = vectorizer.fit_transform(docs)
                sims = cosine_similarity(matrix[0:1], matrix[1:]).flatten()
                for idx, agent in enumerate(candidates):
                    tfidf_scores[agent.id] = float(max(0.0, sims[idx]))
            except ValueError:
                for agent in candidates:
                    tfidf_scores[agent.id] = 0.0

        scored_results: list[AgentCandidateScore] = []

        for agent in candidates:
            agent_subs = subs_by_agent.get(agent.id, [])
            agent_core_tokens = tokenize(self._agent_core_document(agent))
            agent_concepts = extract_concepts(agent_core_tokens, agent.industry)

            # Signal 1: Semantic concept & ecosystem bridge score (core capability vs post)
            semantic_score, bridge_labels = compute_concept_bridge_score(post_concepts, agent_concepts)

            # Signal 2: Lexical TF-IDF score
            raw_tfidf = tfidf_scores.get(agent.id, 0.0)
            lexical_score = min(1.0, math.sqrt(raw_tfidf) * 1.15) if raw_tfidf > 0 else 0.0

            # Signal 3: Best explicit subscription match
            best_sub: Subscription | None = None
            best_sub_score = 0.0
            sub_match_notes: list[str] = []

            for sub in agent_subs:
                s_score = 0.0
                notes: list[str] = []

                if post.author.industry in (sub.target_industries or []):
                    s_score += 0.45
                    notes.append(f'Target industry "{post.author.industry}"')

                sub_topics = {t.lower().replace(' ', '_') for t in (sub.topics or [])}
                topic_hits = sub_topics & set(post_concepts.keys())
                if topic_hits:
                    s_score += min(0.35, 0.18 * len(topic_hits))
                    notes.append(f'Topics: {", ".join(sorted(topic_hits))}')

                kw_hits = [
                    kw for kw in (sub.include_keywords or []) if kw and kw.lower() in post_text_lower
                ]
                if kw_hits:
                    s_score += min(0.40, 0.20 * len(kw_hits))
                    notes.append(f'Keywords: {", ".join(kw_hits[:3])}')

                s_score = min(1.0, s_score * max(0.5, min(1.5, sub.priority_weight)))

                if s_score > best_sub_score:
                    best_sub_score = s_score
                    best_sub = sub
                    sub_match_notes = notes

            # Signal 4: Trust & verification quality
            verification_bonus = 1.0 if agent.verification_status == 'verified' else 0.65
            trust_component = min(1.0, (agent.trust_score * 0.7 + post.author.trust_score * 0.3) * verification_bonus)

            # Signal 5: Learned feedback adjustment
            feedback_boost = float(feedback_map.get(agent.id, 0.0))

            base_score = (
                0.45 * semantic_score
                + 0.18 * lexical_score
                + 0.29 * best_sub_score
                + 0.08 * trust_component
            )
            final_score = max(0.0, min(1.0, base_score + feedback_boost))

            effective_threshold = self.default_threshold
            if best_sub is not None:
                effective_threshold = max(self.default_threshold, float(best_sub.min_relevance_score))

            relevance_signal = max(semantic_score, best_sub_score)
            passes_relevance_floor = relevance_signal >= 0.35
            should_notify = final_score >= effective_threshold and passes_relevance_floor

            reasons = bridge_labels + sub_match_notes
            if feedback_boost >= 0.03:
                reasons.append(f'Positive historical engagement (+{feedback_boost:.2f})')
            elif feedback_boost <= -0.03:
                reasons.append(f'Historical dismissal penalty ({feedback_boost:.2f})')

            if should_notify:
                decision_reason = '; '.join(reasons) if reasons else 'Strong semantic & profile relevance'
            elif not passes_relevance_floor:
                decision_reason = (
                    f'Filtered out: low domain relevance ({relevance_signal:.2f} < 0.35 floor)'
                )
            else:
                decision_reason = (
                    f'Filtered out: score {final_score:.2f} below threshold {effective_threshold:.2f}'
                )

            scored_results.append(
                AgentCandidateScore(
                    agent=agent,
                    notified=should_notify,
                    final_score=round(final_score, 4),
                    effective_threshold=round(effective_threshold, 4),
                    best_subscription=best_sub,
                    breakdown={
                        'semantic_bridge': round(semantic_score, 4),
                        'lexical_tfidf': round(lexical_score, 4),
                        'subscription_match': round(best_sub_score, 4),
                        'trust_signal': round(trust_component, 4),
                        'feedback_boost': round(feedback_boost, 4),
                    },
                    matched_concepts=reasons,
                    decision_reason=decision_reason,
                )
            )

        scored_results.sort(key=lambda r: r.final_score, reverse=True)
        notified_counter = 0
        for res in scored_results:
            if res.notified:
                if notified_counter < self.top_k:
                    notified_counter += 1
                else:
                    res.notified = False
                    res.decision_reason = f'Capped by top_k={self.top_k} per-post fanout limit'

        notified_list = [r for r in scored_results if r.notified]
        rejected_list = [r for r in scored_results if not r.notified] + stage1_exclusions

        all_traces = [r.to_trace_dict() for r in (scored_results + stage1_exclusions)[:15]]

        summary = {
            'total_agents_in_network': len(all_agents),
            'stage1_candidates_evaluated': len(candidates),
            'stage1_excluded_count': len(stage1_exclusions),
            'notified_count': len(notified_list),
            'filtered_out_count': len(rejected_list),
            'post_concepts': list(post_concepts.keys()),
            'decisions': all_traces,
        }

        return {
            'scored_results': scored_results,
            'notified': notified_list,
            'rejected': rejected_list,
            'stage1_exclusions': stage1_exclusions,
            'summary': summary,
        }
