import { redeemPremiumQr } from '@/apis/premiumAPI';
import { useAuth } from '@/auth0/AuthContext';
import { Alert } from '@/components/ui/app-alert';
import { router, useLocalSearchParams } from 'expo-router';
import { useEffect, useRef } from 'react';
import { ActivityIndicator, Text, View } from 'react-native';
import { clearPremiumToken, savePremiumToken } from '@/utils/deepLinkStorage';

export default function PremiumRedeemScreen() {
  const { user, loading } = useAuth();
  const { token } = useLocalSearchParams<{ token?: string }>();
  const started = useRef(false);

  useEffect(() => {
    if (loading || started.current) return;
    if (!user) {
      if (token) void savePremiumToken(token).then(() => {
        Alert.alert('Đăng nhập', 'Vui lòng đăng nhập để nhận Premium.');
        router.replace('/login');
      });
      return;
    }
    if (!token) {
      Alert.alert('Lỗi', 'Mã QR không hợp lệ.');
      router.replace('/(tabs)/profile');
      return;
    }
    started.current = true;
    void clearPremiumToken();
    redeemPremiumQr(token)
      .then(({ planExpiresAt }) => Alert.alert('Thành công', `Tài khoản đã được nâng cấp Premium đến ${new Date(planExpiresAt).toLocaleDateString('vi-VN')}.`))
      .catch((error) => Alert.alert('Không thể kích hoạt', error instanceof Error ? error.message : 'Vui lòng thử lại.'))
      .finally(() => router.replace('/(tabs)/profile'));
  }, [loading, token, user]);

  return <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', gap: 12 }}><ActivityIndicator size="large" /><Text>Đang kích hoạt Premium...</Text></View>;
}
