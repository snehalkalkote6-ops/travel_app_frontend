import React from 'react';
import { EmptyState } from '@/components/EmptyState';
import { LoadingSkeleton } from '@/components/LoadingSkeleton';

export interface EmptyOrErrorStateProps {
  variant?: 'loading' | 'empty' | 'error';
  title?: string;
  message?: string;
  actionLabel?: string;
  onAction?: () => void;
  secondaryLabel?: string;
  onSecondaryAction?: () => void;
  testID?: string;
}

export function EmptyOrErrorState({
  variant = 'empty',
  title,
  message,
  actionLabel,
  onAction,
  secondaryLabel,
  onSecondaryAction,
  testID,
}: EmptyOrErrorStateProps) {
  if (variant === 'loading') {
    return <LoadingSkeleton variant="screen" message={message} testID={testID} />;
  }

  return (
    <EmptyState
      variant={variant}
      title={title}
      message={message}
      actionLabel={actionLabel}
      onAction={onAction}
      secondaryLabel={secondaryLabel}
      onSecondaryAction={onSecondaryAction}
      testID={testID}
    />
  );
}
