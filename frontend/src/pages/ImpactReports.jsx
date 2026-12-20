import { useEffect, useState } from 'react';
import { AlertCircle, BarChart3, CheckCircle2, Download, Package, RefreshCw, Users } from 'lucide-react';
import { useAuth } from '../context/AuthContext.jsx';
import MetricCard from '../components/MetricCard.jsx';
import EmptyState from '../components/EmptyState.jsx';

export default function ImpactReports() {
  const { api, user } = useAuth();
  const [report, setReport] = useState(null);
  const [audits, setAudits] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const load = async () => {
    setLoading(true);
    setError('');
    try {
      const rep = await api.getReportsSummary();
      setReport(rep);
      if (user.role === 'admin') {
        const aud = await api.listAuditLogs(50);
        setAudits(aud.items || []);
      }
    } catch (err) {
      setReport(null);
      setError(err.message || 'Unable to load impact report.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [api, user.role]);

  const exportCsv = () => {
    if (!report) return;
    const headers = ['Category', 'Donated', 'Available', 'Reserved', 'Distributed', 'Requested', 'Fulfilled'];
    const rows = report.category_breakdown.map((r) => [
      r.category, r.donated, r.available, r.reserved, r.distributed, r.requested, r.fulfilled,
    ]);
    const csv = [headers, ...rows].map((row) => row.join(',')).join('\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `warmroute-impact-report-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  if (loading) return <div className="card card-body">Generating reports from live backend records…</div>;
  if (error) {
    return (
      <div className="card card-body">
        <div className="alert alert-danger" style={{ marginBottom: 12 }}>
          <AlertCircle size={17} />
          <span>{error}</span>
        </div>
        <button type="button" className="btn btn-primary" onClick={load}>
          <RefreshCw size={15} /> Retry
        </button>
      </div>
    );
  }

  const t = report.totals;

  return (
    <div>
      <div className="toolbar">
        <span style={{ fontSize: 13, color: '#475569' }}>
          {report.demo_mode
            ? 'Local DEMO dataset summary — reflects current InMemoryStore state.'
            : 'Production relief impact summary aggregated from live AWS DynamoDB records.'}
        </span>
        <div className="row-actions">
          <button type="button" className="btn" onClick={load}>
            <RefreshCw size={15} /> Refresh
          </button>
          <button type="button" className="btn" onClick={exportCsv} disabled={report.category_breakdown.length === 0}>
            <Download size={15} /> Export Category CSV
          </button>
        </div>
      </div>

      <div className="kpi-grid">
        <MetricCard label="Total Units Donated" value={t.donated_units} sub={`${t.available_units} currently available`} icon={Package} />
        <MetricCard label="Verified Units Delivered" value={t.distributed_units} sub={`${t.verified_deliveries} Proof of Warmth handoffs`} icon={CheckCircle2} tone="green" />
        <MetricCard label="People at Active Shelters" value={t.people_covered_by_active_shelters} sub={`${t.reserved_units} units currently reserved in transit`} icon={Users} />
      </div>

      <section className="card" style={{ marginBottom: 20 }}>
        <div className="card-header">
          <div>
            <h2 style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <BarChart3 size={18} color="#1e56a0" />
              Category Supply vs. Demand Breakdown
            </h2>
            <p>Live totals aggregated directly from donations and shelter requests</p>
          </div>
        </div>
        {report.category_breakdown.length === 0 ? (
          <EmptyState icon={BarChart3} title="No category data yet" description="Donation and request records will populate this breakdown automatically." />
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Category</th>
                  <th>Donated</th>
                  <th>Available</th>
                  <th>Reserved</th>
                  <th>Distributed</th>
                  <th>Requested</th>
                  <th>Fulfillment Progress</th>
                </tr>
              </thead>
              <tbody>
                {report.category_breakdown.map((row) => {
                  const pct = row.requested > 0 ? Math.min(100, Math.round((row.fulfilled / row.requested) * 100)) : 0;
                  return (
                    <tr key={row.category}>
                      <td><strong>{row.category}</strong></td>
                      <td>{row.donated}</td>
                      <td>{row.available}</td>
                      <td>{row.reserved}</td>
                      <td>{row.distributed}</td>
                      <td>{row.requested}</td>
                      <td style={{ minWidth: 160 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                          <div className="progress-track" style={{ flex: 1 }}>
                            <div className="progress-fill green" style={{ width: `${pct}%` }} />
                          </div>
                          <span style={{ fontSize: 12, width: 34 }}>{pct}%</span>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="card" style={{ marginBottom: 20 }}>
        <div className="card-header">
          <div>
            <h3>Shelter Impact Summary</h3>
            <p>Supplies requested and verified delivered per shelter</p>
          </div>
        </div>
        {report.shelter_impact.length === 0 ? (
          <EmptyState icon={Users} title="No shelters registered yet" />
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Shelter</th>
                  <th>Area</th>
                  <th>People Supported</th>
                  <th>Total Requested</th>
                  <th>Total Delivered</th>
                  <th>Verified Handoffs</th>
                </tr>
              </thead>
              <tbody>
                {report.shelter_impact.map((s) => (
                  <tr key={s.shelter_id}>
                    <td><strong>{s.shelter_name}</strong></td>
                    <td>{s.area}</td>
                    <td>{s.people_needing_support}</td>
                    <td>{s.total_requested}</td>
                    <td><strong>{s.total_delivered}</strong></td>
                    <td>{s.verified_deliveries}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {user.role === 'admin' && (
        <section className="card">
          <div className="card-header">
            <div>
              <h3>System Audit Trail</h3>
              <p>Immutable chronological record of donations, matching runs, StockLock approvals &amp; verifications</p>
            </div>
          </div>
          {audits.length === 0 ? (
            <div className="card-body" style={{ color: '#64748b' }}>No audit events recorded yet.</div>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Timestamp</th>
                    <th>Action</th>
                    <th>Actor</th>
                    <th>Target</th>
                    <th>Details</th>
                  </tr>
                </thead>
                <tbody>
                  {audits.map((a) => (
                    <tr key={a.audit_id}>
                      <td style={{ whiteSpace: 'nowrap', fontSize: 12 }}>{new Date(a.timestamp).toLocaleString()}</td>
                      <td className="mono">{a.action}</td>
                      <td>{a.actor_name} <span className="cell-sub">{a.actor_role}</span></td>
                      <td className="mono">{a.target_id}</td>
                      <td>{a.details}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
