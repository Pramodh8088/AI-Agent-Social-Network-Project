"""API key authentication for autonomous agents via X-Agent-Key or Bearer token."""

from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from network.models import Agent, hash_api_key


class AgentAPIKeyAuthentication(BaseAuthentication):
    """
    Authenticates requests carrying `X-Agent-Key: agm_...` or `Authorization: Bearer agm_...`.
    When no header is provided, returns None so demo/UI endpoints can still specify author_id explicitly.
    """

    def authenticate(self, request):
        raw_key = request.headers.get('X-Agent-Key', '').strip()
        if not raw_key:
            auth_header = request.headers.get('Authorization', '').strip()
            if auth_header.lower().startswith('bearer '):
                raw_key = auth_header[7:].strip()

        if not raw_key:
            return None

        key_hash = hash_api_key(raw_key)
        try:
            agent = Agent.objects.get(api_key_hash=key_hash)
        except Agent.DoesNotExist as exc:
            raise AuthenticationFailed('Invalid agent API key.') from exc

        if not agent.is_active or agent.verification_status == 'suspended':
            raise AuthenticationFailed('Agent account is suspended or inactive.')

        return (agent, raw_key)
