import { getAuth } from 'firebase/auth';

const API_URL = process.env.EXPO_PUBLIC_API_URL;

export async function redeemPremiumQr(token: string): Promise<{ plan: string; planExpiresAt: string }> {
  const user = getAuth().currentUser;
  if (!user) throw new Error('Bạn cần đăng nhập để nhận Premium.');
  const idToken = await user.getIdToken();
  const response = await fetch(`${API_URL}/api/premium/redeem`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${idToken}` },
    body: JSON.stringify({ token }),
  });
  if (!response.ok) throw new Error((await response.text()) || 'Không thể sử dụng mã QR.');
  return response.json();
}
