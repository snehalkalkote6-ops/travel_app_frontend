
jest.mock('@react-native-async-storage/async-storage', () =>
  require('@react-native-async-storage/async-storage/jest/async-storage-mock')
);

jest.mock('expo-audio', () => {
  class MockAudioRecorder {
    uri = 'file:///mock-recording.wav';
    isRecording = false;
    prepareToRecordAsync = jest.fn(async () => {});
    record = jest.fn(() => {
      this.isRecording = true;
    });
    stop = jest.fn(async () => {
      this.isRecording = false;
    });
    getStatus = jest.fn(() => ({
      canRecord: true,
      isRecording: this.isRecording,
      durationMillis: 500,
      fileSize: 16000,
      mediaServicesDidReset: false,
      url: this.uri,
    }));
  }

  return {
    AudioModule: {
      AudioRecorder: MockAudioRecorder,
    },
    setAudioModeAsync: jest.fn(async () => {}),
    createAudioPlayer: jest.fn(() => ({
      play: jest.fn(),
      pause: jest.fn(),
      remove: jest.fn(),
      addListener: jest.fn(() => ({ remove: jest.fn() })),
    })),
    requestRecordingPermissionsAsync: jest.fn(async () => ({ status: 'granted' })),
    getRecordingPermissionsAsync: jest.fn(async () => ({ status: 'granted' })),
  };
});

jest.mock('expo-notifications', () => ({
  setNotificationHandler: jest.fn(),
  getPermissionsAsync: jest.fn(async () => ({ status: 'granted' })),
  requestPermissionsAsync: jest.fn(async () => ({ status: 'granted' })),
  getDevicePushTokenAsync: jest.fn(async () => ({ type: 'fcm', data: 'mock-fcm-token' })),
  getExpoPushTokenAsync: jest.fn(async () => ({ type: 'expo', data: 'ExponentPushToken[mock]' })),
  scheduleNotificationAsync: jest.fn(async () => 'mock-notification-id'),
  setNotificationChannelAsync: jest.fn(async () => { }),
  AndroidImportance: { DEFAULT: 3, HIGH: 4 },
  SchedulableTriggerInputTypes: { TIME_INTERVAL: 'timeInterval' },
}));
