import React from 'react';
import { useTranslation } from 'react-i18next';
import { Text, View } from 'react-native';
import QRCode from 'react-native-qrcode-svg';

export interface QrTicketProps {
  qrPayload: string;
}

export function QrTicket({ qrPayload }: QrTicketProps) {
  const { t } = useTranslation();
  return (
    <View>
      <QRCode value={qrPayload} size={160} />
      <Text>{t('app.demoTicket')}</Text>
    </View>
  );
}

