import { useResource } from '@/hooks/useResource';
import { ResourceBoundary } from '@/components/ui/resource-state';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { getPublishingStatus } from '@/services/external/capabilityApi';
import { PublishingDisabledBanner } from './PublishingDisabledBanner';
import { PublishedCapabilitiesPanel } from './PublishedCapabilitiesPanel';
import { CapabilityApprovalsPanel } from './CapabilityApprovalsPanel';
import { CapabilityAuditPanel } from './CapabilityAuditPanel';

/** Publishing, client authorization, approvals and recent requests for capabilities exposed over MCP. */
export function ExternalCapabilitiesTab({ view = 'capabilities' }: { view?: 'capabilities' | 'approvals' }) {
  const status = useResource(['mcp-capabilities', 'status'], getPublishingStatus, { staleWhileRevalidate: false });
  return (
    <ResourceBoundary resource={status} errorTitle="Could not load publishing status" empty={false}>
      {(s) => (
        <div className="space-y-4">
          {!s.enabled && <PublishingDisabledBanner />}
          <Tabs key={view} defaultValue={view}>
            <TabsList>
              <TabsTrigger value="capabilities">Capabilities</TabsTrigger>
              <TabsTrigger value="approvals">Approvals</TabsTrigger>
              <TabsTrigger value="recent">Recent requests</TabsTrigger>
            </TabsList>
            <TabsContent value="capabilities" className="pt-4"><PublishedCapabilitiesPanel status={s} /></TabsContent>
            <TabsContent value="approvals" className="pt-4"><CapabilityApprovalsPanel /></TabsContent>
            <TabsContent value="recent" className="pt-4"><CapabilityAuditPanel scope={s.can_view_all_requests ? 'all' : 'own'} /></TabsContent>
          </Tabs>
        </div>
      )}
    </ResourceBoundary>
  );
}
