import React from 'react';
import { AppProvider, useApp } from './context/AppContext';
import { Layout } from './components/Layout';
import { DashboardPage } from './pages/DashboardPage';
import { ScriptStudioPage } from './pages/ScriptStudioPage';
import { CharactersVoicesPage } from './pages/CharactersVoicesPage';
import { SynthesisJobsPage } from './pages/SynthesisJobsPage';
import { QualityAuditPage } from './pages/QualityAuditPage';

const ActiveView: React.FC = () => {
  const { activeTab } = useApp();

  switch (activeTab) {
    case 'dashboard':
      return <DashboardPage />;
    case 'script':
      return <ScriptStudioPage />;
    case 'characters':
      return <CharactersVoicesPage />;
    case 'synthesis':
      return <SynthesisJobsPage />;
    case 'quality':
      return <QualityAuditPage />;
    default:
      return <DashboardPage />;
  }
};

export const App: React.FC = () => {
  return (
    <AppProvider>
      <Layout>
        <ActiveView />
      </Layout>
    </AppProvider>
  );
};

export default App;
