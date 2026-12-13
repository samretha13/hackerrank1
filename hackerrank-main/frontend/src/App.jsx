import React, { useState } from 'react';
import { useApiData } from './hooks/useApiData';
import { DashboardLayout } from './layouts/DashboardLayout';
import { BudgetOptimization } from './pages/BudgetOptimization';
import { CampaignIntelligence } from './pages/CampaignIntelligence';
import { CreativeIntelligence } from './pages/CreativeIntelligence';
import { EvaluationCenter } from './pages/EvaluationCenter';
import { ExecutiveDashboard } from './pages/ExecutiveDashboard';
import { MarketingStrategist } from './pages/MarketingStrategist';
import { ReportsDownloads } from './pages/ReportsDownloads';
import { api } from './services/api';

export function App() {
  const [activePage, setActivePage] = useState('dashboard');
  const { data: health, reload: reloadHealth } = useApiData(api.getHealth, []);

  const renderPage = () => {
    switch (activePage) {
      case 'dashboard':
        return <ExecutiveDashboard onNavigate={setActivePage} />;
      case 'strategist':
        return <MarketingStrategist />;
      case 'campaigns':
        return <CampaignIntelligence />;
      case 'creatives':
        return <CreativeIntelligence />;
      case 'optimizer':
        return <BudgetOptimization />;
      case 'evaluation':
        return <EvaluationCenter />;
      case 'reports':
        return <ReportsDownloads onDatasetUpdated={reloadHealth} />;
      default:
        return <ExecutiveDashboard onNavigate={setActivePage} />;
    }
  };

  return (
    <DashboardLayout
      activePage={activePage}
      onNavigate={setActivePage}
      health={health}
    >
      {renderPage()}
    </DashboardLayout>
  );
}

export default App;
