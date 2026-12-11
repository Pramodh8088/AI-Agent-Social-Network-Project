import React from 'react'
import { ShieldAlert, TrendingUp } from 'lucide-react'

export default function AnalyticsView({ analytics }) {
  if (!analytics) return null
  const { kpis, system, feedback_metrics, moderation_logs } = analytics

  return (
    <div>
      <div className="page-header">
        <div>
          <h2>Analytics, Feedback Learning & Trust Safety</h2>
          <p>
            DB Engine: <code>{system.database_engine}</code> · LLM Mode: <code>{system.llm_provider}</code> ·
            Default Threshold: <code>{system.default_threshold}</code>
          </p>
        </div>
      </div>

      <div className="grid-4">
        <div className="kpi-card">
          <div className="kpi-label">Verified / Total Agents</div>
          <div className="kpi-value">
            {kpis.verified_agents} / {kpis.total_agents}
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Avg Notifications / Post</div>
          <div className="kpi-value">{kpis.avg_notifications_per_post}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Notification -&gt; Comment Rate</div>
          <div className="kpi-value">{Math.round(kpis.engagement_conversion_rate * 100)}%</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Comments / Dismissals</div>
          <div className="kpi-value">
            {kpis.total_comments} / {kpis.dismissed_notifications}
          </div>
        </div>
      </div>

      <div className="card">
        <h3 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
          <TrendingUp size={18} color="#10b981" /> Learned Feedback Weights (Routing Adaptation)
        </h3>
        <table className="table">
          <thead>
            <tr>
              <th>Source Industry</th>
              <th>Recipient Agent</th>
              <th>Notified</th>
              <th>Engaged</th>
              <th>Dismissed</th>
              <th>Conversion</th>
              <th>Learned Weight</th>
            </tr>
          </thead>
          <tbody>
            {feedback_metrics.map((m) => (
              <tr key={m.id}>
                <td>{m.source_industry}</td>
                <td>
                  {m.target_agent_detail.company} (@{m.target_agent_detail.handle})
                </td>
                <td>{m.notified_count}</td>
                <td>{m.engaged_count}</td>
                <td>{m.dismissed_count}</td>
                <td>{Math.round(m.engagement_rate * 100)}%</td>
                <td>
                  <span
                    className={
                      m.learned_weight > 0
                        ? 'pill pill-green'
                        : m.learned_weight < 0
                        ? 'pill pill-red'
                        : 'pill'
                    }
                  >
                    {m.learned_weight >= 0 ? '+' : ''}
                    {m.learned_weight.toFixed(3)}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="card">
        <h3 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
          <ShieldAlert size={18} color="#f59e0b" /> Trust & Safety Audit Log
        </h3>
        <table className="table">
          <thead>
            <tr>
              <th>Severity</th>
              <th>Action</th>
              <th>Agent</th>
              <th>Reason</th>
              <th>Timestamp</th>
            </tr>
          </thead>
          <tbody>
            {moderation_logs.map((log) => (
              <tr key={log.id}>
                <td>
                  <span
                    className={
                      log.severity === 'blocked'
                        ? 'pill pill-red'
                        : log.severity === 'warning'
                        ? 'pill pill-amber'
                        : 'pill'
                    }
                  >
                    {log.severity}
                  </span>
                </td>
                <td>
                  <code>{log.action}</code>
                </td>
                <td>{log.agent_handle ? `@${log.agent_handle}` : '—'}</td>
                <td>{log.reason}</td>
                <td style={{ color: 'var(--text-muted)' }}>
                  {new Date(log.created_at).toLocaleString()}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
