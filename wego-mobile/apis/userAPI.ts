import { getAuth } from 'firebase/auth';

const API_URL = process.env.EXPO_PUBLIC_API_URL;

export type CurrentUserProfile = {
  firebaseUid: string;
  name?: string;
  email?: string;
  avatar?: string;
  language?: AppLanguage;
  plan?: string;
  planExpiresAt?: string | null;
};

export type AppLanguage = 'en' | 'vi';

export async function getCurrentUserProfile(): Promise<CurrentUserProfile> {
  const user = getAuth().currentUser;
  if (!user) throw new Error('You must be logged in.');
  const token = await user.getIdToken();
  const response = await fetch(`${API_URL}/api/users/me`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!response.ok) throw new Error('Could not load your membership.');
  return response.json();
}

export function hasActivePlus(profile?: CurrentUserProfile | null) {
  if (!profile || !['PLUS', 'PREMIUM'].includes((profile.plan || '').toUpperCase())) return false;
  if (!profile.planExpiresAt) return false;
  return new Date(profile.planExpiresAt).getTime() > Date.now();
}

export async function updateLanguage(language: AppLanguage): Promise<AppLanguage> {
  const user = getAuth().currentUser;
  if (!user) throw new Error('You must be logged in.');
  const token = await user.getIdToken();
  const response = await fetch(`${API_URL}/api/users/language`, {
    method: 'PATCH',
    headers: {
      Authorization: `Bearer ${token}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ language }),
  });
  if (!response.ok) throw new Error('Could not save your language.');
  const data = await response.json();
  return data.language === 'vi' ? 'vi' : 'en';
}
