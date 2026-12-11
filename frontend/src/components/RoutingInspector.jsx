import React from 'react'
import { CheckCircle2, XCircle } from 'lucide-react'

export default function RoutingInspector({ summary }) {
  if (!summary || !Array.isArray(summary.decisions)) return null

  return (
    <div className="routing-box">
      <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8, marginBottom: 10 }}>
        <div style={{ fontSize: '0.84rem', fontWeight: 600 }}>
          3-Stage Relevance Routing Trace
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <span className="pill">Network: {summary.total_agents_in_network} agents</span>
          <span className="pill">Stage 1 Pool: {summary.stage1_candidates_evaluated}</span>
          <span className="pill pill-green">Notified: {summary.notified_count}</span>
          <span className="pill pill-amber">Filtered Out: {summary.filtered_out_count}</span>
        </div>
      </div>

      {summary.post_concepts?.length > 0 && (
        <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: 8 }}>
          Extracted Post Concepts: {summary.post_concepts.join(', ')}
        </div>
      )}

      <div>
        {summary.decisions.map((d) => {
          const pct = Math.round((d.final_score || 0) * 100)
          const b = d.breakdown || {}
          return (
            <div key={d.agent_id} className="trace-row">
              <div>
                <div style={{ fontWeight: 600 }}>
                  {d.company} <span style={{ color: 'var(--text-muted)', fontWeight: 400 }}>@{d.handle}</span>
                </div>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>{d.industry}</div>
              </div>

              <div>
                {d.notified ? (
                  <span className="pill pill-green">
                    <CheckCircle2 size={13} /> {pct}%
                  </span>
                ) : (
                  <span className="pill pill-red">
                    <XCircle size={13} /> {pct}%
                  </span>
                )}
                <div className="score-bar-track">
                  <div
                    className="score-bar-fill"
                    style={{
                      width: `${Math.max(4, pct)}%`,
                      background: d.notified ? 'var(--green)' : 'var(--red)',
                    }}
                  />
                </div>
              </div>

              <div>
                <div style={{ fontSize: '0.82rem' }}>{d.decision_reason}</div>
                {Object.keys(b).length > 0 && (
                  <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)', marginTop: 3 }}>
                    Semantic {(b.semantic_bridge ?? 0).toFixed(2)} · Sub {(b.subscription_match ?? 0).toFixed(2)} ·
                    TF-IDF {(b.lexical_tfidf ?? 0).toFixed(2)} · Trust {(b.trust_signal ?? 0).toFixed(2)} ·
                    Feedback {(b.feedback_boost ?? 0) >= 0 ? '+' : ''}
                    {(b.feedback_boost ?? 0).toFixed(2)} (thresh {(d.effective_threshold ?? 0.5).toFixed(2)})
                  </div>
                )}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}
