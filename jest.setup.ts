jest.setTimeout(15000);

jest.mock('@react-native-async-storage/async-storage', () =>
  require('@react-native-async-storage/async-storage/jest/async-storage-mock')
);

jest.mock('expo-av', () => {
  class MockRecording {
    prepareToRecordAsync = jest.fn(async () => {});
    startAsync = jest.fn(async () => {});
    stopAndUnloadAsync = jest.fn(async () => {});
    getURI = jest.fn(() => 'file:///mock-recording.wav');
  }

  return {
    Audio: {
      Recording: MockRecording,
      setAudioModeAsync: jest.fn(async () => {}),
      AndroidOutputFormat: { DEFAULT: 0 },
      AndroidAudioEncoder: { DEFAULT: 0 },
      IOSOutputFormat: { LINEARPCM: 'lpcm' },
      IOSAudioQuality: { HIGH: 127 },
      Sound: {
        createAsync: jest.fn(async () => ({
          sound: {
            stopAsync: jest.fn(),
            unloadAsync: jest.fn(),
            setOnPlaybackStatusUpdate: jest.fn(),
          },
        })),
      },
      requestPermissionsAsync: jest.fn(async () => ({ status: 'granted' })),
      getPermissionsAsync: jest.fn(async () => ({ status: 'granted' })),
    },
  };
});

jest.mock('expo-notifications', () => ({
  setNotificationHandler: jest.fn(),
  getPermissionsAsync: jest.fn(async () => ({ status: 'granted' })),
  requestPermissionsAsync: jest.fn(async () => ({ status: 'granted' })),
  getDevicePushTokenAsync: jest.fn(async () => ({ type: 'fcm', data: 'mock-fcm-token' })),
  getExpoPushTokenAsync: jest.fn(async () => ({ type: 'expo', data: 'ExponentPushToken[mock]' })),
  scheduleNotificationAsync: jest.fn(async () => 'mock-notification-id'),
  setNotificationChannelAsync: jest.fn(async () => {}),
  AndroidImportance: { DEFAULT: 3, HIGH: 4 },
  SchedulableTriggerInputTypes: { TIME_INTERVAL: 'timeInterval' },
}));
