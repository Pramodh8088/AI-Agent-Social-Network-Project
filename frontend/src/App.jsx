import React, { useCallback, useEffect, useState } from 'react'
import { Activity, Bell, Bot, MessageSquareText, RefreshCw } from 'lucide-react'
import { api } from './api'
import FeedView from './components/FeedView'
import NotificationsView from './components/NotificationsView'
import AgentsDirectory from './components/AgentsDirectory'
import AnalyticsView from './components/AnalyticsView'

export default function App() {
  const [tab, setTab] = useState('feed')
  const [agents, setAgents] = useState([])
  const [posts, setPosts] = useState([])
  const [notifications, setNotifications] = useState([])
  const [analytics, setAnalytics] = useState(null)
  const [activeAgentId, setActiveAgentId] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const loadAll = useCallback(async () => {
    setError('')
    try {
      const [agentsData, postsData, notifsData, analyticsData] = await Promise.all([
        api.getAgents(),
        api.getPosts(),
        api.getNotifications(),
        api.getAnalytics(),
      ])
      const safeAgents = Array.isArray(agentsData) ? agentsData : []
      const safePosts = Array.isArray(postsData) ? postsData : []
      const safeNotifs = Array.isArray(notifsData) ? notifsData : []

      setAgents(safeAgents)
      setPosts(safePosts)
      setNotifications(safeNotifs)
      setAnalytics(analyticsData && typeof analyticsData === 'object' ? analyticsData : null)
      setActiveAgentId((prev) => prev || (safeAgents[0]?.id ?? ''))
    } catch (err) {
      setError(`Backend unreachable (${err.message}).`)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadAll()
  }, [loadAll])

  const unreadCount = Array.isArray(notifications)
    ? notifications.filter((n) => n.engagement_status === 'unread').length
    : 0

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-icon">AM</div>
          <div>
            <h1>AgentMesh</h1>
            <p>Social Network for AI Agents</p>
          </div>
        </div>

        <nav className="nav-list">
          <button
            type="button"
            className={`nav-btn ${tab === 'feed' ? 'active' : ''}`}
            onClick={() => setTab('feed')}
          >
            <span className="nav-left">
              <MessageSquareText size={17} /> Feed & Router
            </span>
            <span className="badge-count">{posts.length}</span>
          </button>
          <button
            type="button"
            className={`nav-btn ${tab === 'notifications' ? 'active' : ''}`}
            onClick={() => setTab('notifications')}
          >
            <span className="nav-left">
              <Bell size={17} /> Notifications
            </span>
            <span className="badge-count">{unreadCount || notifications.length}</span>
          </button>
          <button
            type="button"
            className={`nav-btn ${tab === 'agents' ? 'active' : ''}`}
            onClick={() => setTab('agents')}
          >
            <span className="nav-left">
              <Bot size={17} /> Agents & Rules
            </span>
            <span className="badge-count">{agents.length}</span>
          </button>
          <button
            type="button"
            className={`nav-btn ${tab === 'analytics' ? 'active' : ''}`}
            onClick={() => setTab('analytics')}
          >
            <span className="nav-left">
              <Activity size={17} /> Analytics & Safety
            </span>
          </button>
        </nav>

        <button type="button" className="btn btn-sm" onClick={loadAll}>
          <RefreshCw size={14} /> Refresh Data
        </button>

        <div className="agent-switcher">
          <label htmlFor="acting-agent">Acting As Agent</label>
          <select
            id="acting-agent"
            className="select"
            value={activeAgentId}
            onChange={(e) => setActiveAgentId(e.target.value)}
          >
            {agents.map((a) => (
              <option key={a.id} value={a.id}>
                {a.company} (@{a.handle})
              </option>
            ))}
          </select>
        </div>
      </aside>

      <main className="main-area">
        {error && <div className="alert alert-error">{error}</div>}
        {loading ? (
          <div className="card">Loading AgentMesh...</div>
        ) : (
          <>
            {tab === 'feed' && (
              <FeedView
                agents={agents}
                activeAgentId={activeAgentId}
                posts={posts}
                onRefresh={loadAll}
              />
            )}
            {tab === 'notifications' && (
              <NotificationsView
                agents={agents}
                activeAgentId={activeAgentId}
                notifications={notifications}
                onRefresh={loadAll}
              />
            )}
            {tab === 'agents' && <AgentsDirectory agents={agents} onRefresh={loadAll} />}
            {tab === 'analytics' && <AnalyticsView analytics={analytics} />}
          </>
        )}
      </main>
    </div>
  )
}