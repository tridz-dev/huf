import { useEffect, useState, useMemo } from 'react';
import { useParams, useNavigate, useSearchParams } from 'react-router-dom';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { Form } from '../components/ui/form';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../components/ui/tabs';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '../components/ui/alert-dialog';
import { toast } from 'sonner';
import { Lock } from 'lucide-react';
import { Alert, AlertTitle, AlertDescription } from '../components/ui/alert';
import {
  getMCPServer,
  createMCPServer,
  updateMCPServer,
  deleteMCPServer,
  syncMCPTools,
  updateMCPTool,
  testMCPConnection,
  type MCPServerDoc,
} from '../services/mcpApi';
import { getFrappeErrorMessage } from '../lib/frappe-error';
import { MCPHeader } from '../components/mcp/MCPHeader';
import { DetailsTab } from '../components/mcp/DetailsTab';
import { ConnectionTab } from '../components/mcp/ConnectionTab';
import { ToolsTab } from '../components/mcp/ToolsTab';
import { mcpFormSchema, type MCPFormValues, type MCPTool } from '../components/mcp/types';
import { createFormSubmitHandler, type TabFieldMapping } from '../utils/formValidation';
import { useSaveShortcut } from '../hooks/useSaveShortcut';
import { linkMcpServerToAgent } from '../services/agentApi';
import { usePermissions } from '../contexts/PermissionsContext';
import { linkRoutes } from '@/lib/link-routes';

export function McpDetailsPage() {
  const { mcpId } = useParams<{ mcpId: string }>();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const fromAgent = searchParams.get('agent');
  const isNew = mcpId === 'new';
  const { hasCapability } = usePermissions();
  // Mirrors the backend capability requirement for MCP Server mutations
  // (system.mcp.manage) - without this the save button and delete action
  // were offered to any logged-in user regardless of capability.
  const canManageMcp = hasCapability('system.mcp.manage');

  // Tab configuration - single source of truth
  const tabConfig = {
    details: {
      label: 'Details',
      fields: ['server_name', 'enabled', 'description', 'tool_namespace', 'timeout_seconds'], // server_name is edited via the page header for new servers
      default: false,
      disabled: false,
    },
    connection: {
      label: 'Connection',
      fields: [
        'server_name',
        'transport_type',
        'server_url',
        'auth_type',
        'auth_header_name',
        'auth_header_value',
        'oauth_status',
        'oauth_scope',
        'oauth_extra_authorize_params',
        'oauth_redirect_uri',
        'oauth_authorization_endpoint',
        'oauth_token_endpoint',
        'oauth_registration_endpoint',
        'oauth_client_id',
        'oauth_client_secret',
        'oauth_discovery_status',
        'oauth_resource_metadata_url',
        'oauth_authorization_server',
        'oauth_client_registration_method',
        'oauth_metadata_json',
        'oauth_last_discovered_at',
        'oauth_discovery_error',
        'custom_headers',
      ],
      default: false,
      disabled: false,
    },
    tools: {
      label: 'Tools',
      fields: ['enable_auto_sync', 'auto_sync_interval'], // Tools tab has sync settings
      default: false,
      disabled: isNew, // Disabled for new MCP creation
    },
  } as const;

  // Extract derived values from tab config (memoized to avoid recreating on every render)
  const validTabs = useMemo(() => Object.keys(tabConfig), []);
  const defaultTab = useMemo(
    () => (isNew ? 'connection' : Object.entries(tabConfig).find(([, config]) => config.default)?.[0] || validTabs[0]),
    [validTabs, isNew]
  );
  const tabFieldMapping: TabFieldMapping = useMemo(
    () => Object.fromEntries(
      Object.entries(tabConfig).map(([key, config]) => [key, [...config.fields]])
    ),
    []
  );
  const tabLabels = useMemo(
    () => Object.fromEntries(
      Object.entries(tabConfig).map(([key, config]) => [key, config.label])
    ),
    []
  );
  
  // State to track active tab from URL hash
  const [activeTab, setActiveTab] = useState<string>(() => {
    const hashFromUrl = window.location.hash.slice(1);
    return (hashFromUrl && validTabs.includes(hashFromUrl)) ? hashFromUrl : defaultTab;
  });
  
  // Listen for hash changes (back/forward navigation)
  useEffect(() => {
    const handleHashChange = () => {
      const hashFromUrl = window.location.hash.slice(1);
      const tab = (hashFromUrl && validTabs.includes(hashFromUrl)) ? hashFromUrl : defaultTab;
      setActiveTab(tab);
    };
    
    window.addEventListener('hashchange', handleHashChange);
    return () => window.removeEventListener('hashchange', handleHashChange);
  }, [defaultTab, validTabs]);

  // Handler to update tab in URL hash
  const handleTabChange = (value: string) => {
    setActiveTab(value);
    // Only set hash if it's not the default tab, or clear hash if switching back to default
    if (value === defaultTab) {
      // Clear hash when switching to default tab
      window.history.replaceState(null, '', window.location.pathname);
    } else {
      // Set hash for non-default tabs
      window.location.hash = value;
    }
  };

  const [loading, setLoading] = useState(!isNew);
  const [saving, setSaving] = useState(false);
  const [tools, setTools] = useState<MCPTool[]>([]);
  const [syncing, setSyncing] = useState(false);
  const [testingConnection, setTestingConnection] = useState(false);
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const form = useForm<MCPFormValues>({
    resolver: zodResolver(mcpFormSchema),
    defaultValues: {
      server_name: '',
      enabled: true,
      description: '',
      tool_namespace: '',
      timeout_seconds: undefined,
      transport_type: 'http',
      server_url: '',
      auth_type: 'oauth',
      auth_header_name: '',
      auth_header_value: '',
      oauth_status: 'Not Connected',
      oauth_scope: '',
      oauth_extra_authorize_params: '',
      oauth_redirect_uri: '',
      oauth_authorization_endpoint: '',
      oauth_token_endpoint: '',
      oauth_registration_endpoint: '',
      oauth_client_id: '',
      oauth_client_secret: '',
      oauth_discovery_status: 'Not Started',
      oauth_resource_metadata_url: '',
      oauth_authorization_server: '',
      oauth_client_registration_method: '',
      oauth_metadata_json: '',
      oauth_last_discovered_at: '',
      oauth_discovery_error: '',
      auto_sync_interval: 1,
      enable_auto_sync: false,
      custom_headers: [],
    },
  });

  const watchEnabled = form.watch('enabled');
  const watchServerUrl = form.watch('server_url');
  const isDirty = form.formState.isDirty;
  const [lastSync, setLastSync] = useState<string | undefined>();

  // Auto-derive server_name from URL when creating a new MCP server
  useEffect(() => {
    if (!isNew) return;
    const currentName = form.getValues('server_name');
    if (currentName) return;
    try {
      const url = new URL(watchServerUrl.startsWith('http') ? watchServerUrl : `https://${watchServerUrl}`);
      const host = url.hostname.replace(/^www\./, '');
      const derived = host.split('.')[0] || host;
      if (derived) {
        form.setValue('server_name', derived, { shouldDirty: false });
      }
    } catch {
      // invalid URL, ignore
    }
  }, [watchServerUrl, isNew, form]);

  // Load MCP server data when id is available (only for edit mode)
  useEffect(() => {
    if (mcpId && !isNew) {
      getMCPServer(mcpId).then((data: MCPServerDoc) => {
        form.reset({
          server_name: data.server_name || '',
          enabled: data.enabled === 1,
          description: data.description || '',
          tool_namespace: data.tool_namespace || '',
          timeout_seconds: data.timeout_seconds,
          transport_type: data.transport_type || 'http',
          server_url: data.server_url || '',
          auth_type: data.auth_type || 'none',
          auth_header_name: data.auth_header_name || '',
          auth_header_value: '', // Don't load the encrypted value
          oauth_status: data.oauth_status || 'Not Connected',
          oauth_scope: data.oauth_scope || '',
          oauth_extra_authorize_params: data.oauth_extra_authorize_params || '',
          oauth_redirect_uri: data.oauth_redirect_uri || '',
          oauth_authorization_endpoint: data.oauth_authorization_endpoint || '',
          oauth_token_endpoint: data.oauth_token_endpoint || '',
          oauth_registration_endpoint: data.oauth_registration_endpoint || '',
          oauth_client_id: data.oauth_client_id || '',
          oauth_client_secret: '', // Don't load the encrypted value
          oauth_discovery_status: data.oauth_discovery_status || 'Not Started',
          oauth_resource_metadata_url: data.oauth_resource_metadata_url || '',
          oauth_authorization_server: data.oauth_authorization_server || '',
          oauth_client_registration_method: data.oauth_client_registration_method || '',
          oauth_metadata_json: data.oauth_metadata_json || '',
          oauth_last_discovered_at: data.oauth_last_discovered_at || '',
          oauth_discovery_error: data.oauth_discovery_error || '',
          auto_sync_interval: data.auto_sync_interval ?? 1,
          enable_auto_sync: data.enable_auto_sync === 1,
          custom_headers: data.custom_headers || [],
        });
        
        // Load last_sync
        setLastSync(data.last_sync);
        
        // Load tools from child table
        if (data.tools && Array.isArray(data.tools)) {
          setTools(data.tools as MCPTool[]);
        } else {
          setTools([]);
        }
        
        setLoading(false);
      }).catch((error) => {
        console.error('Error loading MCP server:', error);
        const errorMessage = getFrappeErrorMessage(error);
        toast.error(errorMessage || 'Failed to load MCP server details');
        setLoading(false);
      });
    } else if (isNew) {
      // New MCP server mode - form already has default values
      setLoading(false);
      setTools([]);
    }
  }, [mcpId, isNew, form]);

  const onSubmit = async (values: MCPFormValues) => {
    setSaving(true);
    try {
      // Convert form values to MCPServerDoc format
      const mcpData: Partial<MCPServerDoc> = {
        server_name: values.server_name,
        enabled: values.enabled ? 1 : 0,
        description: values.description || '',
        tool_namespace: values.tool_namespace || '',
        timeout_seconds: values.timeout_seconds,
        transport_type: values.transport_type,
        server_url: values.server_url,
        auth_type: values.auth_type || 'none',
        auth_header_name: values.auth_header_name || '',
        auth_header_value: values.auth_header_value || '',
        enable_auto_sync: values.enable_auto_sync ? 1 : 0,
        auto_sync_interval: values.auto_sync_interval,
        oauth_scope: values.oauth_scope || '',
        oauth_extra_authorize_params: values.oauth_extra_authorize_params || '',
        oauth_redirect_uri: values.oauth_redirect_uri || '',
        oauth_authorization_endpoint: values.oauth_authorization_endpoint || '',
        oauth_token_endpoint: values.oauth_token_endpoint || '',
        oauth_registration_endpoint: values.oauth_registration_endpoint || '',
        oauth_client_id: values.oauth_client_id || '',
        oauth_client_secret: values.oauth_client_secret || '',
        custom_headers: values.custom_headers || [],
      };

      if (isNew) {
        // Create new MCP server
        const newMCP = await createMCPServer(mcpData);

        if (fromAgent) {
          const linkedServer = await linkMcpServerToAgent(fromAgent, newMCP.name);
          toast.success('MCP server created and linked to agent');
          navigate(`${linkRoutes.agent(fromAgent)}#tools`, {
            state: { linkedMcpServer: linkedServer, showTab: 'tools' },
            replace: true,
          });
          return;
        }

        toast.success('MCP server created successfully!');
        // Reset form state with the created server's values
        form.reset({
          server_name: newMCP.server_name || '',
          enabled: newMCP.enabled === 1,
          description: newMCP.description || '',
          tool_namespace: newMCP.tool_namespace || '',
          timeout_seconds: newMCP.timeout_seconds,
          transport_type: newMCP.transport_type || 'http',
          server_url: newMCP.server_url || '',
          auth_type: newMCP.auth_type || 'none',
          auth_header_name: newMCP.auth_header_name || '',
          auth_header_value: '', // Don't reset the encrypted value
          oauth_status: newMCP.oauth_status || 'Not Connected',
          oauth_scope: newMCP.oauth_scope || '',
          oauth_extra_authorize_params: newMCP.oauth_extra_authorize_params || '',
          oauth_redirect_uri: newMCP.oauth_redirect_uri || '',
          oauth_authorization_endpoint: newMCP.oauth_authorization_endpoint || '',
          oauth_token_endpoint: newMCP.oauth_token_endpoint || '',
          oauth_registration_endpoint: newMCP.oauth_registration_endpoint || '',
          oauth_client_id: newMCP.oauth_client_id || '',
          oauth_client_secret: '', // Don't reset the encrypted value
          oauth_discovery_status: newMCP.oauth_discovery_status || 'Not Started',
          oauth_resource_metadata_url: newMCP.oauth_resource_metadata_url || '',
          oauth_authorization_server: newMCP.oauth_authorization_server || '',
          oauth_client_registration_method: newMCP.oauth_client_registration_method || '',
          oauth_metadata_json: newMCP.oauth_metadata_json || '',
          oauth_last_discovered_at: newMCP.oauth_last_discovered_at || '',
          oauth_discovery_error: newMCP.oauth_discovery_error || '',
          auto_sync_interval: newMCP.auto_sync_interval ?? 1,
          enable_auto_sync: newMCP.enable_auto_sync === 1,
          custom_headers: newMCP.custom_headers || [],
        });
        
        // Load tools if available
        if (newMCP.tools && Array.isArray(newMCP.tools)) {
          setTools(newMCP.tools as MCPTool[]);
        }
        
        // Navigate to the edit page with the new server's ID
        navigate(`/mcp/${newMCP.name}`);
      } else if (mcpId) {
        // Update existing MCP server
        const updated = await updateMCPServer(mcpId, mcpData);
        toast.success('MCP server updated successfully!');
        // Reset form state with the updated values to mark form as clean
        form.reset({
          server_name: values.server_name,
          enabled: values.enabled,
          description: values.description,
          tool_namespace: values.tool_namespace,
          timeout_seconds: values.timeout_seconds,
          transport_type: values.transport_type,
          server_url: values.server_url,
          auth_type: values.auth_type,
          auth_header_name: values.auth_header_name,
          auth_header_value: '', // Don't reset the encrypted value
          oauth_status: values.oauth_status,
          oauth_scope: values.oauth_scope,
          oauth_extra_authorize_params: values.oauth_extra_authorize_params,
          oauth_redirect_uri: values.oauth_redirect_uri,
          oauth_authorization_endpoint: values.oauth_authorization_endpoint,
          oauth_token_endpoint: values.oauth_token_endpoint,
          oauth_registration_endpoint: values.oauth_registration_endpoint,
          oauth_client_id: values.oauth_client_id,
          oauth_client_secret: '', // Don't reset the encrypted value
          oauth_discovery_status: values.oauth_discovery_status,
          oauth_resource_metadata_url: values.oauth_resource_metadata_url,
          oauth_authorization_server: values.oauth_authorization_server,
          oauth_client_registration_method: values.oauth_client_registration_method,
          oauth_metadata_json: values.oauth_metadata_json,
          oauth_last_discovered_at: values.oauth_last_discovered_at,
          oauth_discovery_error: values.oauth_discovery_error,
          auto_sync_interval: values.auto_sync_interval,
          enable_auto_sync: values.enable_auto_sync,
          custom_headers: values.custom_headers,
        });

        // Reload tools after update
        if (updated.tools && Array.isArray(updated.tools)) {
          setTools(updated.tools as MCPTool[]);
        }

        if (updated.name && updated.name !== mcpId) {
          navigate(`/mcp/${encodeURIComponent(updated.name)}`, { replace: true });
          return;
        }
      }
    } catch (error) {
      console.error(`Error ${isNew ? 'creating' : 'updating'} MCP server:`, error);
      const errorMessage = getFrappeErrorMessage(error);
      toast.error(errorMessage || `Failed to ${isNew ? 'create' : 'update'} MCP server. Please try again.`);
    } finally {
      setSaving(false);
    }
  };

  // Memoize the form submit handler to avoid recreating it on every render
  const handleFormSubmit = useMemo(
    () => createFormSubmitHandler(form, activeTab, tabFieldMapping, tabLabels, onSubmit),
    [form, activeTab, tabFieldMapping, tabLabels, onSubmit]
  );

  // Show save button for new servers or when form is dirty
  const showSaveButton = canManageMcp && (isNew || isDirty);

  useSaveShortcut({
    onSave: handleFormSubmit,
    enabled: showSaveButton,
    isSubmitting: saving,
  });

  // Handle tool sync (used by header button)
  const handleSyncTools = async () => {
    if (!mcpId || isNew) {
      toast.error('Please save the MCP server first before syncing tools');
      return;
    }

    setSyncing(true);
    try {
      const result = await syncMCPTools(mcpId);
      if (result.success) {
        toast.success(`Successfully synced ${result.tool_count || 0} tools`);
        if (result.requires_approval?.length) {
          toast.info(`${result.requires_approval.length} tool${result.requires_approval.length === 1 ? '' : 's'} need approval before an agent can run them (${result.requires_approval.slice(0, 3).join(', ')}${result.requires_approval.length > 3 ? ', ...' : ''}). Turn off "Requires Approval" on a tool you trust.`);
        }
        // Reload MCP server to get updated tools
        const updatedData = await getMCPServer(mcpId);
        if (updatedData.tools && Array.isArray(updatedData.tools)) {
          setTools(updatedData.tools as MCPTool[]);
        }
        // Update last_sync state
        if (updatedData.last_sync) {
          setLastSync(updatedData.last_sync);
        }
      } else {
        toast.error(result.error || 'Failed to sync tools');
      }
    } catch (error) {
      console.error('Error syncing tools:', error);
      const errorMessage = getFrappeErrorMessage(error);
      toast.error(errorMessage || 'Failed to sync tools');
    } finally {
      setSyncing(false);
    }
  };

  // Handle test connection
  const handleTestConnection = async () => {
    if (!mcpId || isNew) {
      toast.error('Please save the MCP server first before testing connection');
      return;
    }

    setTestingConnection(true);
    try {
      const result = await testMCPConnection(mcpId);
      if (result.success) {
        toast.success('Connection successful!');
      } else {
        toast.error(result.error || 'Connection test failed');
      }
    } catch (error) {
      console.error('Error testing connection:', error);
      const errorMessage = getFrappeErrorMessage(error);
      toast.error(errorMessage || 'Failed to test connection');
    } finally {
      setTestingConnection(false);
    }
  };

  // Handle tool toggle
  const handleToolToggle = async (toolName: string, enabled: boolean) => {
    if (!mcpId || isNew) {
      return;
    }

    try {
      // Update tool optimistically
      const updatedTools: MCPTool[] = tools.map((tool) =>
        tool.name === toolName ? { ...tool, enabled: (enabled ? 1 : 0) as 0 | 1 } : tool
      );
      setTools(updatedTools);

      // Update via API
      await updateMCPTool(mcpId, toolName, enabled);
      toast.success(`Tool ${enabled ? 'enabled' : 'disabled'} successfully`);
      
      // Reload to ensure sync
      const updatedData = await getMCPServer(mcpId);
      if (updatedData.tools && Array.isArray(updatedData.tools)) {
        setTools(updatedData.tools as MCPTool[]);
      }
    } catch (error) {
      console.error('Error toggling tool:', error);
      const errorMessage = getFrappeErrorMessage(error);
      toast.error(errorMessage || 'Failed to update tool');
      // Revert on error
      const updatedData = await getMCPServer(mcpId);
      if (updatedData.tools && Array.isArray(updatedData.tools)) {
        setTools(updatedData.tools as MCPTool[]);
      }
    }
  };

  // One-click "Save & Connect" for URL-first MCP servers.
  // Creates the doc, navigates to the edit page, and returns the new server name
  // so the Connection tab can immediately start OAuth discovery.
  const handleSaveAndConnect = async (): Promise<string | undefined> => {
    const isValid = await form.trigger();
    if (!isValid) {
      toast.error('Please fill in the required fields before connecting.');
      return undefined;
    }

    const values = form.getValues();
    const mcpData: Partial<MCPServerDoc> = {
      server_name: values.server_name,
      enabled: values.enabled ? 1 : 0,
      description: values.description || '',
      tool_namespace: values.tool_namespace || '',
      timeout_seconds: values.timeout_seconds,
      transport_type: values.transport_type,
      server_url: values.server_url,
      auth_type: values.auth_type || 'oauth',
      auth_header_name: values.auth_header_name || '',
      auth_header_value: values.auth_header_value || '',
      enable_auto_sync: values.enable_auto_sync ? 1 : 0,
      auto_sync_interval: values.auto_sync_interval,
      oauth_scope: values.oauth_scope || '',
      oauth_extra_authorize_params: values.oauth_extra_authorize_params || '',
      oauth_redirect_uri: values.oauth_redirect_uri || '',
      oauth_authorization_endpoint: values.oauth_authorization_endpoint || '',
      oauth_token_endpoint: values.oauth_token_endpoint || '',
      oauth_registration_endpoint: values.oauth_registration_endpoint || '',
      oauth_client_id: values.oauth_client_id || '',
      oauth_client_secret: values.oauth_client_secret || '',
      custom_headers: values.custom_headers || [],
    };

    try {
      const newMCP = await createMCPServer(mcpData);

      if (fromAgent) {
        const linkedServer = await linkMcpServerToAgent(fromAgent, newMCP.name);
        toast.success('MCP server created and linked to agent');
        navigate(`${linkRoutes.agent(fromAgent)}#tools`, {
          state: { linkedMcpServer: linkedServer, showTab: 'tools' },
          replace: true,
        });
        return undefined;
      }

      toast.success('MCP server created. Starting OAuth connection...');
      form.reset({
        server_name: newMCP.server_name || '',
        enabled: newMCP.enabled === 1,
        description: newMCP.description || '',
        tool_namespace: newMCP.tool_namespace || '',
        timeout_seconds: newMCP.timeout_seconds,
        transport_type: newMCP.transport_type || 'http',
        server_url: newMCP.server_url || '',
        auth_type: newMCP.auth_type || 'oauth',
        auth_header_name: newMCP.auth_header_name || '',
        auth_header_value: '',
        oauth_status: newMCP.oauth_status || 'Not Connected',
        oauth_scope: newMCP.oauth_scope || '',
        oauth_extra_authorize_params: newMCP.oauth_extra_authorize_params || '',
        oauth_redirect_uri: newMCP.oauth_redirect_uri || '',
        oauth_authorization_endpoint: newMCP.oauth_authorization_endpoint || '',
        oauth_token_endpoint: newMCP.oauth_token_endpoint || '',
        oauth_registration_endpoint: newMCP.oauth_registration_endpoint || '',
        oauth_client_id: newMCP.oauth_client_id || '',
        oauth_client_secret: '',
        oauth_discovery_status: newMCP.oauth_discovery_status || 'Not Started',
        oauth_resource_metadata_url: newMCP.oauth_resource_metadata_url || '',
        oauth_authorization_server: newMCP.oauth_authorization_server || '',
        oauth_client_registration_method: newMCP.oauth_client_registration_method || '',
        oauth_metadata_json: newMCP.oauth_metadata_json || '',
        oauth_last_discovered_at: newMCP.oauth_last_discovered_at || '',
        oauth_discovery_error: newMCP.oauth_discovery_error || '',
        auto_sync_interval: newMCP.auto_sync_interval ?? 1,
        enable_auto_sync: newMCP.enable_auto_sync === 1,
        custom_headers: newMCP.custom_headers || [],
      });

      navigate(`/mcp/${newMCP.name}`);
      return newMCP.name;
    } catch (error) {
      console.error('Error creating MCP server:', error);
      const errorMessage = getFrappeErrorMessage(error);
      toast.error(errorMessage || 'Failed to create MCP server. Please try again.');
      return undefined;
    }
  };

  const handleCancel = () => {
    navigate(-1);
  };

  const handleDeleteConfirm = async () => {
    if (!mcpId) return;

    setDeleting(true);
    try {
      await deleteMCPServer(mcpId);
      toast.success('MCP server deleted');
      navigate('/mcp');
    } catch (error) {
      toast.error(getFrappeErrorMessage(error));
      setDeleting(false);
    }
  };

  if (loading) {
    return (
      <div className="flex h-full items-center justify-center">
        <div className="font-body text-steel-soft">Loading MCP server...</div>
      </div>
    );
  }

  return (
    <div className="h-full overflow-auto">
      <div className="p-6 space-y-6 max-w-6xl mx-auto">
        {!canManageMcp && (
          <Alert>
            <Lock className="h-4 w-4" />
            <AlertTitle>Read-only</AlertTitle>
            <AlertDescription>
              {isNew
                ? "You don't have permission to create MCP servers. Contact a Huf Admin for access."
                : "You don't have permission to edit this MCP server. Changes won't be saved."}
            </AlertDescription>
          </Alert>
        )}
        <MCPHeader
          form={form}
          watchEnabled={watchEnabled}
          isNew={isNew}
          showSaveButton={showSaveButton}
          saving={saving}
          syncing={syncing}
          testingConnection={testingConnection}
          fromAgent={fromAgent || undefined}
          onSave={handleFormSubmit}
          onCancel={fromAgent ? handleCancel : undefined}
          onSync={handleSyncTools}
          onTestConnection={handleTestConnection}
          onDelete={!isNew && !fromAgent && canManageMcp ? () => setDeleteDialogOpen(true) : undefined}
        />

        <Form {...form}>
          <form onSubmit={handleFormSubmit} className="space-y-6">
            <Tabs value={activeTab} onValueChange={handleTabChange} className="w-full">
              <TabsList layout="grid" cols={3}>
                {Object.entries(tabConfig).map(([tabKey, config]) => (
                  <TabsTrigger key={tabKey} value={tabKey} disabled={config.disabled}>
                    {config.label}
                  </TabsTrigger>
                ))}
              </TabsList>

              <TabsContent value="details" className="space-y-4">
                <DetailsTab form={form} isNew={isNew} />
              </TabsContent>

              <TabsContent value="connection" className="space-y-4">
                <ConnectionTab
                  form={form}
                  serverName={mcpId || ''}
                  isNew={isNew}
                  onSaveAndConnect={isNew && canManageMcp ? handleSaveAndConnect : undefined}
                />
              </TabsContent>

              <TabsContent value="tools" className="space-y-4">
                <ToolsTab
                  form={form}
                  tools={tools}
                  lastSync={lastSync}
                  onToolToggle={handleToolToggle}
                  onSync={handleSyncTools}
                  syncing={syncing}
                />
              </TabsContent>
            </Tabs>
          </form>
        </Form>

        <AlertDialog open={deleteDialogOpen} onOpenChange={(next) => { if (!deleting) setDeleteDialogOpen(next); }}>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Delete "{form.watch('server_name') || mcpId}"?</AlertDialogTitle>
              <AlertDialogDescription>
                This will permanently delete the MCP server. Agents referencing it may
                lose tool access. This action cannot be undone.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>Cancel</AlertDialogCancel>
              <AlertDialogAction
                onClick={handleDeleteConfirm}
                disabled={deleting}
                className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              >
                {deleting ? 'Deleting...' : 'Delete'}
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </div>
    </div>
  );
}
