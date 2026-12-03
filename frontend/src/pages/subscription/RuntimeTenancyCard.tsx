import { FormField, FormItem, FormLabel, FormControl, FormDescription, FormMessage } from '@/components/ui/form';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';

import type { UseFormReturn } from 'react-hook-form';
export function RuntimeTenancyCard({ form, tenancyPolicy }: { form: UseFormReturn<any, any, any>; tenancyPolicy: string }) {
  return (
    <>
        <Card className="border-line bg-panel">
          <CardHeader>
            <CardTitle className="text-subtitle">Tenancy</CardTitle>
            <CardDescription className="font-body text-ui-text text-steel">
              Who is allowed to use this runtime
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-6">
            <div className="grid gap-6 sm:grid-cols-2">
              <FormField
                control={form.control}
                name="owner_user"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Owner user</FormLabel>
                    <FormControl>
                      <Input placeholder="user@example.com" {...field} />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />
              <FormField
                control={form.control}
                name="tenancy_policy"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Tenancy policy</FormLabel>
                    <Select onValueChange={field.onChange} value={field.value}>
                      <FormControl>
                        <SelectTrigger>
                          <SelectValue placeholder="Select policy" />
                        </SelectTrigger>
                      </FormControl>
                      <SelectContent>
                        <SelectItem value="owner_only">Owner only</SelectItem>
                        <SelectItem value="explicit_users">Explicit users</SelectItem>
                        <SelectItem value="explicit_roles">Explicit roles</SelectItem>
                        <SelectItem value="system_managed_shared">System managed (shared)</SelectItem>
                      </SelectContent>
                    </Select>
                    <FormMessage />
                  </FormItem>
                )}
              />
            </div>

            {tenancyPolicy === 'explicit_users' && (
              <FormField
                control={form.control}
                name="allowed_users_json"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Allowed users (JSON)</FormLabel>
                    <FormControl>
                      <Textarea
                        placeholder='["user1@example.com", "user2@example.com"]'
                        className="font-mono text-xs min-h-[100px]"
                        {...field}
                      />
                    </FormControl>
                    <FormDescription>JSON array of allowed user emails.</FormDescription>
                    <FormMessage />
                  </FormItem>
                )}
              />
            )}

            {tenancyPolicy === 'explicit_roles' && (
              <FormField
                control={form.control}
                name="allowed_roles_json"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Allowed roles (JSON)</FormLabel>
                    <FormControl>
                      <Textarea
                        placeholder='["Huf Manager", "System Manager"]'
                        className="font-mono text-xs min-h-[100px]"
                        {...field}
                      />
                    </FormControl>
                    <FormDescription>JSON array of allowed role names.</FormDescription>
                    <FormMessage />
                  </FormItem>
                )}
              />
            )}
          </CardContent>
        </Card>
    </>
  );
}
