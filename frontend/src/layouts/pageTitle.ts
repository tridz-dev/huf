import { SOLUTIONS_WORD } from '../components/solutions/labels';

/** Title for the current route, used by the header and the fallback h1. */
export function getPageTitle(path: string): string {
  if (path === '/') return 'Dashboard';
  if (path.startsWith('/agents')) return 'Agent';
  if (path.startsWith('/flows')) return 'Flows';
  if (path.startsWith('/procedures')) return 'Procedures';
  if (path.startsWith('/data')) return 'Data';
  if (path === '/ai' || path.startsWith('/ai/')) return 'AI';
  if (path.startsWith('/providers')) return 'Own API keys';
  if (path.startsWith('/integration-services')) return 'Integration catalog';
  if (path.startsWith('/integrations')) return 'Integrations';
  if (path.startsWith('/solutions')) return SOLUTIONS_WORD;
  if (path.startsWith('/gateways')) return 'Gateways';
  if (path.startsWith('/telegram')) return 'Telegram';
  if (path.startsWith('/settings')) return 'Settings';
  if (path.startsWith('/playground')) return 'Playground';
  if (path.startsWith('/console')) return 'Playground';
  if (path.startsWith('/help')) return 'Help';
  if (path.startsWith('/chat')) return 'Chat';
  if (path.startsWith('/executions')) return 'Executions';
  if (path.startsWith('/knowledge')) return 'Knowledge';
  if (path.startsWith('/mcp')) return 'MCP servers';
  if (path.startsWith('/prompts')) return 'Prompts';
  if (path.startsWith('/summary-prompts')) return 'Prompts';
  if (path.startsWith('/members')) return 'Members';
  if (path.startsWith('/users')) return 'Users';
  if (path.startsWith('/roles')) return 'Roles';
  if (path.startsWith('/models')) return 'AI providers & models';
  if (path.startsWith('/execution-profiles')) return 'Code execution';
  if (path.startsWith('/ssh-connections')) return 'SSH connections';
  if (path.startsWith('/subscription-runtimes')) return 'Subscription runtimes';
  if (path.startsWith('/apps')) return 'Apps';
  if (path.startsWith('/memory')) return 'Intelligence';
  if (path.startsWith('/skills')) return 'Skills';
  if (path.startsWith('/ssh')) return 'SSH execution';
  return 'HufAI';
}
