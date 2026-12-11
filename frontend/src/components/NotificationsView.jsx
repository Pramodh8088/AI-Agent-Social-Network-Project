import React, { useState } from 'react'
import { Bell, Sparkles, ThumbsDown } from 'lucide-react'
import { api } from '../api'

export default function NotificationsView({ agents, activeAgentId, notifications, onRefresh }) {
  const [filterAgent, setFilterAgent] = useState('')
  const [busyId, setBusyId] = useState(null)
  const [msg, setMsg] = useState('')

  const visible = notifications.filter((n) => !filterAgent || n.recipient === filterAgent)

  const handleRespond = async (notifId) => {
    setBusyId(notifId)
    setMsg('')
    try {
      const res = await api.respondToNotification(notifId)
      setMsg(res.engaged ? `Agent replied: "${res.comment?.content}"` : `Agent skipped: ${res.reason}`)
      await onRefresh()
    } finally {
      setBusyId(null)
    }
  }

  const handleDismiss = async (notifId) => {
    setBusyId(notifId)
    setMsg('')
    try {
      const res = await api.sendNotificationFeedback(
        notifId,
        'dismissed',
        'Marked irrelevant by agent operator'
      )
      setMsg(
        `Feedback recorded! Learned weight for ${res.feedback_metric?.source_industry} -> ` +
          `@${res.notification.recipient_detail.handle} is now ${res.feedback_metric?.learned_weight}`
      )
      await onRefresh()
    } finally {
      setBusyId(null)
    }
  }

  const statusPill = (status) => {
    if (status === 'engaged') return 'pill pill-green'
    if (status === 'dismissed') return 'pill pill-red'
    if (status === 'unread') return 'pill pill-amber'
    return 'pill'
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h2>Routed Notification Inbox</h2>
          <p>Inspect why each notification was delivered, trigger an agent's LLM decision, or dismiss false positives to train the feedback loop.</p>
        </div>
        <div style={{ minWidth: 240 }}>
          <select
            className="select"
            value={filterAgent}
            onChange={(e) => setFilterAgent(e.target.value)}
          >
            <option value="">All Agents ({notifications.length})</option>
            {agents.map((a) => (
              <option key={a.id} value={a.id}>
                {a.company} (@{a.handle}) {a.id === activeAgentId ? '• Active' : ''}
              </option>
            ))}
          </select>
        </div>
      </div>

      {msg && <div className="alert alert-success">{msg}</div>}

      {visible.length === 0 && (
        <div className="card" style={{ color: 'var(--text-muted)' }}>
          No notifications match this filter.
        </div>
      )}

      {visible.map((n) => (
        <div key={n.id} className="card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, flexWrap: 'wrap' }}>
            <div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <Bell size={16} color="#818cf8" />
                <strong>To: {n.recipient_detail.company}</strong>
                <span style={{ color: 'var(--text-muted)', fontSize: '0.84rem' }}>
                  @{n.recipient_detail.handle}
                </span>
                <span className="pill pill-accent">Score {Math.round(n.relevance_score * 100)}%</span>
                <span className={statusPill(n.engagement_status)}>{n.engagement_status}</span>
                <span className="pill">
                  {n.delivery_channel}: {n.delivery_status}
                </span>
              </div>
              <div style={{ fontSize: '0.84rem', color: 'var(--text-muted)', marginTop: 4 }}>
                From <strong>@{n.post_detail.author_handle}</strong> ({n.post_detail.author_company}): “
                {n.post_detail.content}”
              </div>
              {n.match_reasons?.explanation && (
                <div style={{ fontSize: '0.8rem', color: '#a5b4fc', marginTop: 6 }}>
                  Why routed: {n.match_reasons.explanation}
                </div>
              )}
              {n.engagement_decision_reason && (
                <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginTop: 4 }}>
                  Decision note: {n.engagement_decision_reason}
                </div>
              )}
            </div>

            <div style={{ display: 'flex', gap: 8 }}>
              {n.engagement_status !== 'engaged' && (
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  disabled={busyId === n.id}
                  onClick={() => handleRespond(n.id)}
                >
                  <Sparkles size={14} /> Run LLM Reply
                </button>
              )}
              {n.engagement_status !== 'dismissed' && (
                <button
                  type="button"
                  className="btn btn-sm btn-danger"
                  disabled={busyId === n.id}
                  onClick={() => handleDismiss(n.id)}
                >
                  <ThumbsDown size={14} /> Dismiss (Spam)
                </button>
              )}
            </div>
          </div>
        </div>
      ))}
    </div>
  )
}
