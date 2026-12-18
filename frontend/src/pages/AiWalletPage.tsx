import { UnifiedLayout } from '@/layouts/UnifiedLayout';
import { PageFrame } from '@/layouts/PageFrame';
import { WalletLanding } from '@/components/hufInference/wallet/WalletLanding';
import { WalletDashboard } from '@/components/hufInference/wallet/WalletDashboard';
import { refreshWallet, useHufWallet } from '@/components/hufInference/walletStore';
import { WALLET_COPY } from '@/components/hufInference/walletCopy';

export function AiWalletPage() {
  const { status } = useHufWallet();
  return (
    <PageFrame title={WALLET_COPY.nav_ai}>
      {status === 'connected' ? (
        <WalletDashboard />
      ) : status === 'disconnected' ? (
        <WalletLanding onComplete={() => void refreshWallet()} />
      ) : null}
    </PageFrame>
  );
}

export default function AiWalletPageWrapper() {
  return (
    <UnifiedLayout>
      <AiWalletPage />
    </UnifiedLayout>
  );
}
