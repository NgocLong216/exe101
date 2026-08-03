import { Ionicons } from '@expo/vector-icons';
import { BlurView } from 'expo-blur';
import React, { useEffect, useRef, useState } from 'react';
import {
  AlertButton,
  AlertOptions,
  Animated,
  Easing,
  Modal,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  useColorScheme,
  View,
} from 'react-native';

type AlertConfig = {
  title: string;
  message?: string;
  buttons: AlertButton[];
  options?: AlertOptions;
};

type Listener = (config: AlertConfig) => void;
let listener: Listener | null = null;
let waitingAlert: AlertConfig | null = null;

/** Drop-in replacement for React Native's Alert API, rendered by AppAlertProvider. */
export const Alert = {
  alert(title: string, message?: string, buttons?: AlertButton[], options?: AlertOptions) {
    const config = {
      title,
      message,
      buttons: buttons?.length ? buttons : [{ text: 'OK' }],
      options,
    };

    if (listener) listener(config);
    else waitingAlert = config;
  },
};

export function AppAlertProvider() {
  const colorScheme = useColorScheme();
  const dark = colorScheme === 'dark';
  const [config, setConfig] = useState<AlertConfig | null>(null);
  const [visible, setVisible] = useState(false);
  const opacity = useRef(new Animated.Value(0)).current;
  const scale = useRef(new Animated.Value(0.9)).current;
  const translateY = useRef(new Animated.Value(18)).current;

  useEffect(() => {
    listener = (next) => {
      setConfig(next);
      setVisible(true);
    };
    if (waitingAlert) {
      const pending = waitingAlert;
      waitingAlert = null;
      listener(pending);
    }
    return () => {
      listener = null;
    };
  }, []);

  useEffect(() => {
    if (!visible) return;
    opacity.setValue(0);
    scale.setValue(0.9);
    translateY.setValue(18);
    Animated.parallel([
      Animated.timing(opacity, { toValue: 1, duration: 190, easing: Easing.out(Easing.cubic), useNativeDriver: true }),
      Animated.spring(scale, { toValue: 1, damping: 18, stiffness: 210, mass: 0.8, useNativeDriver: true }),
      Animated.spring(translateY, { toValue: 0, damping: 19, stiffness: 220, mass: 0.8, useNativeDriver: true }),
    ]).start();
  }, [opacity, scale, translateY, visible]);

  const close = (button?: AlertButton) => {
    Animated.parallel([
      Animated.timing(opacity, { toValue: 0, duration: 140, useNativeDriver: true }),
      Animated.timing(scale, { toValue: 0.96, duration: 140, useNativeDriver: true }),
    ]).start(() => {
      setVisible(false);
      setConfig(null);
      button?.onPress?.();
    });
  };

  if (!config) return null;

  const destructive = config.buttons.some((button) => button.style === 'destructive');
  const normalizedTitle = config.title.toLocaleLowerCase();
  const isError = destructive || /(error|failed|failure|unable|could not|incomplete|unavailable|lỗi|thất bại|không thể)/i.test(normalizedTitle);
  const isSuccess = /(success|successful|thành công)/i.test(normalizedTitle);
  const isWarning = !isError && !isSuccess && /(warning|confirm|delete|remove|leave|choose|select|cảnh báo|xác nhận|xóa|rời|chọn)/i.test(normalizedTitle);
  const icon: keyof typeof Ionicons.glyphMap = isError
    ? 'alert-circle-outline'
    : isSuccess
      ? 'checkmark-circle-outline'
      : isWarning
        ? 'warning-outline'
        : 'information-circle-outline';
  const accent = isError ? '#EF4444' : isSuccess ? '#22C55E' : isWarning ? '#F59E0B' : '#3B82F6';
  const verticalButtons = config.buttons.length > 2;

  return (
    <Modal
      transparent
      visible={visible}
      animationType="none"
      statusBarTranslucent
      onRequestClose={() => {
        if (config.options?.cancelable !== false) close(config.buttons.find((button) => button.style === 'cancel'));
      }}
    >
      <View style={styles.overlay} accessibilityViewIsModal>
        <Animated.View style={[StyleSheet.absoluteFill, { opacity }]}>
          <Pressable
            style={StyleSheet.absoluteFill}
            disabled={config.options?.cancelable === false}
            onPress={() => close(config.buttons.find((button) => button.style === 'cancel'))}
          >
            <BlurView intensity={Platform.OS === 'ios' ? 22 : 12} tint="dark" style={StyleSheet.absoluteFill} />
            <View style={styles.scrim} />
          </Pressable>
        </Animated.View>

        <Animated.View
          style={[
            styles.card,
            dark && styles.cardDark,
            { opacity, transform: [{ scale }, { translateY }] },
          ]}
        >
          <View style={[styles.iconWrap, { backgroundColor: `${accent}18` }]}>
            <Ionicons name={icon} size={28} color={accent} />
          </View>
          <Text style={[styles.title, dark && styles.textDark]}>{config.title}</Text>
          {!!config.message && <Text style={[styles.message, dark && styles.messageDark]}>{config.message}</Text>}

          <View style={[styles.actions, verticalButtons && styles.actionsVertical]}>
            {config.buttons.map((button, index) => {
              const isCancel = button.style === 'cancel';
              const isDestructive = button.style === 'destructive';
              const primary = !isCancel && (isDestructive || index === config.buttons.length - 1);
              const buttonColor = isDestructive ? '#EF4444' : '#22C55E';
              return (
                <Pressable
                  key={`${button.text ?? 'OK'}-${index}`}
                  accessibilityRole="button"
                  onPress={() => close(button)}
                  style={({ pressed }) => [
                    styles.button,
                    verticalButtons && styles.buttonVertical,
                    primary && { backgroundColor: buttonColor, borderColor: buttonColor },
                    dark && !primary && styles.buttonDark,
                    pressed && styles.buttonPressed,
                  ]}
                >
                  <Text style={[styles.buttonText, dark && !primary && styles.textDark, primary && styles.primaryButtonText]}>
                    {button.text ?? 'OK'}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        </Animated.View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  overlay: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 24 },
  scrim: { ...StyleSheet.absoluteFillObject, backgroundColor: 'rgba(15, 23, 42, 0.48)' },
  card: {
    width: '100%', maxWidth: 380, alignItems: 'center', borderRadius: 28, paddingHorizontal: 22,
    paddingTop: 26, paddingBottom: 20, backgroundColor: '#FFFFFF',
    shadowColor: '#000', shadowOffset: { width: 0, height: 18 }, shadowOpacity: 0.22, shadowRadius: 28, elevation: 20,
  },
  cardDark: { backgroundColor: '#172033', borderWidth: 1, borderColor: '#273449' },
  iconWrap: { width: 58, height: 58, borderRadius: 20, alignItems: 'center', justifyContent: 'center', marginBottom: 16 },
  title: { color: '#111827', fontSize: 20, lineHeight: 27, fontWeight: '800', textAlign: 'center', letterSpacing: -0.3 },
  message: { color: '#64748B', fontSize: 15, lineHeight: 22, textAlign: 'center', marginTop: 8 },
  textDark: { color: '#F8FAFC' },
  messageDark: { color: '#AAB7CA' },
  actions: { flexDirection: 'row', width: '100%', gap: 10, marginTop: 24 },
  actionsVertical: { flexDirection: 'column' },
  button: { flex: 1, minHeight: 48, borderRadius: 15, borderWidth: 1, borderColor: '#E2E8F0', alignItems: 'center', justifyContent: 'center', paddingHorizontal: 12 },
  buttonVertical: { flex: 0, width: '100%' },
  buttonDark: { borderColor: '#344258', backgroundColor: '#202C40' },
  buttonPressed: { opacity: 0.78, transform: [{ scale: 0.98 }] },
  buttonText: { color: '#334155', fontSize: 15, fontWeight: '700', textAlign: 'center' },
  primaryButtonText: { color: '#FFFFFF' },
});
