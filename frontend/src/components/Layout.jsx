import { useState } from 'react';
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Building2,
  GitCompareArrows,
  HeartHandshake,
  LayoutDashboard,
  LogOut,
  MapPin,
  Menu,
  Package,
  Settings,
  Truck,
  X,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext.jsx';

export const NAV_ITEMS = [
  { id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard, roles: ['admin', 'donor', 'shelter', 'volunteer'] },
  { id: 'donations', label: 'Donations', icon: Package, roles: ['admin', 'donor'] },
  { id: 'shelters', label: 'Shelters', icon: Building2, roles: ['admin', 'shelter'] },
  { id: 'matching', label: 'Smart Matching', icon: GitCompareArrows, roles: ['admin', 'shelter', 'donor'] },
  { id: 'deliveries', label: 'Deliveries', icon: Truck, roles: ['admin', 'volunteer', 'shelter', 'donor'] },
  { id: 'collection-points', label: 'Collection Points', icon: MapPin, roles: ['admin', 'donor', 'volunteer'] },
  { id: 'reports', label: 'Impact Reports', icon: BarChart3, roles: ['admin', 'donor', 'shelter'] },
  { id: 'settings', label: 'Settings', icon: Settings, roles: ['admin', 'donor', 'shelter', 'volunteer'] },
];

const ROLE_LABELS = {
  admin: 'NGO / Administrator',
  donor: 'Donor',
  shelter: 'Shelter Manager',
  volunteer: 'Volunteer',
};

function SystemStatusPill({ status, appMode, onClick }) {
  let cls = 'badge-neutral';
  let label = 'Checking Status';

  if (appMode === 'DEMO') {
    cls = 'badge-orange';
    label = 'Demo Environment';
  } else if (status === 'healthy') {
    cls = 'badge-green';
    label = 'AWS Operational';
  } else if (status === 'configured') {
    cls = 'badge-blue';
    label = 'Configured (Unprobed)';
  } else if (status === 'degraded') {
    cls = 'badge-orange';
    label = 'System Degraded';
  } else if (status === 'unavailable') {
    cls = 'badge-red';
    label = 'Service Unavailable';
  }

  return (
    <button
      type="button"
      onClick={onClick}
      className={`badge ${cls}`}
      style={{ cursor: 'pointer', backgroundClip: 'padding-box' }}
      title="View live environment and AWS integration status"
    >
      <Activity size={12} />
      {label}
    </button>
  );
}

export default function Layout({ activePage, onNavigate, pageTitle, pageSubtitle, headerActions, children }) {
  const { user, isDemoMode, isProductionMode, appMode, systemStatus, signOut } = useAuth();
  const [mobileOpen, setMobileOpen] = useState(false);

  const visibleNav = NAV_ITEMS.filter((item) => item.roles.includes(user?.role));

  const handleNav = (id) => {
    onNavigate(id);
    setMobileOpen(false);
  };

  return (
    <div className="app-shell">
      <div
        className={`sidebar-backdrop ${mobileOpen ? 'open' : ''}`}
        onClick={() => setMobileOpen(false)}
      />

      <aside className={`sidebar ${mobileOpen ? 'open' : ''}`}>
        <div className="sidebar-brand">
          <div className="brand-mark">
            <HeartHandshake size={19} />
          </div>
          <div className="brand-text">
            <strong>WarmRoute</strong>
            <span>Winter Relief Logistics</span>
          </div>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => setMobileOpen(false)}
            style={{ marginLeft: 'auto', color: '#cbd5e1', display: mobileOpen ? 'inline-flex' : 'none' }}
            aria-label="Close navigation"
          >
            <X size={18} />
          </button>
        </div>

        <nav className="sidebar-nav" aria-label="Primary navigation">
          {visibleNav.map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.id}
                type="button"
                className={`nav-item ${activePage === item.id ? 'active' : ''}`}
                onClick={() => handleNav(item.id)}
              >
                <Icon size={18} />
                <span>{item.label}</span>
              </button>
            );
          })}
        </nav>

        <div className="sidebar-footer">
          <div className="sidebar-user">
            <strong>{user?.name}</strong>
            <span>{ROLE_LABELS[user?.role] || user?.role}</span>
            {user?.organization && (
              <span style={{ fontSize: 11, color: '#94a3b8' }}>{user.organization}</span>
            )}
          </div>
          <button type="button" className="btn btn-sidebar" onClick={signOut}>
            <LogOut size={14} />
            {isDemoMode ? 'Switch Role / Sign Out' : 'Sign Out'}
          </button>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="menu-btn"
              onClick={() => setMobileOpen(true)}
              aria-label="Open menu"
            >
              <Menu size={19} />
            </button>
            <div className="topbar-title">
              <h1>{pageTitle}</h1>
              {pageSubtitle && <p>{pageSubtitle}</p>}
            </div>
          </div>
          <div className="topbar-right">
            {headerActions}
            <SystemStatusPill
              status={systemStatus?.overall_status}
              appMode={appMode}
              onClick={() => handleNav('settings')}
            />
            <span className="badge badge-blue">{ROLE_LABELS[user?.role] || user?.role}</span>
          </div>
        </header>

        {isDemoMode && (
          <div className="demo-banner" role="status">
            <AlertTriangle size={15} style={{ flexShrink: 0 }} />
            <span>
              <strong>DEMO Environment:</strong> Running locally with <span className="mono">InMemoryStore</span> and sample records. Production deployments enforce Amazon DynamoDB, Cognito JWT auth, and fail-closed startup validation.
            </span>
          </div>
        )}

        {isProductionMode && systemStatus?.overall_status === 'unavailable' && (
          <div className="alert alert-danger" style={{ margin: '16px 24px 0', borderRadius: 8 }} role="alert">
            <AlertTriangle size={16} style={{ flexShrink: 0 }} />
            <div style={{ flex: 1 }}>
              <strong>Production Service Issue:</strong> One or more required AWS services are unavailable or misconfigured. No sample data is shown.
            </div>
            <button type="button" className="btn btn-sm" onClick={() => handleNav('settings')}>
              Inspect Status
            </button>
          </div>
        )}

        <main className="page-content">{children}</main>
      </div>
    </div>
  );
}
