import { ReactNode } from 'react';
import { Card } from '@/components/ui/card';
import { cn } from '@/lib/utils';

interface BaseCardProps {
  children: ReactNode;
  onClick?: () => void;
  className?: string;
  hover?: boolean;
}

export function BaseCard({
  children,
  onClick,
  className,
  hover = true,
}: BaseCardProps) {
  return (
    <Card
      className={cn(
        'relative h-full',
        hover && 'transition-colors',
        onClick && 'cursor-pointer',
        hover && onClick && 'hover:border-ink',
        onClick && 'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
        className
      )}
      onClick={onClick}
      // Keyboard access (WCAG 2.1.1). Only fires when the card itself has focus,
      // so nested buttons and menus keep their own Enter/Space behaviour.
      tabIndex={onClick ? 0 : undefined}
      onKeyDown={
        onClick
          ? (e) => {
              if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) {
                e.preventDefault();
                onClick();
              }
            }
          : undefined
      }
    >
      {children}
    </Card>
  );
}
