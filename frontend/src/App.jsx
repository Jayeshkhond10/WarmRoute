import { useEffect, useState } from 'react';
import { useAuth } from './context/AuthContext.jsx';
import Layout, { NAV_ITEMS } from './components/Layout.jsx';
import Login from './pages/Login.jsx';
import Dashboard from './pages/Dashboard.jsx';
import Donations from './pages/Donations.jsx';
import Shelters from './pages/Shelters.jsx';
import SmartMatching from './pages/SmartMatching.jsx';
import Deliveries from './pages/Deliveries.jsx';
import CollectionPoints from './pages/CollectionPoints.jsx';
import ImpactReports from './pages/ImpactReports.jsx';
import Settings from './pages/Settings.jsx';

const PAGE_META = {
  dashboard: {
    title: 'Operations Dashboard',
    subtitle: 'Overview of winter donations, shelter demand, and verified deliveries',
  },
  donations: {
    title: 'Donation Management',
    subtitle: 'Register, track, and audit winter relief stock across collection hubs',
  },
  shelters: {
    title: 'Shelter Management',
    subtitle: 'Shelter profiles, urgent supply requests, and NeedFresh reconfirmation',
  },
  matching: {
    title: 'Smart Matching — WarmMatch Engine',
    subtitle: 'Explainable priority ranking with human-in-the-loop approval and StockLock',
  },
  deliveries: {
    title: 'Delivery Management',
    subtitle: 'Volunteer assignments, status workflow, and Proof of Warmth QR verification',
  },
  'collection-points': {
    title: 'Collection Points & RouteWise',
    subtitle: 'Relief hubs and practical proximity-based delivery grouping',
  },
  reports: {
    title: 'Impact Reports & Audit Log',
    subtitle: 'Supply fulfillment statistics and immutable operational history',
  },
  settings: {
    title: 'System Settings',
    subtitle: 'WarmMatch weights, NeedFresh thresholds, weather verification & AWS integration health',
  },
};

export default function App() {
  const { user, systemState } = useAuth();
  const [activePage, setActivePage] = useState('dashboard');

  // If the signed-in role does not have access to the currently selected page, return to dashboard.
  useEffect(() => {
    if (!user) return;
    const item = NAV_ITEMS.find((n) => n.id === activePage);
    if (item && !item.roles.includes(user.role)) {
      setActivePage('dashboard');
    }
  }, [user, activePage]);

  if (systemState !== 'ready' || !user) {
    return <Login />;
  }

  const meta = PAGE_META[activePage] || PAGE_META.dashboard;

  const renderPage = () => {
    switch (activePage) {
      case 'dashboard':
        return <Dashboard onNavigate={setActivePage} />;
      case 'donations':
        return <Donations />;
      case 'shelters':
        return <Shelters />;
      case 'matching':
        return <SmartMatching onNavigate={setActivePage} />;
      case 'deliveries':
        return <Deliveries />;
      case 'collection-points':
        return <CollectionPoints />;
      case 'reports':
        return <ImpactReports />;
      case 'settings':
        return <Settings />;
      default:
        return <Dashboard onNavigate={setActivePage} />;
    }
  };

  return (
    <Layout
      activePage={activePage}
      onNavigate={setActivePage}
      pageTitle={meta.title}
      pageSubtitle={meta.subtitle}
    >
      {renderPage()}
    </Layout>
  );
}
