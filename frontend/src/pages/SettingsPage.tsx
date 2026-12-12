import { AddOnsTab } from '@/components/settings/AddOnsTab';
import { PageFrame } from '@/layouts/PageFrame';

export default function DeskAiSettingsPage() {
  return (
    <PageFrame title="DeskAI" className="max-w-4xl">
      <AddOnsTab />
    </PageFrame>
  );
}
