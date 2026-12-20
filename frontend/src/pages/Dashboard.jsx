import { useEffect, useState } from 'react';
import {
  AlertCircle,
  Boxes,
  Building2,
  CheckCircle2,
  CloudSnow,
  Package,
  RefreshCw,
  Truck,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext.jsx';
import MetricCard from '../components/MetricCard.jsx';
import StatusBadge from '../components/StatusBadge.jsx';
import EmptyState from '../components/EmptyState.jsx';

export default function Dashboard({ onNavigate }) {
  const { api, user } = useAuth();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const load = async () => {
    setLoading(true);
    setError('');
    try {
      const res = await api.getDashboard();
      setData(res);
    } catch (err) {
      setData(null);
      setError(err.message || 'Unable to reach the WarmRoute API.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [api]);

  if (loading && !data) {
    return (
      <div className="stack-md">
        <div className="kpi-grid-6">
          {[1, 2, 3, 4, 5, 6].map((i) => (
            <div key={i} className="metric-card" style={{ minHeight: 108 }}>
              <div className="skeleton-line" style={{ width: '60%', height: 12 }} />
              <div className="skeleton-line" style={{ width: '40%', height: 26, marginTop: 8 }} />
              <div className="skeleton-line" style={{ width: '75%', height: 11, marginTop: 4 }} />
            </div>
          ))}
        </div>
        <div className="card card-body" style={{ color: '#64748b' }}>
          Loading live operational records…
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="card card-body">
        <div className="alert alert-danger" style={{ marginBottom: 14 }}>
          <AlertCircle size={18} style={{ flexShrink: 0 }} />
          <div>
            <strong>Unable to load dashboard data</strong>
            <p style={{ marginTop: 4 }}>{error}</p>
            <p style={{ marginTop: 4, fontSize: 12 }}>
              WarmRoute does not display placeholder or sample metrics when live backend data is unavailable.
            </p>
          </div>
        </div>
        <button type="button" className="btn btn-primary" onClick={load}>
          <RefreshCw size={15} /> Retry
        </button>
      </div>
    );
  }

  const m = data.metrics;
  const weather = data.weather;
  const maxBar = Math.max(
    1,
    ...data.inventory_summary.map((r) => Math.max(r.available_qty, r.unmet_demand, r.distributed_qty))
  );

  const primaryAction = (() => {
    if (user.role === 'admin') return { label: 'Open Smart Matching', target: 'matching' };
    if (user.role === 'donor') return { label: 'Register Donation', target: 'donations' };
    if (user.role === 'shelter') return { label: 'Manage Requests', target: 'shelters' };
    return { label: 'View Delivery Tasks', target: 'deliveries' };
  })();

  const hasWeatherReading = weather && weather.temperature_c !== null && weather.temperature_c !== undefined;

  return (
    <div>
      {weather?.warning && (
        <div className="alert alert-warning">
          <CloudSnow size={17} style={{ flexShrink: 0 }} />
          <div style={{ flex: 1 }}>
            <strong>Weather Advisory:</strong> {weather.warning}
          </div>
          {user.role === 'admin' && (
            <button type="button" className="btn btn-sm" onClick={() => onNavigate('settings')}>
              Configure Weather
            </button>
          )}
        </div>
      )}

      {m.stale_requests_count > 0 && (user.role === 'admin' || user.role === 'shelter') && (
        <div className="alert alert-warning">
          <AlertCircle size={17} style={{ flexShrink: 0 }} />
          <div style={{ flex: 1 }}>
            <strong>NeedFresh Reconfirmation Required:</strong> {m.stale_requests_count} active shelter request(s) must be reconfirmed before allocation.
          </div>
          <button type="button" className="btn btn-sm" onClick={() => onNavigate('shelters')}>
            Review Requests
          </button>
        </div>
      )}

      <div className="toolbar" style={{ marginBottom: 14 }}>
        <span style={{ fontSize: 13, color: '#475569' }}>
          Live operational summary sourced directly from backend records.
        </span>
        <div className="row-actions">
          <button type="button" className="btn btn-sm" onClick={load} disabled={loading}>
            <RefreshCw size={14} /> Refresh
          </button>
          <button type="button" className="btn btn-sm btn-primary" onClick={() => onNavigate(primaryAction.target)}>
            {primaryAction.label}
          </button>
        </div>
      </div>

      <div className="kpi-grid-6">
        <MetricCard
          label="Total Donations"
          value={m.total_donated_units}
          sub={`${m.total_donations_count} donation batches`}
          icon={Package}
        />
        <MetricCard
          label="Available Inventory"
          value={m.available_inventory_units}
          sub={`${m.reserved_inventory_units} reserved for dispatch`}
          icon={Boxes}
        />
        <MetricCard
          label="Shelters Requesting"
          value={m.shelters_requesting_support}
          sub={`of ${m.total_shelters} registered shelters`}
          icon={Building2}
        />
        <MetricCard
          label="Urgent Requests"
          value={m.urgent_requests_count}
          sub={`${m.open_requests_count} total open requests`}
          icon={AlertCircle}
          tone="orange"
        />
        <MetricCard
          label="Active Deliveries"
          value={m.active_deliveries_count}
          sub="Pending, pickup & transit"
          icon={Truck}
        />
        <MetricCard
          label="Completed Deliveries"
          value={m.completed_deliveries_count}
          sub={`${m.distributed_units} units verified`}
          icon={CheckCircle2}
          tone="green"
        />
      </div>

      <div className="two-col">
        <section className="card">
          <div className="card-header">
            <div>
              <h2>Priority Shelter Requests</h2>
              <p>Ranked by urgency level and remaining supply deficit</p>
            </div>
            {(user.role === 'admin' || user.role === 'shelter') && (
              <button type="button" className="btn btn-sm" onClick={() => onNavigate(user.role === 'admin' ? 'matching' : 'shelters')}>
                {user.role === 'admin' ? 'Run WarmMatch' : 'View Shelters'}
              </button>
            )}
          </div>
          {data.priority_requests.length === 0 ? (
            <EmptyState
              icon={Building2}
              title="No open shelter requests"
              description="Active winter supply requests from registered shelters will appear here."
            />
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Shelter</th>
                    <th>Category</th>
                    <th>Remaining Need</th>
                    <th>Urgency</th>
                    <th>Freshness</th>
                  </tr>
                </thead>
                <tbody>
                  {data.priority_requests.map((req) => (
                    <tr key={req.request_id}>
                      <td>
                        <strong>{req.shelter_name}</strong>
                        <span className="cell-sub">{req.request_id} · {req.people_needing_support} people</span>
                      </td>
                      <td>{req.category}</td>
                      <td>
                        <strong>{req.remaining_need}</strong>
                        <span className="cell-sub">of {req.required_qty} needed</span>
                      </td>
                      <td><StatusBadge status={req.urgency} /></td>
                      <td><StatusBadge status={req.freshness?.status} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="card">
          <div className="card-header">
            <div>
              <h2>Recent Activity</h2>
              <p>
                {user.role === 'admin'
                  ? 'System-wide audit events across inventory, matching & deliveries'
                  : 'Recent operational events scoped to your role'}
              </p>
            </div>
            <button type="button" className="btn btn-sm" onClick={load} title="Refresh">
              <RefreshCw size={14} />
            </button>
          </div>
          <div className="activity-list">
            {data.recent_activities.length === 0 ? (
              <EmptyState
                icon={CheckCircle2}
                title="No recent activity recorded"
                description="Operational events will be logged here as actions occur."
              />
            ) : (
              data.recent_activities.map((item) => (
                <div key={item.audit_id} className="activity-item">
                  <div style={{ fontSize: 13, fontWeight: 500, color: '#0f223d' }}>
                    {item.details}
                  </div>
                  <div className="activity-meta">
                    <span>{item.actor_name} · {item.action.replaceAll('_', ' ')}</span>
                    <span>{new Date(item.timestamp).toLocaleString()}</span>
                  </div>
                </div>
              ))
            )}
          </div>
        </section>
      </div>

      <div className="two-col">
        <section className="card">
          <div className="card-header">
            <div>
              <h2>Supply vs. Demand by Category</h2>
              <p>Available inventory compared directly with open shelter demand</p>
            </div>
            <div className="chart-legend">
              <span><i style={{ background: '#1e56a0' }} /> Available</span>
              <span><i style={{ background: '#c25e00' }} /> Demand</span>
            </div>
          </div>
          {data.inventory_summary.length === 0 ? (
            <EmptyState
              icon={Boxes}
              title="No inventory records yet"
              description="Register donations to track stock availability against demand."
            />
          ) : (
            <div className="card-body stack-sm">
              {data.inventory_summary.map((row) => {
                const availPct = Math.round((row.available_qty / maxBar) * 100);
                const demandPct = Math.round((row.unmet_demand / maxBar) * 100);
                const deficit = row.unmet_demand > row.available_qty;
                return (
                  <div key={row.category} className="chart-row">
                    <div className="chart-row-head">
                      <strong>{row.category}</strong>
                      <span style={{ fontSize: 12, color: deficit ? '#c25e00' : '#475569' }}>
                        {row.available_qty} avail · {row.reserved_qty} reserved · {row.distributed_qty} delivered ·{' '}
                        <strong>{row.unmet_demand} demand</strong>
                      </span>
                    </div>
                    <div className="bar-pair">
                      <div className="progress-track">
                        <div className="progress-fill" style={{ width: `${availPct}%` }} />
                      </div>
                      <div className="progress-track">
                        <div className="progress-fill orange" style={{ width: `${demandPct}%` }} />
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>

        <section className="card">
          <div className="card-header">
            <div>
              <h2>Distribution Statistics</h2>
              <p>Fulfillment progress and verified weather input</p>
            </div>
          </div>
          <div className="card-body stack-md">
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6, fontSize: 13 }}>
                <span>Stock Utilization (Reserved + Distributed)</span>
                <strong>{data.distribution_stats.utilization_rate_pct}%</strong>
              </div>
              <div className="progress-track">
                <div className="progress-fill" style={{ width: `${Math.min(100, data.distribution_stats.utilization_rate_pct)}%` }} />
              </div>
            </div>
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6, fontSize: 13 }}>
                <span>Verified Fulfillment Rate</span>
                <strong>{data.distribution_stats.fulfillment_rate_pct}%</strong>
              </div>
              <div className="progress-track">
                <div className="progress-fill green" style={{ width: `${Math.min(100, data.distribution_stats.fulfillment_rate_pct)}%` }} />
              </div>
            </div>

            <div style={{ borderTop: '1px solid #e2e8f0', paddingTop: 14 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <CloudSnow size={20} color="#1e56a0" />
                  <div>
                    <div style={{ fontWeight: 600 }}>
                      {hasWeatherReading ? `${weather.temperature_c}°C` : 'No weather reading'} · {weather?.condition || 'Not configured'}
                    </div>
                    <div style={{ fontSize: 12, color: '#64748b' }}>
                      Severity score: {weather?.score ?? 0}/100 · {weather?.verified ? 'Verified' : 'Unverified'}
                    </div>
                  </div>
                </div>
                <StatusBadge
                  status={
                    weather?.verified && !weather?.is_stale
                      ? 'VERIFIED'
                      : hasWeatherReading
                        ? 'DEGRADED'
                        : 'UNVERIFIED'
                  }
                  label={
                    weather?.verified && !weather?.is_stale
                      ? 'Verified'
                      : hasWeatherReading
                        ? 'Check Feed'
                        : 'Unverified'
                  }
                />
              </div>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
