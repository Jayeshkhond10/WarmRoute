import { useEffect, useState } from 'react';
import { CheckCircle2, Eye, QrCode, ShieldCheck, Truck, UserCheck } from 'lucide-react';
import { useAuth } from '../context/AuthContext.jsx';
import StatusBadge from '../components/StatusBadge.jsx';
import Modal from '../components/Modal.jsx';
import QrCodeDisplay from '../components/QrCodeDisplay.jsx';
import EmptyState from '../components/EmptyState.jsx';

export default function Deliveries() {
  const { api, user } = useAuth();
  const [deliveries, setDeliveries] = useState([]);
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [feedback, setFeedback] = useState('');

  const [detail, setDetail] = useState(null);
  const [verifyTarget, setVerifyTarget] = useState(null);
  const [qrInput, setQrInput] = useState('');
  const [verifyNote, setVerifyNote] = useState('');
  const [evidenceFile, setEvidenceFile] = useState(null);

  const load = async () => {
    setLoading(true);
    setError('');
    try {
      const res = await api.listDeliveries(statusFilter !== 'ALL' ? { status: statusFilter } : {});
      setDeliveries(res.items || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [api, statusFilter]);

  const openDetail = async (dlv) => {
    try {
      const res = await api.getDelivery(dlv.delivery_id);
      setDetail(res);
    } catch (err) {
      setError(err.message);
    }
  };

  const handleAccept = async (dlv) => {
    setError('');
    setFeedback('');
    try {
      await api.acceptDelivery(dlv.delivery_id);
      setFeedback(`Accepted delivery ${dlv.delivery_id}. Proceed to ${dlv.collection_point_name} for pickup.`);
      await load();
    } catch (err) {
      setError(err.message);
    }
  };

  const handleStatus = async (dlv, nextStatus) => {
    setError('');
    setFeedback('');
    try {
      await api.updateDeliveryStatus(dlv.delivery_id, {
        status: nextStatus,
        note: `Updated to ${nextStatus} by ${user.name}`,
      });
      setFeedback(`Delivery ${dlv.delivery_id} marked as ${nextStatus.replaceAll('_', ' ')}.`);
      await load();
    } catch (err) {
      setError(err.message);
    }
  };

  const openVerify = (dlv) => {
    setVerifyTarget(dlv);
    setQrInput(dlv.qr_token || '');
    setVerifyNote('All items counted and handed over safely.');
    setEvidenceFile(null);
  };

  const handleVerifySubmit = async (e) => {
    e.preventDefault();
    if (!verifyTarget) return;
    setError('');
    setFeedback('');
    try {
      let evidenceKey = '';
      if (evidenceFile) {
        const up = await api.getEvidenceUploadUrl(verifyTarget.delivery_id, {
          filename: evidenceFile.name,
          content_type: evidenceFile.type || 'image/jpeg',
        });
        evidenceKey = up.object_key || '';
        if (up.mode === 's3_presigned' && up.upload_url) {
          let uploadRes;
          try {
            uploadRes = await fetch(up.upload_url, {
              method: 'PUT',
              headers: { 'Content-Type': evidenceFile.type || 'image/jpeg' },
              body: evidenceFile,
            });
          } catch {
            throw new Error('Network error while uploading delivery evidence photo. Delivery was not verified.');
          }
          if (!uploadRes.ok) {
            throw new Error(
              `Evidence photo upload failed (HTTP ${uploadRes.status}). Please retry before verifying delivery.`
            );
          }
        }
      }

      await api.verifyDelivery(verifyTarget.delivery_id, {
        qr_token: qrInput.trim(),
        note: verifyNote.trim(),
        evidence_key: evidenceKey,
      });
      setFeedback(`Proof of Warmth verified for ${verifyTarget.delivery_id}! Reserved stock moved to distributed.`);
      setVerifyTarget(null);
      await load();
    } catch (err) {
      setError(err.message);
    }
  };

  return (
    <div>
      {error && (
        <div className="alert alert-danger" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
          <span>{error}</span>
          <button type="button" className="btn btn-sm" onClick={load}>Retry</button>
        </div>
      )}
      {feedback && <div className="alert alert-success">{feedback}</div>}

      <div className="toolbar">
        <div className="filter-group">
          <select className="select" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} aria-label="Filter delivery status">
            <option value="ALL">All Statuses</option>
            <option value="PENDING">Pending Volunteer</option>
            <option value="READY_FOR_PICKUP">Ready for Pickup</option>
            <option value="PICKED_UP">Picked Up</option>
            <option value="IN_TRANSIT">In Transit</option>
            <option value="DELIVERED">Delivered</option>
            <option value="CANCELLED">Cancelled</option>
          </select>
        </div>
        <div style={{ fontSize: 12.5, color: '#64748b', display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <ShieldCheck size={15} color="#157347" />
          Proof of Warmth QR codes carry only an opaque signed delivery ID (zero beneficiary PII).
        </div>
      </div>

      <section className="card">
        <div className="table-wrap">
          {loading ? (
            <div className="card-body">Loading deliveries…</div>
          ) : deliveries.length === 0 ? (
            <EmptyState
              icon={Truck}
              title="No deliveries found"
              description="Approved WarmMatch allocations automatically create verified delivery tasks."
            />
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Delivery</th>
                  <th>Route (Pickup → Shelter)</th>
                  <th>Supplies</th>
                  <th>Volunteer</th>
                  <th>Status</th>
                  <th>Timestamps</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {deliveries.map((d) => {
                  const canActVol = user.role === 'admin' || (user.role === 'volunteer' && d.volunteer_id === user.user_id);
                  const canVerify =
                    (d.status === 'PICKED_UP' || d.status === 'IN_TRANSIT') &&
                    (canActVol || (user.role === 'shelter' && (!user.shelter_id || user.shelter_id === d.shelter_id)));
                  return (
                    <tr key={d.delivery_id}>
                      <td>
                        <strong className="mono">{d.delivery_id}</strong>
                        <span className="cell-sub mono">{d.donation_id}</span>
                      </td>
                      <td>
                        <strong>{d.collection_point_name}</strong>
                        <span className="cell-sub">→ {d.shelter_name}</span>
                      </td>
                      <td>
                        <strong>{d.quantity}</strong> {d.category}
                      </td>
                      <td>{d.volunteer_name || <span style={{ color: '#64748b' }}>Unassigned</span>}</td>
                      <td><StatusBadge status={d.status} /></td>
                      <td>
                        {d.delivered_at ? (
                          <span style={{ color: '#157347', fontSize: 12 }}>
                            Delivered {new Date(d.delivered_at).toLocaleString()}
                          </span>
                        ) : d.pickup_at ? (
                          <span style={{ fontSize: 12 }}>
                            Picked up {new Date(d.pickup_at).toLocaleString()}
                          </span>
                        ) : (
                          <span className="cell-sub">Created {new Date(d.created_at).toLocaleDateString()}</span>
                        )}
                      </td>
                      <td>
                        <div className="row-actions">
                          <button type="button" className="btn btn-sm" onClick={() => openDetail(d)}>
                            <Eye size={14} /> QR &amp; Audit
                          </button>

                          {d.status === 'PENDING' && (user.role === 'volunteer' || user.role === 'admin') && (
                            <button type="button" className="btn btn-sm btn-primary" onClick={() => handleAccept(d)}>
                              <UserCheck size={14} /> Accept Task
                            </button>
                          )}

                          {d.status === 'READY_FOR_PICKUP' && canActVol && (
                            <button type="button" className="btn btn-sm btn-primary" onClick={() => handleStatus(d, 'PICKED_UP')}>
                              Confirm Pickup
                            </button>
                          )}

                          {d.status === 'PICKED_UP' && canActVol && (
                            <button type="button" className="btn btn-sm" onClick={() => handleStatus(d, 'IN_TRANSIT')}>
                              Start Transit
                            </button>
                          )}

                          {canVerify && (
                            <button type="button" className="btn btn-sm btn-success" onClick={() => openVerify(d)}>
                              <QrCode size={14} /> Verify Delivery
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </section>

      {detail && (
        <Modal title={`Proof of Warmth — ${detail.delivery_id}`} wide onClose={() => setDetail(null)}>
          <div style={{ display: 'flex', gap: 24, flexWrap: 'wrap', marginBottom: 20, alignItems: 'center' }}>
            <div style={{ textAlign: 'center' }}>
              <QrCodeDisplay value={detail.qr_token} size={170} />
              <div className="mono" style={{ fontSize: 11, color: '#64748b', marginTop: 6, maxWidth: 190, wordBreak: 'break-all' }}>
                {detail.qr_token}
              </div>
              <div style={{ fontSize: 11, color: '#157347', marginTop: 3 }}>
                No personal data encoded
              </div>
            </div>

            <div className="form-grid" style={{ flex: 1, minWidth: 260 }}>
              <div><span className="cell-sub">Status</span><StatusBadge status={detail.status} /></div>
              <div><span className="cell-sub">Supplies</span><strong>{detail.quantity} {detail.category}</strong></div>
              <div><span className="cell-sub">Pickup Hub</span><strong>{detail.collection_point_name}</strong></div>
              <div><span className="cell-sub">Destination Shelter</span><strong>{detail.shelter_name}</strong></div>
              <div><span className="cell-sub">Assigned Volunteer</span><strong>{detail.volunteer_name || 'Unassigned'}</strong></div>
              <div><span className="cell-sub">Verification</span><strong>{detail.verification ? `Verified by ${detail.verification.verified_by}` : 'Pending handoff'}</strong></div>
            </div>
          </div>

          <h4 style={{ marginBottom: 10 }}>Audit History</h4>
          <div className="activity-list" style={{ border: '1px solid #e2e8f0', borderRadius: 8 }}>
            {(detail.audit_history || []).length === 0 ? (
              <div style={{ padding: 14, color: '#64748b' }}>No audit entries recorded.</div>
            ) : (
              detail.audit_history.map((a, idx) => (
                <div key={idx} className="activity-item">
                  <div style={{ fontSize: 13 }}>
                    <strong>{a.event.replaceAll('_', ' ')}</strong> — {a.note}
                  </div>
                  <div className="activity-meta">
                    <span>{a.actor_name} ({a.actor_role})</span>
                    <span>{new Date(a.timestamp).toLocaleString()}</span>
                  </div>
                </div>
              ))
            )}
          </div>
        </Modal>
      )}

      {verifyTarget && (
        <Modal title={`Verify Delivery ${verifyTarget.delivery_id}`} onClose={() => setVerifyTarget(null)}>
          <form onSubmit={handleVerifySubmit}>
            <div className="alert alert-info">
              <CheckCircle2 size={17} style={{ flexShrink: 0 }} />
              <span>
                Scan or paste the Proof of Warmth QR token to confirm receipt of <strong>{verifyTarget.quantity} {verifyTarget.category}</strong> at <strong>{verifyTarget.shelter_name}</strong>.
              </span>
            </div>

            <div className="stack-md">
              <div className="form-field">
                <label>QR Verification Token</label>
                <input
                  className="input mono"
                  value={qrInput}
                  onChange={(e) => setQrInput(e.target.value)}
                  required
                />
                <span className="form-hint">Format: WR1.&lt;DELIVERY_ID&gt;.&lt;HMAC_SIGNATURE&gt;</span>
              </div>
              <div className="form-field">
                <label>Condition / Handoff Note</label>
                <textarea
                  className="textarea"
                  rows={2}
                  value={verifyNote}
                  onChange={(e) => setVerifyNote(e.target.value)}
                />
              </div>
              <div className="form-field">
                <label>Optional Delivery Photo Evidence (Amazon S3)</label>
                <input
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  onChange={(e) => setEvidenceFile(e.target.files?.[0] || null)}
                />
                <span className="form-hint">Accepts JPEG, PNG, or WebP. Uses presigned S3 upload when AWS is configured.</span>
              </div>
            </div>

            <div className="form-actions">
              <button type="button" className="btn" onClick={() => setVerifyTarget(null)}>Cancel</button>
              <button type="submit" className="btn btn-success">
                <QrCode size={15} /> Confirm Proof of Warmth
              </button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}
