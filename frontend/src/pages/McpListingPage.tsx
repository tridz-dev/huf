import { useResourceAccess } from '@/hooks/permissions/useResourceAccess';
import { useEffect } from 'react';
import { Calendar, Settings, Tag, Server } from 'lucide-react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { ExternalCapabilitiesTab } from '@/components/external/ExternalCapabilitiesTab';
import { ExternalAgentsPanel } from '@/components/external/agents/ExternalAgentsPanel';
import { toast } from 'sonner';
import { PageFrame } from '@/layouts/PageFrame';
import { FilterBar, GridView, ItemCard, LoadMoreButton, EmptyState } from '../components/dashboard';
import { useInfiniteScroll } from '../hooks/useInfiniteScroll';
import { getMCPServers } from '../services/mcpApi';
import { formatTimeAgo } from '../utils/time';
import type { MCPServerDoc } from '../services/mcpApi';
import type { BadgeVariant } from '@/utils/status';

function getMcpStatus(server: MCPServerDoc): { label: string; variant: BadgeVariant } {
  if (server.enabled !== 1) return { label: 'disabled', variant: 'secondary' };
  if (server.auth_type === 'oauth') {
    if (server.oauth_status === 'Connected') return { label: 'connected', variant: 'success' };
    if (server.oauth_status === 'Token Expired') return { label: 'token expired', variant: 'destructive' };
    return { label: 'not connected', variant: 'outline' };
  }
  return { label: 'enabled', variant: 'success' };
}

export function McpTabsBar({ active }: { active: 'servers' | 'published' | 'agents' }) {
  const [, setParams] = useSearchParams();
  return (
    <Tabs
      value={active}
      onValueChange={(v) => setParams(v === 'published' || v === 'agents' ? { tab: v } : {}, { replace: true })}
    >
      <TabsList className="w-fit shrink-0" data-testid="mcp-tabs">
        <TabsTrigger value="servers">Servers I connect to</TabsTrigger>
        <TabsTrigger value="published">Published to clients</TabsTrigger>
        <TabsTrigger value="agents">Connected agents</TabsTrigger>
      </TabsList>
    </Tabs>
  );
}

/** MCP servers Huf connects to, and the capabilities Huf publishes to external MCP clients. */
export default function McpListingPage() {
  const [params] = useSearchParams();
  if (params.get('tab') === 'published') {
    return (
      <PageFrame title="MCP servers" tabs={<McpTabsBar active="published" />}>
        <ExternalCapabilitiesTab view={params.get('view') === 'approvals' ? 'approvals' : 'capabilities'} />
      </PageFrame>
    );
  }
  if (params.get('tab') === 'agents') {
    return (
      <PageFrame title="MCP servers" tabs={<McpTabsBar active="agents" />}>
        <ExternalAgentsPanel />
      </PageFrame>
    );
  }
  return <McpServersView />;
}

function McpServersView() {
  const navigate = useNavigate();
  const access = useResourceAccess('mcp');

  const {
    items: servers,
    hasMore,
    initialLoading,
    loadingMore,
    search,
    setSearch,
    loadMore,
    total,
    error,
  } = useInfiniteScroll<
    { page?: number; limit?: number; start?: number; search?: string },
    MCPServerDoc
  >({
    fetchFn: async (params) => {
      const response = await getMCPServers({
        page: params.page,
        limit: params.limit,
        start: params.start,
        search: params.search,
      });

      // Handle both old (array) and new (paginated) response formats
      if (Array.isArray(response)) {
        return {
          data: response,
          hasMore: false,
          total: response.length,
        };
      }

      // Convert PaginatedMCPServersResponse to PaginatedResponse format
      return {
        data: response.items,
        hasMore: response.hasMore,
        total: response.total,
      };
    },
    initialParams: {},
    pageSize: 20,
    debounceMs: 300,
    autoLoad: true,
  });

  // Show error toast when there's an error
  useEffect(() => {
    if (error) {
      toast.error('Failed to load MCP servers', {
        description: error.message || 'An error occurred while fetching MCP servers. Please try again.',
        duration: 5000,
      });
    }
  }, [error]);

  return (
    <PageFrame
      title="MCP servers"
      tabs={<McpTabsBar active="servers" />}
      filters={
        <FilterBar
          searchPlaceholder="Search MCP servers..."
          searchValue={search}
          onSearchChange={setSearch}
        />
      }
    >
      {error && !initialLoading && (
        <div className="text-center py-12">
          <p className="text-destructive mb-4">Failed to load MCP servers</p>
          <p className="text-sm text-steel mb-4">{error.message || 'An error occurred while fetching MCP servers.'}</p>
        </div>
      )}
      <GridView
        items={servers}
        columns={{ sm: 1, md: 2, lg: 3 }}
        loading={initialLoading}
        emptyState={
          search ? (
            <EmptyState
              variant="no-results"
              icon={Server}
              title="No MCP servers found"
              filterTerm={search}
              secondaryAction={{ label: 'Clear search', onClick: () => setSearch('') }}
            />
          ) : (
            <EmptyState
              variant="create"
              icon={Server}
              title="No MCP servers"
              description="Connect a server to expand agent capabilities."
              action={access.canCreate ? { label: 'New MCP server', onClick: () => navigate('/mcp/new') } : undefined}
            />
          )
        }
        renderItem={(server) => {
          const status = getMcpStatus(server);
          return (
            <ItemCard
              title={server.server_name || server.name}
              description={server.description?.slice(0, 100) || 'No description'}
              status={{
                label: status.label,
                variant: status.variant,
              }}
              metadata={[
                ...(server.tool_namespace ? [{ label: 'Namespace', value: server.tool_namespace, icon: Tag }] : []),
                { label: 'Last sync', value: server.last_sync ? formatTimeAgo(server.last_sync) : 'Never', icon: Calendar },
              ]}
              actions={[
                {
                  icon: Settings,
                  label: 'Configure',
                  onClick: () => navigate(`/mcp/${server.name}`),
                },
              ]}
              onClick={() => navigate(`/mcp/${server.name}`)}
            />
          );
        }}
        keyExtractor={(server) => server.name}
      />
      <LoadMoreButton
        hasMore={hasMore}
        loading={loadingMore}
        onLoadMore={loadMore}
        disabled={!!search || initialLoading}
      />
      {!hasMore && servers.length > 0 && (
        <div className="text-center py-4 text-sm font-body text-steel">
          {total !== undefined ? `Showing all ${total} MCP servers` : 'No more MCP servers to load'}
        </div>
      )}
    </PageFrame>
  );
}
