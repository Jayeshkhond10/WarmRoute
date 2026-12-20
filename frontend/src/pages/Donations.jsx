import { useEffect, useState } from 'react';
import { Eye, Package, Pencil, Plus, Search } from 'lucide-react';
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

export default function Donations() {
  const { api, user } = useAuth();
  const [donations, setDonations] = useState([]);
  const [cps, setCps] = useState([]);
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('ALL');
  const [status, setStatus] = useState('ALL');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [feedback, setFeedback] = useState('');

  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [viewing, setViewing] = useState(null);
  const [form, setForm] = useState({
    category: 'Blankets',
    item_name: '',
    quantity: 50,
    donor_name: '',
    collection_point_id: '',
    donation_date: new Date().toISOString().slice(0, 10),
    notes: '',
  });

  const canCreate = user.role === 'admin' || user.role === 'donor';

  const load = async () => {
    setLoading(true);
    setError('');
    try {
      const [donRes, cpRes] = await Promise.all([
        api.listDonations({
          ...(category !== 'ALL' ? { category } : {}),
          ...(status !== 'ALL' ? { status } : {}),
          ...(search.trim() ? { search: search.trim() } : {}),
        }),
        api.listCollectionPoints(),
      ]);
      setDonations(donRes.items || []);
      setCps(cpRes.items || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [api, category, status]);

  const openCreate = () => {
    setEditing(null);
    setForm({
      category: 'Blankets',
      item_name: '',
      quantity: 50,
      donor_name: user.organization || user.name,
      collection_point_id: cps[0]?.cp_id || '',
      donation_date: new Date().toISOString().slice(0, 10),
      notes: '',
    });
    setFormOpen(true);
  };

  const openEdit = (don) => {
    setEditing(don);
    setForm({
      category: don.category,
      item_name: don.item_name,
      quantity: don.quantity,
      donor_name: don.donor_name,
      collection_point_id: don.collection_point_id,
      donation_date: don.donation_date,
      notes: don.notes || '',
    });
    setFormOpen(true);
  };

  const openView = async (don) => {
    try {
      const detail = await api.getDonation(don.donation_id);
      setViewing(detail);
    } catch (err) {
      setError(err.message);
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setFeedback('');
    try {
      if (editing) {
        await api.updateDonation(editing.donation_id, {
          item_name: form.item_name,
          quantity: Number(form.quantity),
          donor_name: form.donor_name,
          notes: form.notes,
        });
        setFeedback(`Updated donation ${editing.donation_id} and synchronized inventory counts.`);
      } else {
        const res = await api.createDonation({
          ...form,
          quantity: Number(form.quantity),
        });
        setFeedback(`Registered donation ${res.donation_id} (${res.quantity} ${res.category}).`);
      }
      setFormOpen(false);
      await load();
    } catch (err) {
      setError(err.message);
    }
  };

  const handleSearch = (e) => {
    e.preventDefault();
    load();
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
        <form className="filter-group" onSubmit={handleSearch}>
          <div style={{ position: 'relative' }}>
            <Search size={15} color="#64748b" style={{ position: 'absolute', left: 10, top: 10 }} />
            <input
              type="text"
              className="input input-search"
              style={{ paddingLeft: 32 }}
              placeholder="Search ID, item, donor, or hub…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <select className="select" value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Filter by category">
            <option value="ALL">All Categories</option>
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>{c}</option>
            ))}
          </select>
          <select className="select" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Filter by status">
            <option value="ALL">All Statuses</option>
            <option value="AVAILABLE">Available</option>
            <option value="PARTIALLY_ALLOCATED">Partially Allocated</option>
            <option value="RESERVED">Reserved</option>
            <option value="DELIVERED">Delivered</option>
          </select>
          <button type="submit" className="btn">Apply</button>
        </form>

        {canCreate && (
          <button type="button" className="btn btn-primary" onClick={openCreate}>
            <Plus size={16} />
            Register Donation
          </button>
        )}
      </div>

      <section className="card">
        <div className="table-wrap">
          {loading ? (
            <div className="card-body">Loading donations…</div>
          ) : donations.length === 0 ? (
            <EmptyState
              icon={Package}
              title="No donations match your filters"
              description={canCreate ? 'Register a winter supply donation to add stock to a collection point.' : 'No donations available to view right now.'}
              action={canCreate && (
                <button type="button" className="btn btn-primary" onClick={openCreate}>
                  Register Donation
                </button>
              )}
            />
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Donation</th>
                  <th>Category</th>
                  <th>Donor</th>
                  <th>Collection Point</th>
                  <th>Stock Breakdown</th>
                  <th>Date</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {donations.map((d) => (
                  <tr key={d.donation_id}>
                    <td>
                      <strong>{d.item_name}</strong>
                      <span className="cell-sub mono">{d.donation_id}</span>
                    </td>
                    <td>{d.category}</td>
                    <td>{d.donor_name}</td>
                    <td>{d.collection_point_name}</td>
                    <td>
                      <strong>{d.available_qty}</strong> avail / {d.quantity} total
                      <span className="cell-sub">
                        {d.reserved_qty} reserved · {d.distributed_qty} distributed
                      </span>
                    </td>
                    <td>{d.donation_date}</td>
                    <td><StatusBadge status={d.status} /></td>
                    <td>
                      <div className="row-actions">
                        <button type="button" className="btn btn-sm" onClick={() => openView(d)} title="View details">
                          <Eye size={14} /> View
                        </button>
                        {(user.role === 'admin' || (user.role === 'donor' && d.donor_id === user.user_id && d.reserved_qty === 0 && d.distributed_qty === 0)) && (
                          <button type="button" className="btn btn-sm" onClick={() => openEdit(d)} title="Edit donation">
                            <Pencil size={14} /> Edit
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

      {formOpen && (
        <Modal title={editing ? `Edit Donation ${editing.donation_id}` : 'Register Winter Donation'} onClose={() => setFormOpen(false)}>
          <form onSubmit={handleSubmit}>
            <div className="form-grid">
              <div className="form-field">
                <label>Item Category</label>
                <select
                  className="select"
                  value={form.category}
                  disabled={Boolean(editing)}
                  onChange={(e) => setForm({ ...form, category: e.target.value })}
                  required
                >
                  {CATEGORIES.map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>
              </div>
              <div className="form-field">
                <label>Total Quantity</label>
                <input
                  type="number"
                  min={editing ? editing.reserved_qty + editing.distributed_qty || 1 : 1}
                  className="input"
                  value={form.quantity}
                  onChange={(e) => setForm({ ...form, quantity: e.target.value })}
                  required
                />
                {editing && (
                  <span className="form-hint">
                    Committed stock: {editing.reserved_qty + editing.distributed_qty} (cannot reduce below this)
                  </span>
                )}
              </div>
              <div className="form-field full">
                <label>Item Name / Description</label>
                <input
                  type="text"
                  className="input"
                  placeholder="e.g., Heavy Double-Layer Wool Blankets"
                  value={form.item_name}
                  onChange={(e) => setForm({ ...form, item_name: e.target.value })}
                  required
                />
              </div>
              <div className="form-field">
                <label>Donor / Organization Name</label>
                <input
                  type="text"
                  className="input"
                  value={form.donor_name}
                  onChange={(e) => setForm({ ...form, donor_name: e.target.value })}
                  required
                />
              </div>
              <div className="form-field">
                <label>Collection Point</label>
                <select
                  className="select"
                  value={form.collection_point_id}
                  disabled={Boolean(editing)}
                  onChange={(e) => setForm({ ...form, collection_point_id: e.target.value })}
                  required
                >
                  <option value="" disabled>Select hub…</option>
                  {cps.map((cp) => (
                    <option key={cp.cp_id} value={cp.cp_id}>{cp.name} ({cp.area})</option>
                  ))}
                </select>
              </div>
              <div className="form-field">
                <label>Donation Date</label>
                <input
                  type="date"
                  className="input"
                  disabled={Boolean(editing)}
                  value={form.donation_date}
                  onChange={(e) => setForm({ ...form, donation_date: e.target.value })}
                  required
                />
              </div>
              <div className="form-field full">
                <label>Packing / Condition Notes</label>
                <textarea
                  className="textarea"
                  rows={2}
                  value={form.notes}
                  onChange={(e) => setForm({ ...form, notes: e.target.value })}
                  placeholder="Optional packing details or sizes"
                />
              </div>
            </div>
            <div className="form-actions">
              <button type="button" className="btn" onClick={() => setFormOpen(false)}>Cancel</button>
              <button type="submit" className="btn btn-primary">
                {editing ? 'Save Changes' : 'Register Donation'}
              </button>
            </div>
          </form>
        </Modal>
      )}

      {viewing && (
        <Modal title={`Donation ${viewing.donation_id}`} wide onClose={() => setViewing(null)}>
          <div className="form-grid" style={{ marginBottom: 18 }}>
            <div><span className="cell-sub">Item</span><strong>{viewing.item_name}</strong></div>
            <div><span className="cell-sub">Category</span><strong>{viewing.category}</strong></div>
            <div><span className="cell-sub">Donor</span><strong>{viewing.donor_name}</strong></div>
            <div><span className="cell-sub">Collection Point</span><strong>{viewing.collection_point_name}</strong></div>
            <div><span className="cell-sub">Status</span><StatusBadge status={viewing.status} /></div>
            <div><span className="cell-sub">Inventory Counts</span><strong>{viewing.available_qty} available · {viewing.reserved_qty} reserved · {viewing.distributed_qty} distributed</strong></div>
          </div>

          <h4 style={{ marginBottom: 10 }}>Allocation History</h4>
          {!viewing.allocation_history || viewing.allocation_history.length === 0 ? (
            <p style={{ color: '#64748b', fontSize: 13 }}>No allocations recorded for this batch yet.</p>
          ) : (
            <div className="table-wrap" style={{ border: '1px solid #e2e8f0', borderRadius: 8 }}>
              <table>
                <thead>
                  <tr>
                    <th>Allocation ID</th>
                    <th>Shelter</th>
                    <th>Qty</th>
                    <th>Status</th>
                    <th>Updated</th>
                  </tr>
                </thead>
                <tbody>
                  {viewing.allocation_history.map((a) => (
                    <tr key={a.allocation_id}>
                      <td className="mono">{a.allocation_id}</td>
                      <td>{a.shelter_name}</td>
                      <td>{a.allocated_qty}</td>
                      <td><StatusBadge status={a.status} /></td>
                      <td>{new Date(a.updated_at || a.created_at).toLocaleString()}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Modal>
      )}
    </div>
  );
}
