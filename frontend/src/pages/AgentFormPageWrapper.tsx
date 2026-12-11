import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { UnifiedLayout } from '../layouts/UnifiedLayout';
import { AgentFormPage } from './AgentFormPage';
import { getAgent } from '../services/agentApi';

export { AgentFormPageWrapper };
export default AgentFormPageWrapper;

function isNewId(id?: string) {
  return !id || id === 'new';
}

function AgentFormPageWrapper() {
  const { id } = useParams<{ id: string }>();
  const [agentName, setAgentName] = useState<string>(isNewId(id) ? 'New Agent' : id ?? 'Agent');
  const isNew = id === 'new';

  useEffect(() => {
    if (id && !isNew) {
      getAgent(id).then((agent) => {
        setAgentName(agent.agent_name || agent.name);
      }).catch((error) => {
        console.error('Error loading agent:', error);
        setAgentName(id);
      });
    } else {
      setAgentName('New Agent');
    }
  }, [id, isNew]);

  const breadcrumbs = [
    { label: 'Agents', href: '/agents' },
    { label: agentName },
  ];

  return (
    <UnifiedLayout breadcrumbs={breadcrumbs}>
      <AgentFormPage />
    </UnifiedLayout>
  );
}
