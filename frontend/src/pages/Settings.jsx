import { useEffect, useState } from 'react';
import { AlertCircle, CloudSnow, RefreshCw, Save, Server, ShieldCheck, Sliders } from 'lucide-react';
import { useAuth } from '../context/AuthContext.jsx';
import StatusBadge from '../components/StatusBadge.jsx';

const SERVICE_STATUS_MAP = {
  connected: { status: 'CONNECTED', label: 'Connected' },
  configured: { status: 'CONFIGURED', label: 'Configured' },
  unavailable: { status: 'UNAVAILABLE', label: 'Unavailable' },
  unverified: { status: 'UNVERIFIED', label: 'Unverified' },
  local_demo: { status: 'LOCAL_DEMO', label: 'Local Demo' },
};

export default function Settings() {
  const { api, user, refreshSystemStatus } = useAuth();
  const [settings, setSettings] = useState(null);
  const [weights, setWeights] = useState({ urgency: 0.30, need: 0.25, shortage: 0.20, weather: 0.15, proximity: 0.10 });
  const [needFreshHours, setNeedFreshHours] = useState(48);
  const [weatherMaxAge, setWeatherMaxAge] = useState(12);
  const [weather, setWeather] = useState({
    city: '',
    temperature_c: '',
    min_temp_c: '',
    wind_chill_c: '',
    condition: '',
    source: '',
    verified: false,
  });
  const [loading, setLoading] = useState(true);
  const [probing, setProbing] = useState(false);
  const [error, setError] = useState('');
  const [feedback, setFeedback] = useState('');

  const isAdmin = user.role === 'admin';

  const load = async (probe = false) => {
    if (probe) setProbing(true);
    else setLoading(true);
    setError('');
    try {
      const res = await api.getSettings(probe);
      setSettings(res);
      if (res.weights) setWeights(res.weights);
      if (res.need_fresh_hours !== undefined) setNeedFreshHours(res.need_fresh_hours);
      if (res.weather_max_age_hours !== undefined) setWeatherMaxAge(res.weather_max_age_hours);
      if (res.weather) {
        setWeather({
          city: res.weather.city || '',
          temperature_c: res.weather.temperature_c ?? '',
          min_temp_c: res.weather.min_temp_c ?? '',
          wind_chill_c: res.weather.wind_chill_c ?? '',
          condition: res.weather.condition || '',
          source: res.weather.source || '',
          verified: Boolean(res.weather.verified),
        });
      }
      if (probe) {
        await refreshSystemStatus(true);
        setFeedback('Live AWS integration health check completed.');
      }
    } catch (err) {
      setError(err.message || 'Failed to load settings from backend.');
    } finally {
      setLoading(false);
      setProbing(false);
    }
  };

  useEffect(() => {
    load(false);
  }, [api]);

  const weightSum = Object.values(weights).reduce((acc, v) => acc + Number(v || 0), 0);

  const handleSave = async (e) => {
    e.preventDefault();
    setError('');
    setFeedback('');
    try {
      const numericWeights = {
        urgency: Number(weights.urgency),
        need: Number(weights.need),
        shortage: Number(weights.shortage),
        weather: Number(weights.weather),
        proximity: Number(weights.proximity),
      };
      await api.updateSettings({
        weights: numericWeights,
        need_fresh_hours: Number(needFreshHours),
        weather_max_age_hours: Number(weatherMaxAge),
        weather: {
          city: weather.city,
          condition: weather.condition,
          source: weather.source,
          verified: Boolean(weather.verified),
          temperature_c: weather.temperature_c === '' ? null : Number(weather.temperature_c),
          min_temp_c: weather.min_temp_c === '' ? null : Number(weather.min_temp_c),
          wind_chill_c: weather.wind_chill_c === '' ? null : Number(weather.wind_chill_c),
        },
      });
      setFeedback('Configuration saved. Future WarmMatch runs will use these parameters.');
      await load(false);
    } catch (err) {
      setError(err.message);
    }
  };

  if (loading && !settings) return <div className="card card-body">Loading system configuration…</div>;

  const integrations = settings?.integrations;
  const overallKey = String(integrations?.overall_status || 'unverified').toUpperCase();

  return (
    <div className="stack-md">
      {error && (
        <div className="alert alert-danger" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <AlertCircle size={16} />
            <span>{error}</span>
          </div>
          <button type="button" className="btn btn-sm" onClick={() => load(false)}>Retry</button>
        </div>
      )}
      {feedback && <div className="alert alert-success">{feedback}</div>}

      <section className="card">
        <div className="card-header">
          <div>
            <h2 style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <ShieldCheck size={18} color="#1e56a0" />
              Environment &amp; Runtime Health
            </h2>
            <p>Determined exclusively by backend environment configuration and AWS API checks</p>
          </div>
          <div className="row-actions">
            <StatusBadge status={integrations?.app_mode === 'PRODUCTION' ? 'VERIFIED' : 'DEGRADED'} label={integrations?.app_mode || 'UNKNOWN'} />
            <StatusBadge status={overallKey} />
            <button type="button" className="btn btn-sm" disabled={probing} onClick={() => load(true)}>
              <RefreshCw size={14} /> {probing ? 'Verifying…' : 'Verify Connections'}
            </button>
          </div>
        </div>
        <div className="card-body">
          <div className="form-grid" style={{ gridTemplateColumns: 'repeat(4, minmax(0, 1fr))' }}>
            <div>
              <span className="cell-sub">Environment Mode</span>
              <strong>{integrations?.app_mode || 'Unknown'}</strong>
            </div>
            <div>
              <span className="cell-sub">Stage</span>
              <strong style={{ textTransform: 'uppercase' }}>{integrations?.environment || '—'}</strong>
            </div>
            <div>
              <span className="cell-sub">AWS Region</span>
              <strong className="mono">{integrations?.aws_region || '—'}</strong>
            </div>
            <div>
              <span className="cell-sub">Last Checked</span>
              <strong>{integrations?.checked_at ? new Date(integrations.checked_at).toLocaleString() : '—'}</strong>
            </div>
          </div>

          {integrations?.config_issues && integrations.config_issues.length > 0 && (
            <div className="alert alert-danger" style={{ marginTop: 14, marginBottom: 0 }}>
              <AlertCircle size={16} style={{ flexShrink: 0 }} />
              <div>
                <strong>Configuration Validation Issues</strong>
                <ul style={{ margin: '4px 0 0 16px', padding: 0, fontSize: 12.5 }}>
                  {integrations.config_issues.map((issue, idx) => (
                    <li key={idx}>{issue}</li>
                  ))}
                </ul>
              </div>
            </div>
          )}
        </div>
      </section>

      <section className="card">
        <div className="card-header">
          <div>
            <h2 style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Server size={18} color="#1e56a0" />
              AWS Cloud Integration Status
            </h2>
            <p>Distinguishes Connected (probed), Configured (not yet probed), Unavailable (failed), and Unverified services. No secrets are ever returned.</p>
          </div>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>AWS Service</th>
                <th>Mode</th>
                <th>Diagnostic Detail</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {integrations?.services &&
                Object.entries(integrations.services).map(([name, info]) => {
                  const badge = SERVICE_STATUS_MAP[info.status] || { status: 'UNVERIFIED', label: info.status || 'Unknown' };
                  return (
                    <tr key={name}>
                      <td><strong style={{ textTransform: 'uppercase' }}>{name}</strong></td>
                      <td>{info.mode}</td>
                      <td style={{ color: info.status === 'unavailable' ? '#b42318' : '#475569', fontSize: 12.5 }}>
                        {info.detail || '—'}
                      </td>
                      <td>
                        <StatusBadge status={badge.status} label={badge.label} />
                      </td>
                    </tr>
                  );
                })}
            </tbody>
          </table>
        </div>
      </section>

      <form onSubmit={handleSave} className="stack-md">
        <section className="card">
          <div className="card-header">
            <div>
              <h2 style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <Sliders size={18} color="#1e56a0" />
                WarmMatch Scoring Weights
              </h2>
              <p>Weights must sum to 1.00. Editable by authorized NGO Administrators only.</p>
            </div>
            <span className={`badge ${Math.abs(weightSum - 1) <= 0.005 ? 'badge-green' : 'badge-red'}`}>
              Sum: {weightSum.toFixed(2)}
            </span>
          </div>
          <div className="card-body">
            <div className="form-grid" style={{ gridTemplateColumns: 'repeat(5, minmax(0, 1fr))' }}>
              {[
                ['urgency', 'Urgency (U)'],
                ['need', 'Pop. Need (N)'],
                ['shortage', 'Shortage (S)'],
                ['weather', 'Weather (W)'],
                ['proximity', 'Proximity (D)'],
              ].map(([key, label]) => (
                <div key={key} className="form-field">
                  <label>{label}</label>
                  <input
                    type="number"
                    step="0.05"
                    min="0"
                    max="1"
                    className="input"
                    disabled={!isAdmin}
                    value={weights[key]}
                    onChange={(e) => setWeights({ ...weights, [key]: e.target.value })}
                  />
                </div>
              ))}
            </div>
            <div className="form-grid" style={{ marginTop: 16 }}>
              <div className="form-field">
                <label>NeedFresh Request Expiry Threshold (hours)</label>
                <input
                  type="number"
                  min={1}
                  max={720}
                  className="input"
                  disabled={!isAdmin}
                  value={needFreshHours}
                  onChange={(e) => setNeedFreshHours(e.target.value)}
                />
              </div>
              <div className="form-field">
                <label>Weather Data Max Age (hours)</label>
                <input
                  type="number"
                  min={1}
                  max={168}
                  className="input"
                  disabled={!isAdmin}
                  value={weatherMaxAge}
                  onChange={(e) => setWeatherMaxAge(e.target.value)}
                />
              </div>
            </div>
          </div>
        </section>

        <section className="card">
          <div className="card-header">
            <div>
              <h2 style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <CloudSnow size={18} color="#1e56a0" />
                Weather Verification Input
              </h2>
              <p>Unverified or stale weather readings are flagged and excluded or down-weighted in WarmMatch scoring.</p>
            </div>
            <StatusBadge
              status={weather.verified ? 'VERIFIED' : 'UNVERIFIED'}
              label={weather.verified ? 'Verified Reading' : 'Unverified'}
            />
          </div>
          <div className="card-body">
            <div className="form-grid">
              <div className="form-field">
                <label>Region / City</label>
                <input className="input" disabled={!isAdmin} placeholder="e.g., Delhi NCR" value={weather.city} onChange={(e) => setWeather({ ...weather, city: e.target.value })} />
              </div>
              <div className="form-field">
                <label>Condition Summary</label>
                <input className="input" disabled={!isAdmin} placeholder="e.g., Cold Wave Advisory" value={weather.condition} onChange={(e) => setWeather({ ...weather, condition: e.target.value })} />
              </div>
              <div className="form-field">
                <label>Ambient Temperature (°C)</label>
                <input type="number" step="0.1" className="input" disabled={!isAdmin} placeholder="Not set" value={weather.temperature_c} onChange={(e) => setWeather({ ...weather, temperature_c: e.target.value })} />
              </div>
              <div className="form-field">
                <label>Wind Chill / Effective Temp (°C)</label>
                <input type="number" step="0.1" className="input" disabled={!isAdmin} placeholder="Not set" value={weather.wind_chill_c} onChange={(e) => setWeather({ ...weather, wind_chill_c: e.target.value })} />
              </div>
              <div className="form-field full">
                <label>Verified Source Reference</label>
                <input className="input" disabled={!isAdmin} placeholder="e.g., India Meteorological Department Bulletin" value={weather.source} onChange={(e) => setWeather({ ...weather, source: e.target.value })} />
              </div>
              <div className="form-field full" style={{ flexDirection: 'row', alignItems: 'center', gap: 10 }}>
                <input
                  id="weather-verified"
                  type="checkbox"
                  disabled={!isAdmin}
                  checked={Boolean(weather.verified)}
                  onChange={(e) => setWeather({ ...weather, verified: e.target.checked })}
                />
                <label htmlFor="weather-verified" style={{ margin: 0 }}>
                  Mark this weather reading as verified from an authoritative meteorological source
                </label>
              </div>
            </div>

            {isAdmin && (
              <div className="form-actions">
                <button type="submit" className="btn btn-primary">
                  <Save size={15} /> Save Configuration
                </button>
              </div>
            )}
          </div>
        </section>
      </form>
    </div>
  );
}
