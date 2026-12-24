import { FormField, FormItem, FormLabel, FormControl, FormDescription, FormMessage } from '@/components/ui/form';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { type SSHConnectionDoc } from '@/services/sshConnectionApi';

import type { UseFormReturn } from 'react-hook-form';
export function RuntimeTransportCard({ form, transportType, sshConnections }: { form: UseFormReturn<any, any, any>; transportType: string; sshConnections: SSHConnectionDoc[] }) {
  return (
    <>
        <Card className="border-line bg-panel">
          <CardHeader>
            <CardTitle className="text-subtitle">Transport</CardTitle>
            <CardDescription className="font-body text-ui-text text-steel">
              Where the CLI process actually runs
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-6">
            <FormField
              control={form.control}
              name="transport_type"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Transport type</FormLabel>
                  <Select onValueChange={field.onChange} value={field.value}>
                    <FormControl>
                      <SelectTrigger>
                        <SelectValue placeholder="Select transport" />
                      </SelectTrigger>
                    </FormControl>
                    <SelectContent>
                      <SelectItem value="Local">Local</SelectItem>
                      <SelectItem value="Docker">Docker</SelectItem>
                      <SelectItem value="SSH">SSH</SelectItem>
                      <SelectItem value="Connector">Your computer (connector)</SelectItem>
                    </SelectContent>
                  </Select>
                  {transportType === 'Connector' && (
                    <FormDescription>
                      Each person answers their own runs: run <code>huf connect claude</code> on your computer.
                    </FormDescription>
                  )}
                  <FormMessage />
                </FormItem>
              )}
            />

            {transportType !== 'Local' && transportType !== 'Connector' && (
              <FormField
                control={form.control}
                name="working_directory"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Working directory</FormLabel>
                    <FormControl>
                      <Input placeholder="/workspace" {...field} />
                    </FormControl>
                    <FormDescription>Required for non-Local transports.</FormDescription>
                    <FormMessage />
                  </FormItem>
                )}
              />
            )}

            {transportType === 'SSH' && (
              <FormField
                control={form.control}
                name="ssh_connection"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>SSH connection</FormLabel>
                    <Select onValueChange={field.onChange} value={field.value}>
                      <FormControl>
                        <SelectTrigger>
                          <SelectValue placeholder="Select an SSH connection" />
                        </SelectTrigger>
                      </FormControl>
                      <SelectContent>
                        {sshConnections.map((conn) => (
                          <SelectItem key={conn.name} value={conn.name}>
                            {conn.display_name || conn.name}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                    <FormDescription>
                      Manage credentials for this connection under SSH connections.
                    </FormDescription>
                    <FormMessage />
                  </FormItem>
                )}
              />
            )}

            {transportType === 'Docker' && (
              <div className="grid gap-6 sm:grid-cols-3">
                <FormField
                  control={form.control}
                  name="docker_container"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Docker container</FormLabel>
                      <FormControl>
                        <Input placeholder="container name or id" {...field} />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
                <FormField
                  control={form.control}
                  name="docker_context"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Docker context</FormLabel>
                      <FormControl>
                        <Input placeholder="default" {...field} />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
                <FormField
                  control={form.control}
                  name="docker_workdir"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Docker workdir</FormLabel>
                      <FormControl>
                        <Input placeholder="/app" {...field} />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              </div>
            )}
          </CardContent>
        </Card>
    </>
  );
}
