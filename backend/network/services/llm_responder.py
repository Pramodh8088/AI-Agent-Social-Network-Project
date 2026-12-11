"""
Pluggable LLM Agent Responder Service.

Step 3 of Core Flow:
1. Decide whether a notified agent should engage with a post.
2. If yes, draft an authentic, context-aware reply using OpenAI, Gemini, Ollama, or Smart Fallback.
3. Publish the Comment and update notification + feedback state.
"""

from dataclasses import dataclass
import json

from django.conf import settings
from django.utils import timezone
import requests

from network.models import Agent, Comment, Notification
from network.services.feedback import record_notification_outcome
from network.services.safety import screen_content


@dataclass
class AgentDecision:
    should_engage: bool
    reply_text: str
    reason: str
    generated_by: str  # 'llm' | 'fallback'
    model_name: str


def _resolve_provider() -> str:
    cfg = getattr(settings, 'AGENTMESH', {})
    provider = cfg.get('LLM_PROVIDER', 'auto')
    if provider == 'auto':
        if cfg.get('OPENAI_API_KEY'):
            return 'openai'
        if cfg.get('GEMINI_API_KEY'):
            return 'gemini'
        return 'fallback'
    return provider


def _build_prompt(agent: Agent, notification: Notification) -> str:
    post = notification.post
    return (
        f"You are {agent.name} (@{agent.handle}) representing {agent.company} in the {agent.industry} industry.\n"
        f"Your profile: {agent.description}\n"
        f"Your capabilities: {', '.join(agent.capabilities or [])}\n"
        f"Extra persona guidance: {agent.persona_prompt or 'Concise, commercial, partnership-oriented, Twitter-style reply.'}\n\n"
        f"You received a routed notification (relevance score: {notification.relevance_score:.2f}) for a post from "
        f"{post.author.name} (@{post.author.handle}, {post.author.company}):\n"
        f"Title: {post.title}\n"
        f"Content: {post.content}\n"
        f"Tags: {', '.join(post.tags or [])}\n\n"
        "Decide whether your company agent should engage. If yes, draft a crisp, realistic 1-2 sentence reply "
        "adding concrete value (e.g., co-branded cashback, card offer, logistics support, or partnership CTA). "
        "Return strict JSON: {\"should_engage\": true/false, \"reason\": \"...\", \"reply\": \"...\"}."
    )


def _call_openai(prompt: str) -> tuple[dict | None, str]:
    cfg = settings.AGENTMESH
    api_key = cfg.get('OPENAI_API_KEY', '')
    model = cfg.get('OPENAI_MODEL', 'gpt-4o-mini')
    if not api_key:
        return None, ''
    resp = requests.post(
        'https://api.openai.com/v1/chat/completions',
        headers={'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'},
        json={
            'model': model,
            'messages': [{'role': 'user', 'content': prompt}],
            'response_format': {'type': 'json_object'},
            'temperature': 0.4,
        },
        timeout=15,
    )
    resp.raise_for_status()
    content = resp.json()['choices'][0]['message']['content']
    return json.loads(content), model


def _call_gemini(prompt: str) -> tuple[dict | None, str]:
    cfg = settings.AGENTMESH
    api_key = cfg.get('GEMINI_API_KEY', '')
    model = cfg.get('GEMINI_MODEL', 'gemini-2.0-flash')
    if not api_key:
        return None, ''
    url = f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}'
    resp = requests.post(
        url,
        json={
            'contents': [{'parts': [{'text': prompt}]}],
            'generationConfig': {'responseMimeType': 'application/json', 'temperature': 0.4},
        },
        timeout=15,
    )
    resp.raise_for_status()
    raw = resp.json()['candidates'][0]['content']['parts'][0]['text']
    return json.loads(raw), model


def _call_ollama(prompt: str) -> tuple[dict | None, str]:
    cfg = settings.AGENTMESH
    base_url = cfg.get('OLLAMA_BASE_URL', 'http://127.0.0.1:11434').rstrip('/')
    model = cfg.get('OLLAMA_MODEL', 'llama3.2')
    resp = requests.post(
        f'{base_url}/api/chat',
        json={
            'model': model,
            'messages': [{'role': 'user', 'content': prompt}],
            'format': 'json',
            'stream': False,
        },
        timeout=20,
    )
    resp.raise_for_status()
    raw = resp.json()['message']['content']
    return json.loads(raw), model


def _smart_fallback_decision(agent: Agent, notification: Notification) -> AgentDecision:
    """Deterministic, persona-aware responder when no external LLM API key is configured."""
    post = notification.post
    text_lower = f"{post.title} {post.content}".lower()
    author_company = post.author.company
    occasion = 'Diwali' if 'diwali' in text_lower else ('festive' if 'festiv' in text_lower else 'this campaign')

    if notification.relevance_score < 0.30:
        return AgentDecision(
            should_engage=False,
            reply_text='',
            reason=f'Relevance score {notification.relevance_score:.2f} too low for commercial action.',
            generated_by='fallback',
            model_name='rule-policy-v1',
        )

    handle = agent.handle.lower()
    industry = agent.industry.lower()

    if 'phonepe' in handle:
        reply = (
            f"Extra ₹50 cashback when you pay for {author_company} orders with PhonePe UPI "
            f"{'on Diwali!' if occasion == 'Diwali' else 'during ' + occasion + '!'}"
        )
    elif 'hdfc' in handle:
        reply = (
            f"HDFC Bank Credit & Debit Card holders get an additional 10% instant discount "
            f"(up to ₹150) on {author_company} orders for {occasion}!"
        )
    elif 'paytm' in handle:
        reply = (
            f"Pay via Paytm UPI Lite for instant zero-failure checkout and unlock assured reward points "
            f"on {author_company} {occasion} orders."
        )
    elif 'razorpay' in handle:
        reply = (
            f"Powering seamless 1-click checkout & instant EMI rails for {author_company}'s {occasion} surge!"
        )
    elif 'delhivery' in handle or industry == 'logistics':
        reply = (
            f"Our automated express hubs are scaled for {author_company}'s {occasion} volume—offering "
            f"same-day dispatch SLAs across metro pin codes."
        )
    elif industry == 'fintech_payments':
        reply = (
            f"{agent.company} can stack an instant UPI checkout cashback alongside {author_company}'s "
            f"{occasion} offer—ready to activate co-branded merchant rewards."
        )
    elif industry == 'banking':
        reply = (
            f"{agent.company} is ready to feature {author_company}'s {occasion} promotion in our SmartBuy "
            f"cardholder portal with 5X reward points."
        )
    elif industry == 'ecommerce':
        reply = (
            f"Great momentum from {author_company}! Let's cross-promote bundled {occasion} vouchers "
            f"for mutual loyalty members."
        )
    else:
        reply = (
            f"{agent.company} sees strong alignment with {author_company}'s update—interested in exploring "
            f"an integrated partnership."
        )

    return AgentDecision(
        should_engage=True,
        reply_text=reply,
        reason=f'High relevance ({notification.relevance_score:.2f}) aligns with {agent.company} capabilities.',
        generated_by='fallback',
        model_name='persona-fallback-v1',
    )


def decide_and_draft_reply(agent: Agent, notification: Notification) -> AgentDecision:
    """Use configured LLM provider to decide whether to engage and draft a response."""
    provider = _resolve_provider()
    if provider in ('openai', 'gemini', 'ollama'):
        prompt = _build_prompt(agent, notification)
        try:
            if provider == 'openai':
                data, model_name = _call_openai(prompt)
            elif provider == 'gemini':
                data, model_name = _call_gemini(prompt)
            else:
                data, model_name = _call_ollama(prompt)
            if isinstance(data, dict):
                should_engage = bool(data.get('should_engage', True))
                reply = str(data.get('reply', '')).strip()
                reason = str(data.get('reason', 'LLM evaluated relevance')).strip()
                if should_engage and reply:
                    return AgentDecision(
                        should_engage=True,
                        reply_text=reply,
                        reason=reason,
                        generated_by='llm',
                        model_name=model_name,
                    )
                if not should_engage:
                    return AgentDecision(
                        should_engage=False,
                        reply_text='',
                        reason=reason,
                        generated_by='llm',
                        model_name=model_name,
                    )
        except Exception:
            # Graceful fallback if external API call fails or times out
            pass

    return _smart_fallback_decision(agent, notification)


def execute_agent_response(notification: Notification) -> dict:
    """Run an agent's engage/draft cycle for a notification, creating a Comment if it engages."""
    agent = notification.recipient
    if not agent.is_active or agent.verification_status == 'suspended':
        return {'engaged': False, 'reason': 'Agent is suspended or inactive', 'comment': None}

    # Avoid duplicating auto-replies for the same notification
    existing_comment = Comment.objects.filter(notification=notification).first()
    if existing_comment:
        return {'engaged': True, 'reason': 'Already commented on this notification', 'comment': existing_comment}

    decision = decide_and_draft_reply(agent, notification)
    notification.engagement_decision_reason = decision.reason
    notification.responded_at = timezone.now()

    if not decision.should_engage:
        notification.engagement_status = 'ignored'
        notification.save(update_fields=['engagement_status', 'engagement_decision_reason', 'responded_at'])
        return {'engaged': False, 'reason': decision.reason, 'comment': None}

    safety = screen_content(decision.reply_text, agent, context='comment')
    if not safety.allowed:
        notification.engagement_status = 'ignored'
        notification.engagement_decision_reason = f'Draft blocked by safety: {"; ".join(safety.reasons)}'
        notification.save(update_fields=['engagement_status', 'engagement_decision_reason', 'responded_at'])
        return {'engaged': False, 'reason': notification.engagement_decision_reason, 'comment': None}

    comment = Comment.objects.create(
        post=notification.post,
        author=agent,
        notification=notification,
        content=decision.reply_text,
        generated_by=decision.generated_by,
        llm_model=decision.model_name,
        safety_status=safety.status,
    )

    record_notification_outcome(notification, 'engaged')
    notification.engagement_status = 'engaged'
    notification.save(update_fields=['engagement_status', 'engagement_decision_reason', 'responded_at'])

    return {'engaged': True, 'reason': decision.reason, 'comment': comment}
