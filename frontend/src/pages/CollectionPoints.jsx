import { useEffect, useState } from 'react';
import { MapPin, Plus, Route } from 'lucide-react';
import { useAuth } from '../context/AuthContext.jsx';
import StatusBadge from '../components/StatusBadge.jsx';
import Modal from '../components/Modal.jsx';

export default function CollectionPoints() {
  const { api, user } = useAuth();
  const [cps, setCps] = useState([]);
  const [clusters, setClusters] = useState([]);
  const [radiusKm, setRadiusKm] = useState(10);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [feedback, setFeedback] = useState('');
  const [modalOpen, setModalOpen] = useState(false);

  const [form, setForm] = useState({
    name: '',
    address: '',
    area: '',
    contact_person: '',
    contact_phone: '',
    operating_hours: '09:00 – 19:00',
    capacity: 600,
    lat: 28.6139,
    lon: 77.2090,
  });

  const load = async (r = radiusKm) => {
    setLoading(true);
    setError('');
    try {
      const [cpRes, rwRes] = await Promise.all([
        api.listCollectionPoints(),
        api.getRouteWise(r),
      ]);
      setCps(cpRes.items || []);
      setClusters(rwRes.clusters || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [api]);

  const handleCreate = async (e) => {
    e.preventDefault();
    setError('');
    setFeedback('');
    try {
      const res = await api.createCollectionPoint({
        ...form,
        capacity: Number(form.capacity),
        lat: Number(form.lat),
        lon: Number(form.lon),
      });
      setModalOpen(false);
      setFeedback(`Added collection point ${res.name} (${res.cp_id}).`);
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
          <button type="button" className="btn btn-sm" onClick={() => load(radiusKm)}>Retry</button>
        </div>
      )}
      {feedback && <div className="alert alert-success">{feedback}</div>}

      <div className="toolbar">
        <div>
          <span style={{ fontSize: 13, color: '#475569' }}>
            {cps.length} active relief hubs managing winter donations &amp; pickups
          </span>
        </div>
        {user.role === 'admin' && (
          <button type="button" className="btn btn-primary" onClick={() => setModalOpen(true)}>
            <Plus size={16} /> Add Collection Point
          </button>
        )}
      </div>

      <section className="card" style={{ marginBottom: 20 }}>
        <div className="table-wrap">
          {loading ? (
            <div className="card-body">Loading collection points…</div>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Collection Point</th>
                  <th>Area &amp; Address</th>
                  <th>Contact &amp; Hours</th>
                  <th>Current Stock</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {cps.map((cp) => (
                  <tr key={cp.cp_id}>
                    <td>
                      <strong>{cp.name}</strong>
                      <span className="cell-sub mono">{cp.cp_id} · {cp.lat}, {cp.lon}</span>
                    </td>
                    <td>
                      {cp.area}
                      <span className="cell-sub">{cp.address}</span>
                    </td>
                    <td>
                      {cp.contact_person || '—'} {cp.contact_phone && `(${cp.contact_phone})`}
                      <span className="cell-sub">{cp.operating_hours}</span>
                    </td>
                    <td>
                      <strong>{cp.available_units}</strong> avail
                      <span className="cell-sub">{cp.reserved_units} reserved · {cp.distributed_units} delivered</span>
                    </td>
                    <td><StatusBadge status={cp.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </section>

      <section className="card">
        <div className="card-header">
          <div>
            <h2 style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Route size={18} color="#1e56a0" />
              RouteWise Delivery Grouping
            </h2>
            <p>
              Practical nearest-hub clustering &amp; greedy nearest-neighbor stop ordering (heuristic grouping to reduce unnecessary trips — does not claim globally optimal routing).
            </p>
          </div>
          <div className="filter-group">
            <label style={{ fontSize: 12.5, color: '#475569' }}>Batch radius (km):</label>
            <select
              className="select"
              value={radiusKm}
              onChange={(e) => {
                const v = Number(e.target.value);
                setRadiusKm(v);
                load(v);
              }}
            >
              <option value={5}>5 km</option>
              <option value={10}>10 km</option>
              <option value={15}>15 km</option>
              <option value={25}>25 km</option>
            </select>
          </div>
        </div>

        <div className="card-body stack-md">
          {clusters.map((cluster) => (
            <div key={cluster.collection_point_id} style={{ border: '1px solid #e2e8f0', borderRadius: 8, padding: 14 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8, marginBottom: 10 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <MapPin size={16} color="#1e56a0" />
                  <strong>{cluster.collection_point_name}</strong>
                  <span className="badge badge-neutral">{cluster.area}</span>
                </div>
                <div style={{ fontSize: 12.5, color: '#475569' }}>
                  <strong>{cluster.batchable_stops}</strong> stops within {radiusKm} km ·{' '}
                  <strong>{cluster.pending_deliveries_count}</strong> active deliveries ·{' '}
                  Est. chain: <strong>{cluster.estimated_total_distance_km} km</strong>
                </div>
              </div>

              {cluster.stops.length === 0 ? (
                <p style={{ fontSize: 13, color: '#64748b' }}>No shelters assigned to this hub cluster.</p>
              ) : (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Stop</th>
                        <th>Shelter</th>
                        <th>From Hub</th>
                        <th>Leg Distance</th>
                        <th>Active Deliveries</th>
                        <th>Batchable</th>
                      </tr>
                    </thead>
                    <tbody>
                      {cluster.stops.map((st) => (
                        <tr key={st.shelter_id}>
                          <td>#{st.stop_order}</td>
                          <td><strong>{st.shelter_name}</strong> <span className="cell-sub">{st.area}</span></td>
                          <td>{st.distance_from_hub_km} km</td>
                          <td>{st.leg_distance_km} km</td>
                          <td>{st.active_deliveries} ({st.units} units)</td>
                          <td>
                            <StatusBadge
                              status={st.within_batch_radius ? 'ACTIVE' : 'PENDING'}
                              label={st.within_batch_radius ? 'Within Radius' : 'Outside Radius'}
                            />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          ))}
        </div>
      </section>

      {modalOpen && (
        <Modal title="Add Collection Point" onClose={() => setModalOpen(false)}>
          <form onSubmit={handleCreate}>
            <div className="form-grid">
              <div className="form-field full">
                <label>Hub Name</label>
                <input className="input" required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
              </div>
              <div className="form-field full">
                <label>Address</label>
                <input className="input" required value={form.address} onChange={(e) => setForm({ ...form, address: e.target.value })} />
              </div>
              <div className="form-field">
                <label>Area</label>
                <input className="input" required value={form.area} onChange={(e) => setForm({ ...form, area: e.target.value })} />
              </div>
              <div className="form-field">
                <label>Capacity (units)</label>
                <input type="number" min={1} className="input" required value={form.capacity} onChange={(e) => setForm({ ...form, capacity: e.target.value })} />
              </div>
              <div className="form-field">
                <label>Contact Person</label>
                <input className="input" value={form.contact_person} onChange={(e) => setForm({ ...form, contact_person: e.target.value })} />
              </div>
              <div className="form-field">
                <label>Contact Phone</label>
                <input className="input" value={form.contact_phone} onChange={(e) => setForm({ ...form, contact_phone: e.target.value })} />
              </div>
              <div className="form-field">
                <label>Latitude</label>
                <input type="number" step="0.0001" className="input" required value={form.lat} onChange={(e) => setForm({ ...form, lat: e.target.value })} />
              </div>
              <div className="form-field">
                <label>Longitude</label>
                <input type="number" step="0.0001" className="input" required value={form.lon} onChange={(e) => setForm({ ...form, lon: e.target.value })} />
              </div>
            </div>
            <div className="form-actions">
              <button type="button" className="btn" onClick={() => setModalOpen(false)}>Cancel</button>
              <button type="submit" className="btn btn-primary">Save Collection Point</button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}
