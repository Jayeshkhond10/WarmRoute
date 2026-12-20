import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  CloudSnow,
  GitCompareArrows,
  Play,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext.jsx';
import StatusBadge from '../components/StatusBadge.jsx';
import Modal from '../components/Modal.jsx';
import EmptyState from '../components/EmptyState.jsx';

export default function SmartMatching({ onNavigate }) {
  const { api, user } = useAuth();
  const [matchResult, setMatchResult] = useState(null);
  const [allocations, setAllocations] = useState([]);
  const [running, setRunning] = useState(false);
  const [actionBusy, setActionBusy] = useState('');
  const [error, setError] = useState('');
  const [feedback, setFeedback] = useState('');
  const [reviewItem, setReviewItem] = useState(null);
  const [rejectReason, setRejectReason] = useState('');

  const isAdmin = user.role === 'admin';

  const loadHistory = async () => {
    try {
      if (user.role !== 'volunteer') {
        const res = await api.listAllocations();
        setAllocations(res.items || []);
      }
    } catch {
      // Non-admins may not have access to all allocation records
    }
  };

  useEffect(() => {
    loadHistory();
  }, [api]);

  const handleRun = async () => {
    setRunning(true);
    setError('');
    setFeedback('');
    try {
      const res = await api.runWarmMatch();
      setMatchResult(res);
      setFeedback(
        `WarmMatch completed: evaluated ${res.summary.total_evaluated_requests} eligible requests and generated ${res.summary.recommendations_count} explainable recommendation(s). No inventory has been reserved until you approve.`
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setRunning(false);
    }
  };

  const handleApprove = async (rec) => {
    const key = `${rec.request_id}-${rec.donation_id}`;
    setActionBusy(key);
    setError('');
    setFeedback('');
    try {
      const res = await api.approveAllocation({
        request_id: rec.request_id,
        donation_id: rec.donation_id,
        quantity: rec.recommended_qty,
        priority_score: rec.priority_score,
        explanation: rec.explanation,
      });
      setFeedback(
        `StockLock approved ${res.allocation.allocated_qty} ${res.allocation.category} from ${rec.donation_id} for ${rec.shelter_name}. Delivery ${res.delivery.delivery_id} created.`
      );
      setReviewItem(null);
      await loadHistory();
      // Re-run WarmMatch so remaining recommendations reflect updated real stock
      const refreshed = await api.runWarmMatch();
      setMatchResult(refreshed);
    } catch (err) {
      setError(err.message);
    } finally {
      setActionBusy('');
    }
  };

  const handleReject = async (rec) => {
    const key = `${rec.request_id}-${rec.donation_id}`;
    setActionBusy(key);
    setError('');
    setFeedback('');
    try {
      await api.rejectAllocation({
        request_id: rec.request_id,
        donation_id: rec.donation_id,
        quantity: rec.recommended_qty,
        reason: rejectReason.trim() || 'Deferred by coordinator after review',
      });
      setFeedback(`Recorded rejection/deferral for ${rec.shelter_name} (${rec.request_id}).`);
      setReviewItem(null);
      setRejectReason('');
      await loadHistory();
    } catch (err) {
      setError(err.message);
    } finally {
      setActionBusy('');
    }
  };

  return (
    <div>
      {error && <div className="alert alert-danger">{error}</div>}
      {feedback && <div className="alert alert-success">{feedback}</div>}

      <section className="card" style={{ marginBottom: 20 }}>
        <div className="card-header">
          <div>
            <h2>WarmMatch Engine</h2>
            <p>
              Explainable priority formula:{' '}
              <span className="mono">Priority = 0.30U + 0.25N + 0.20S + 0.15W + 0.10D</span>{' '}
              (weights configurable in Settings). Allocations require explicit coordinator approval and atomic StockLock validation.
            </p>
          </div>
          <div className="row-actions">
            {isAdmin ? (
              <button type="button" className="btn btn-primary" onClick={handleRun} disabled={running}>
                <Play size={15} />
                {running ? 'Running WarmMatch…' : 'Run WarmMatch'}
              </button>
            ) : (
              <span className="badge badge-neutral">Admin approval required</span>
            )}
          </div>
        </div>
        {matchResult && (
          <div className="card-body">
            <div style={{ display: 'flex', gap: 18, flexWrap: 'wrap', fontSize: 13 }}>
              <span><strong>{matchResult.summary.total_evaluated_requests}</strong> eligible requests</span>
              <span><strong>{matchResult.summary.recommendations_count}</strong> match recommendations</span>
              <span><strong>{matchResult.summary.total_recommended_units}</strong> recommended units</span>
              <span><strong>{matchResult.summary.stale_blocked_count}</strong> blocked by NeedFresh</span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, color: '#475569' }}>
                <CloudSnow size={14} />
                Weather score: <strong>{matchResult.weather.score}/100</strong>
                {!matchResult.weather.verified && ' (Unverified)'}
                {matchResult.weather.is_stale && ' (Stale)'}
              </span>
            </div>
            {matchResult.weather.warning && (
              <div className="alert alert-warning" style={{ marginTop: 12, marginBottom: 0 }}>
                <AlertTriangle size={15} />
                <span>{matchResult.weather.warning}</span>
              </div>
            )}
          </div>
        )}
      </section>

      {!matchResult ? (
        <section className="card" style={{ marginBottom: 20 }}>
          <EmptyState
            icon={GitCompareArrows}
            title={isAdmin ? 'Ready to compute winter relief matches' : 'WarmMatch runs are managed by NGO Coordinators'}
            description={
              isAdmin
                ? 'Click "Run WarmMatch" to score eligible shelter requests, check freshness via NeedFresh, avoid duplicate inventory use, and inspect transparent explanations.'
                : 'View approved and historical allocations below.'
            }
            action={isAdmin && (
              <button type="button" className="btn btn-primary" onClick={handleRun} disabled={running}>
                <Play size={15} /> Run WarmMatch
              </button>
            )}
          />
        </section>
      ) : (
        <>
          <section className="card" style={{ marginBottom: 20 }}>
            <div className="card-header">
              <div>
                <h3>Recommended Allocations ({matchResult.recommendations.length})</h3>
                <p>No stock is moved until you review and approve. StockLock revalidates availability server-side.</p>
              </div>
            </div>
            {matchResult.recommendations.length === 0 ? (
              <div className="card-body" style={{ color: '#64748b' }}>
                No matching inventory is currently available for eligible requests.
              </div>
            ) : (
              <div className="stack-md" style={{ padding: 18 }}>
                {matchResult.recommendations.map((rec) => {
                  const key = `${rec.request_id}-${rec.donation_id}`;
                  const bd = rec.score_breakdown;
                  return (
                    <div
                      key={key}
                      style={{
                        border: '1px solid #e2e8f0',
                        borderRadius: 8,
                        padding: 16,
                        background: '#ffffff',
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 14, flexWrap: 'wrap' }}>
                        <div style={{ flex: 1, minWidth: 260 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginBottom: 4 }}>
                            <span className={`score-pill ${rec.urgency === 'CRITICAL' ? 'high' : ''}`}>
                              {rec.priority_score}
                            </span>
                            <strong>#{rec.rank} · {rec.shelter_name}</strong>
                            <StatusBadge status={rec.urgency} />
                            <StatusBadge status={rec.partial ? 'RECOMMENDED_PARTIAL' : 'RECOMMENDED_FULL'} />
                          </div>
                          <p style={{ fontSize: 13, color: '#334155', marginTop: 6 }}>{rec.explanation}</p>
                          <div style={{ fontSize: 12.5, color: '#475569', marginTop: 6 }}>
                            Source: <span className="mono">{rec.donation_id}</span> ({rec.item_name}) at <strong>{rec.collection_point_name}</strong>
                            {rec.distance_km !== null && ` · ${rec.distance_km} km`}
                            {' · '}Recommended qty: <strong>{rec.recommended_qty} {rec.category}</strong>
                          </div>
                        </div>
                        <div className="row-actions">
                          <button type="button" className="btn btn-sm" onClick={() => { setReviewItem(rec); setRejectReason(''); }}>
                            Review Details
                          </button>
                          <button
                            type="button"
                            className="btn btn-sm btn-success"
                            disabled={actionBusy === key}
                            onClick={() => handleApprove(rec)}
                          >
                            <CheckCircle2 size={14} />
                            {actionBusy === key ? 'Reserving…' : 'Approve Allocation'}
                          </button>
                        </div>
                      </div>

                      <div className="factor-grid">
                        <div className="factor-box">
                          <span>Urgency ({(bd.urgency.weight * 100).toFixed(0)}%)</span>
                          <strong>{bd.urgency.raw} → +{bd.urgency.weighted}</strong>
                        </div>
                        <div className="factor-box">
                          <span>Need ({(bd.need.weight * 100).toFixed(0)}%)</span>
                          <strong>{bd.need.raw} → +{bd.need.weighted}</strong>
                        </div>
                        <div className="factor-box">
                          <span>Shortage ({(bd.shortage.weight * 100).toFixed(0)}%)</span>
                          <strong>{bd.shortage.raw} → +{bd.shortage.weighted}</strong>
                        </div>
                        <div className="factor-box">
                          <span>Weather ({(bd.weather.weight * 100).toFixed(0)}%)</span>
                          <strong>{bd.weather.raw} → +{bd.weather.weighted}</strong>
                        </div>
                        <div className="factor-box">
                          <span>Proximity ({(bd.proximity.weight * 100).toFixed(0)}%)</span>
                          <strong>{bd.proximity.raw} → +{bd.proximity.weighted}</strong>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {matchResult.deferred_or_rejected.length > 0 && (
            <section className="card" style={{ marginBottom: 20 }}>
              <div className="card-header">
                <div>
                  <h3>Deferred &amp; Blocked Requests ({matchResult.deferred_or_rejected.length})</h3>
                  <p>Explicit reasons why these requests were not fully allocated in this run</p>
                </div>
              </div>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Request</th>
                      <th>Shelter</th>
                      <th>Category</th>
                      <th>Unmet Qty</th>
                      <th>Reason Code</th>
                      <th>Explanation</th>
                    </tr>
                  </thead>
                  <tbody>
                    {matchResult.deferred_or_rejected.map((rej, idx) => (
                      <tr key={`${rej.request_id}-${idx}`}>
                        <td className="mono">{rej.request_id}</td>
                        <td><strong>{rej.shelter_name}</strong></td>
                        <td>{rej.category}</td>
                        <td>{rej.remaining_need}</td>
                        <td><StatusBadge status={rej.reason_code === 'STALE_REQUEST' ? 'STALE' : 'DEFERRED_NO_STOCK'} label={rej.reason_code.replaceAll('_', ' ')} /></td>
                        <td style={{ maxWidth: 420 }}>{rej.reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </>
      )}

      {user.role !== 'volunteer' && (
        <section className="card">
          <div className="card-header">
            <div>
              <h3>Allocation History ({allocations.length})</h3>
              <p>Audited decisions recorded with StockLock reservation status</p>
            </div>
            <button type="button" className="btn btn-sm" onClick={() => onNavigate('deliveries')}>
              View Deliveries
            </button>
          </div>
          <div className="table-wrap">
            {allocations.length === 0 ? (
              <div className="card-body" style={{ color: '#64748b' }}>No allocations recorded yet.</div>
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>Allocation ID</th>
                    <th>Shelter</th>
                    <th>Source Batch</th>
                    <th>Qty</th>
                    <th>Score</th>
                    <th>Status</th>
                    <th>Approved By</th>
                  </tr>
                </thead>
                <tbody>
                  {allocations.map((a) => (
                    <tr key={a.allocation_id}>
                      <td className="mono">{a.allocation_id}</td>
                      <td>
                        <strong>{a.shelter_name}</strong>
                        <span className="cell-sub mono">{a.request_id}</span>
                      </td>
                      <td>
                        <span className="mono">{a.donation_id || '—'}</span>
                        <span className="cell-sub">{a.category}</span>
                      </td>
                      <td><strong>{a.allocated_qty}</strong></td>
                      <td>{a.priority_score ?? '—'}</td>
                      <td><StatusBadge status={a.status} /></td>
                      <td>
                        {a.approved_by}
                        {a.decision_reason && <span className="cell-sub">{a.decision_reason}</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </section>
      )}

      {reviewItem && (
        <Modal title={`Review Recommendation: ${reviewItem.shelter_name}`} wide onClose={() => setReviewItem(null)}>
          <div className="alert alert-info">
            <ShieldCheck size={17} style={{ flexShrink: 0 }} />
            <span>
              Approving runs an atomic <strong>StockLock</strong> reservation confirming donation <span className="mono">{reviewItem.donation_id}</span> still has at least {reviewItem.recommended_qty} {reviewItem.category} available.
            </span>
          </div>

          <div className="form-grid" style={{ marginBottom: 14 }}>
            <div><span className="cell-sub">Request ID</span><strong className="mono">{reviewItem.request_id}</strong></div>
            <div><span className="cell-sub">Priority Score</span><strong>{reviewItem.priority_score} / 100</strong></div>
            <div><span className="cell-sub">Collection Hub</span><strong>{reviewItem.collection_point_name}</strong></div>
            <div><span className="cell-sub">Distance</span><strong>{reviewItem.distance_km ?? 'N/A'} km</strong></div>
            <div style={{ gridColumn: '1 / -1' }}>
              <span className="cell-sub">Explanation</span>
              <p style={{ marginTop: 4 }}>{reviewItem.explanation}</p>
            </div>
          </div>

          <div className="form-field">
            <label>Rejection / Deferral Reason (only if rejecting)</label>
            <input
              type="text"
              className="input"
              placeholder="e.g., Holding stock for incoming cold-wave alert in North zone"
              value={rejectReason}
              onChange={(e) => setRejectReason(e.target.value)}
            />
          </div>

          <div className="form-actions">
            <button type="button" className="btn btn-danger" onClick={() => handleReject(reviewItem)}>
              <XCircle size={15} /> Reject Recommendation
            </button>
            <button type="button" className="btn btn-success" onClick={() => handleApprove(reviewItem)}>
              <CheckCircle2 size={15} /> Approve &amp; Reserve Stock
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}
