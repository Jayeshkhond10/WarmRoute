import { useEffect, useState } from 'react';
import { AlertTriangle, Building2, CheckCircle2, Plus, RefreshCw } from 'lucide-react';
import { useAuth } from '../context/AuthContext.jsx';
import StatusBadge from '../components/StatusBadge.jsx';
import Modal from '../components/Modal.jsx';
import EmptyState from '../components/EmptyState.jsx';

const CATEGORIES = [
  'Blankets',
  'Jackets',
  'Sweaters',
  'Thermal Wear',
  'Gloves & Caps',
  'Socks',
  'Sleeping Bags',
  'Hygiene & Winter Kits',
];

export default function Shelters() {
  const { api, user } = useAuth();
  const [tab, setTab] = useState('requests');
  const [shelters, setShelters] = useState([]);
  const [requests, setRequests] = useState([]);
  const [needFreshHours, setNeedFreshHours] = useState(48);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [feedback, setFeedback] = useState('');

  const [shelterModal, setShelterModal] = useState(false);
  const [reqModal, setReqModal] = useState(false);

  const [shelterForm, setShelterForm] = useState({
    name: '',
    address: '',
    area: '',
    contact_name: '',
    contact_phone: '',
    people_needing_support: 50,
    capacity: 80,
    lat: 28.6139,
    lon: 77.2090,
  });

  const [reqForm, setReqForm] = useState({
    shelter_id: '',
    category: 'Blankets',
    required_qty: 50,
    current_stock: 0,
    people_needing_support: 80,
    urgency: 'HIGH',
    notes: '',
  });

  const canManage = user.role === 'admin' || user.role === 'shelter';

  const load = async () => {
    setLoading(true);
    setError('');
    try {
      const [shRes, rqRes] = await Promise.all([api.listShelters(), api.listRequests()]);
      setShelters(shRes.items || []);
      setRequests(rqRes.items || []);
      if (rqRes.need_fresh_hours) setNeedFreshHours(rqRes.need_fresh_hours);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [api]);

  const openNewRequest = (defaultShelterId = '') => {
    const sid = defaultShelterId || user.shelter_id || shelters[0]?.shelter_id || '';
    const sh = shelters.find((s) => s.shelter_id === sid);
    setReqForm({
      shelter_id: sid,
      category: 'Blankets',
      required_qty: 40,
      current_stock: sh?.current_supplies?.Blankets || 0,
      people_needing_support: sh?.people_needing_support || 50,
      urgency: 'HIGH',
      notes: '',
    });
    setReqModal(true);
  };

  const handleCreateShelter = async (e) => {
    e.preventDefault();
    setError('');
    setFeedback('');
    try {
      const res = await api.createShelter({
        ...shelterForm,
        people_needing_support: Number(shelterForm.people_needing_support),
        capacity: Number(shelterForm.capacity),
        lat: Number(shelterForm.lat),
        lon: Number(shelterForm.lon),
      });
      setShelterModal(false);
      setFeedback(`Registered shelter ${res.name} (${res.shelter_id}).`);
      await load();
    } catch (err) {
      setError(err.message);
    }
  };

  const handleCreateRequest = async (e) => {
    e.preventDefault();
    setError('');
    setFeedback('');
    try {
      const res = await api.createRequest({
        ...reqForm,
        required_qty: Number(reqForm.required_qty),
        current_stock: Number(reqForm.current_stock),
        people_needing_support: Number(reqForm.people_needing_support),
      });
      setReqModal(false);
      setFeedback(`Submitted supply request ${res.request_id} (${res.required_qty} ${res.category}).`);
      await load();
    } catch (err) {
      setError(err.message);
    }
  };

  const handleReconfirm = async (req) => {
    setError('');
    setFeedback('');
    try {
      await api.reconfirmRequest(req.request_id);
      setFeedback(`NeedFresh reconfirmation recorded for ${req.request_id}. It is now eligible for WarmMatch.`);
      await load();
    } catch (err) {
      setError(err.message);
    }
  };

  const handleRunFreshness = async () => {
    setError('');
    setFeedback('');
    try {
      const res = await api.runNeedFresh();
      setFeedback(
        `NeedFresh check complete: ${res.fresh_count} fresh, ${res.newly_flagged_count} newly flagged stale, ${res.already_stale_count} awaiting reconfirmation.`
      );
      await load();
    } catch (err) {
      setError(err.message);
    }
  };

  const handleVerifyShelter = async (sh) => {
    setError('');
    setFeedback('');
    try {
      await api.updateShelter(sh.shelter_id, { verification_status: 'VERIFIED' });
      setFeedback(`Shelter ${sh.name} marked as Verified.`);
      await load();
    } catch (err) {
      setError(err.message);
    }
  };

  const staleCount = requests.filter((r) => r.freshness?.is_stale && r.status !== 'FULFILLED').length;

  return (
    <div>
      {error && (
        <div className="alert alert-danger" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
          <span>{error}</span>
          <button type="button" className="btn btn-sm" onClick={load}>Retry</button>
        </div>
      )}
      {feedback && <div className="alert alert-success">{feedback}</div>}

      {staleCount > 0 && (
        <div className="alert alert-warning">
          <AlertTriangle size={17} style={{ flexShrink: 0 }} />
          <div>
            <strong>NeedFresh Warning:</strong> {staleCount} shelter request(s) have not been confirmed within {needFreshHours} hours and are paused from WarmMatch allocation until reconfirmed.
          </div>
        </div>
      )}

      <div className="toolbar">
        <div className="tabs" style={{ marginBottom: 0, borderBottom: 'none' }}>
          <button type="button" className={`tab-btn ${tab === 'requests' ? 'active' : ''}`} onClick={() => setTab('requests')}>
            Supply Requests ({requests.length})
          </button>
          <button type="button" className={`tab-btn ${tab === 'profiles' ? 'active' : ''}`} onClick={() => setTab('profiles')}>
            Shelter Profiles ({shelters.length})
          </button>
        </div>

        <div className="filter-group">
          {user.role === 'admin' && (
            <button type="button" className="btn" onClick={handleRunFreshness}>
              <RefreshCw size={15} />
              Run NeedFresh Check
            </button>
          )}
          {canManage && (
            <>
              <button type="button" className="btn" onClick={() => setShelterModal(true)}>
                <Plus size={15} /> Register Shelter
              </button>
              <button type="button" className="btn btn-primary" onClick={() => openNewRequest()}>
                <Plus size={15} /> New Supply Request
              </button>
            </>
          )}
        </div>
      </div>

      {loading ? (
        <div className="card card-body">Loading shelter records…</div>
      ) : tab === 'requests' ? (
        <section className="card">
          <div className="table-wrap">
            {requests.length === 0 ? (
              <EmptyState icon={Building2} title="No shelter requests submitted" />
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>Request / Shelter</th>
                    <th>Category</th>
                    <th>Demand &amp; Stock</th>
                    <th>People</th>
                    <th>Urgency</th>
                    <th>NeedFresh Status</th>
                    <th>Status</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {requests.map((r) => (
                    <tr key={r.request_id}>
                      <td>
                        <strong>{r.shelter_name}</strong>
                        <span className="cell-sub mono">{r.request_id}</span>
                      </td>
                      <td>{r.category}</td>
                      <td>
                        <strong>{r.remaining_need}</strong> unmet / {r.required_qty} req
                        <span className="cell-sub">
                          {r.current_stock} on hand · {r.allocated_qty} allocated · {r.fulfilled_qty} delivered
                        </span>
                      </td>
                      <td>{r.people_needing_support}</td>
                      <td><StatusBadge status={r.urgency} /></td>
                      <td>
                        <StatusBadge status={r.freshness?.status} />
                        <span className="cell-sub">
                          {r.freshness?.age_hours !== null ? `${r.freshness.age_hours}h ago` : 'Unconfirmed'}
                        </span>
                      </td>
                      <td><StatusBadge status={r.status} /></td>
                      <td>
                        {canManage && r.status !== 'FULFILLED' && (user.role === 'admin' || !user.shelter_id || user.shelter_id === r.shelter_id) && (
                          <button
                            type="button"
                            className={`btn btn-sm ${r.freshness?.is_stale ? 'btn-primary' : ''}`}
                            onClick={() => handleReconfirm(r)}
                          >
                            <CheckCircle2 size={14} /> Reconfirm
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </section>
      ) : (
        <section className="card">
          <div className="table-wrap">
            {shelters.length === 0 ? (
              <EmptyState icon={Building2} title="No shelters registered yet" />
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>Shelter</th>
                    <th>Area &amp; Address</th>
                    <th>Contact</th>
                    <th>People / Capacity</th>
                    <th>Open Requests</th>
                    <th>Verification</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {shelters.map((s) => (
                    <tr key={s.shelter_id}>
                      <td>
                        <strong>{s.name}</strong>
                        <span className="cell-sub mono">{s.shelter_id}</span>
                      </td>
                      <td>
                        {s.area}
                        <span className="cell-sub">{s.address}</span>
                      </td>
                      <td>
                        {s.contact_name}
                        <span className="cell-sub">{s.contact_phone}</span>
                      </td>
                      <td>{s.people_needing_support} / {s.capacity}</td>
                      <td>
                        {s.open_requests_count} open
                        {s.stale_requests_count > 0 && (
                          <span className="cell-sub" style={{ color: '#b42318', fontWeight: 600 }}>
                            {s.stale_requests_count} stale
                          </span>
                        )}
                      </td>
                      <td><StatusBadge status={s.verification_status} /></td>
                      <td>
                        <div className="row-actions">
                          {user.role === 'admin' && s.verification_status !== 'VERIFIED' && (
                            <button type="button" className="btn btn-sm btn-success" onClick={() => handleVerifyShelter(s)}>
                              Verify
                            </button>
                          )}
                          {canManage && (user.role === 'admin' || !user.shelter_id || user.shelter_id === s.shelter_id) && (
                            <button type="button" className="btn btn-sm" onClick={() => openNewRequest(s.shelter_id)}>
                              Request Supplies
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </section>
      )}

      {shelterModal && (
        <Modal title="Register Shelter Profile" onClose={() => setShelterModal(false)}>
          <form onSubmit={handleCreateShelter}>
            <div className="form-grid">
              <div className="form-field full">
                <label>Shelter Name</label>
                <input className="input" required value={shelterForm.name} onChange={(e) => setShelterForm({ ...shelterForm, name: e.target.value })} />
              </div>
              <div className="form-field">
                <label>Area / Zone</label>
                <input className="input" required value={shelterForm.area} onChange={(e) => setShelterForm({ ...shelterForm, area: e.target.value })} />
              </div>
              <div className="form-field">
                <label>Contact Phone</label>
                <input className="input" value={shelterForm.contact_phone} onChange={(e) => setShelterForm({ ...shelterForm, contact_phone: e.target.value })} />
              </div>
              <div className="form-field full">
                <label>Street Address</label>
                <input className="input" required value={shelterForm.address} onChange={(e) => setShelterForm({ ...shelterForm, address: e.target.value })} />
              </div>
              <div className="form-field">
                <label>Contact Person</label>
                <input className="input" required value={shelterForm.contact_name} onChange={(e) => setShelterForm({ ...shelterForm, contact_name: e.target.value })} />
              </div>
              <div className="form-field">
                <label>People Needing Support</label>
                <input type="number" min={1} className="input" required value={shelterForm.people_needing_support} onChange={(e) => setShelterForm({ ...shelterForm, people_needing_support: e.target.value })} />
              </div>
              <div className="form-field">
                <label>Latitude</label>
                <input type="number" step="0.0001" className="input" required value={shelterForm.lat} onChange={(e) => setShelterForm({ ...shelterForm, lat: e.target.value })} />
              </div>
              <div className="form-field">
                <label>Longitude</label>
                <input type="number" step="0.0001" className="input" required value={shelterForm.lon} onChange={(e) => setShelterForm({ ...shelterForm, lon: e.target.value })} />
              </div>
            </div>
            <div className="form-actions">
              <button type="button" className="btn" onClick={() => setShelterModal(false)}>Cancel</button>
              <button type="submit" className="btn btn-primary">Save Shelter</button>
            </div>
          </form>
        </Modal>
      )}

      {reqModal && (
        <Modal title="Submit Winter Supply Request" onClose={() => setReqModal(false)}>
          <form onSubmit={handleCreateRequest}>
            <div className="form-grid">
              <div className="form-field full">
                <label>Shelter</label>
                <select
                  className="select"
                  required
                  value={reqForm.shelter_id}
                  onChange={(e) => setReqForm({ ...reqForm, shelter_id: e.target.value })}
                >
                  <option value="" disabled>Select shelter…</option>
                  {shelters.map((s) => (
                    <option key={s.shelter_id} value={s.shelter_id}>{s.name} ({s.area})</option>
                  ))}
                </select>
              </div>
              <div className="form-field">
                <label>Item Category</label>
                <select className="select" value={reqForm.category} onChange={(e) => setReqForm({ ...reqForm, category: e.target.value })}>
                  {CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
                </select>
              </div>
              <div className="form-field">
                <label>Urgency Level</label>
                <select className="select" value={reqForm.urgency} onChange={(e) => setReqForm({ ...reqForm, urgency: e.target.value })}>
                  <option value="CRITICAL">Critical</option>
                  <option value="HIGH">High</option>
                  <option value="MEDIUM">Medium</option>
                  <option value="LOW">Low</option>
                </select>
              </div>
              <div className="form-field">
                <label>Required Quantity</label>
                <input type="number" min={1} className="input" required value={reqForm.required_qty} onChange={(e) => setReqForm({ ...reqForm, required_qty: e.target.value })} />
              </div>
              <div className="form-field">
                <label>Current Supplies On Hand</label>
                <input type="number" min={0} className="input" required value={reqForm.current_stock} onChange={(e) => setReqForm({ ...reqForm, current_stock: e.target.value })} />
              </div>
              <div className="form-field">
                <label>People Requiring Support</label>
                <input type="number" min={1} className="input" required value={reqForm.people_needing_support} onChange={(e) => setReqForm({ ...reqForm, people_needing_support: e.target.value })} />
              </div>
              <div className="form-field full">
                <label>Operational Notes</label>
                <textarea className="textarea" rows={2} value={reqForm.notes} onChange={(e) => setReqForm({ ...reqForm, notes: e.target.value })} placeholder="Context on weather exposure or vulnerable groups" />
              </div>
            </div>
            <div className="form-actions">
              <button type="button" className="btn" onClick={() => setReqModal(false)}>Cancel</button>
              <button type="submit" className="btn btn-primary">Submit Request</button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}
