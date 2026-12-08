import AsyncStorage from '@react-native-async-storage/async-storage';
import { Platform } from 'react-native';

/**
 * Storage adapter matching a key-value interface so MMKV can replace
 * AsyncStorage / localStorage in a custom dev build without changing callers.
 */
export interface KeyValueStorage {
  getItem(key: string): Promise<string | null>;
  setItem(key: string, value: string): Promise<void>;
  removeItem(key: string): Promise<void>;
  getJson<T>(key: string): Promise<T | null>;
  setJson<T>(key: string, value: T): Promise<void>;
}

const memoryFallback = new Map<string, string>();

async function readRaw(key: string): Promise<string | null> {
  if (Platform.OS === 'web' && typeof window !== 'undefined' && window.localStorage) {
    try {
      return window.localStorage.getItem(key);
    } catch {
      return memoryFallback.get(key) ?? null;
    }
  }
  try {
    return await AsyncStorage.getItem(key);
  } catch {
    return memoryFallback.get(key) ?? null;
  }
}

async function writeRaw(key: string, value: string): Promise<void> {
  if (Platform.OS === 'web' && typeof window !== 'undefined' && window.localStorage) {
    try {
      window.localStorage.setItem(key, value);
      return;
    } catch {
      memoryFallback.set(key, value);
      return;
    }
  }
  try {
    await AsyncStorage.setItem(key, value);
  } catch {
    memoryFallback.set(key, value);
  }
}

async function deleteRaw(key: string): Promise<void> {
  if (Platform.OS === 'web' && typeof window !== 'undefined' && window.localStorage) {
    try {
      window.localStorage.removeItem(key);
      return;
    } catch {
      memoryFallback.delete(key);
      return;
    }
  }
  try {
    await AsyncStorage.removeItem(key);
  } catch {
    memoryFallback.delete(key);
  }
}

export const storage: KeyValueStorage = {
  getItem: readRaw,
  setItem: writeRaw,
  removeItem: deleteRaw,
  async getJson<T>(key: string): Promise<T | null> {
    const raw = await readRaw(key);
    if (!raw) return null;
    try {
      return JSON.parse(raw) as T;
    } catch {
      return null;
    }
  },
  async setJson<T>(key: string, value: T): Promise<void> {
    await writeRaw(key, JSON.stringify(value));
  },
};

