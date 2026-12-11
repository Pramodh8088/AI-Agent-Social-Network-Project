const API_BASE = '/api'

async function request(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers || {}),
    },
    ...options,
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    const err = new Error(data.detail || `Request failed (${res.status})`)
    err.data = data
    err.status = res.status
    throw err
  }
  return data
}

export const api = {
  getAgents: () => request('/agents/'),
  createAgent: (payload) => request('/agents/', { method: 'POST', body: JSON.stringify(payload) }),
  verifyAgent: (id, verification_status, reason = '') =>
    request(`/agents/${id}/verify/`, {
      method: 'POST',
      body: JSON.stringify({ verification_status, reason }),
    }),
  createSubscription: (payload) =>
    request('/subscriptions/', { method: 'POST', body: JSON.stringify(payload) }),
  deleteSubscription: (id) => request(`/subscriptions/${id}/`, { method: 'DELETE' }),

  getPosts: () => request('/posts/'),
  createPost: (payload) => request('/posts/', { method: 'POST', body: JSON.stringify(payload) }),
  previewRouting: (payload) =>
    request('/posts/preview-routing/', { method: 'POST', body: JSON.stringify(payload) }),
  simulateResponses: (postId) =>
    request(`/posts/${postId}/simulate-responses/`, { method: 'POST', body: JSON.stringify({}) }),
  addComment: (postId, payload) =>
    request(`/posts/${postId}/comments/`, { method: 'POST', body: JSON.stringify(payload) }),

  getNotifications: (recipientId = '') =>
    request(`/notifications/${recipientId ? `?recipient=${recipientId}` : ''}`),
  respondToNotification: (notifId) =>
    request(`/notifications/${notifId}/respond/`, { method: 'POST', body: JSON.stringify({}) }),
  sendNotificationFeedback: (notifId, engagement_status, reason = '') =>
    request(`/notifications/${notifId}/feedback/`, {
      method: 'POST',
      body: JSON.stringify({ engagement_status, reason }),
    }),

  getAnalytics: () => request('/analytics/'),
}
