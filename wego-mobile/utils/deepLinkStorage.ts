import AsyncStorage from "@react-native-async-storage/async-storage";

const KEY = "pendingInvite";
const PREMIUM_KEY = "pendingPremiumToken";

export async function saveInviteCode(
  inviteCode: string
) {

  await AsyncStorage.setItem(
    KEY,
    inviteCode
  );

}

export async function getInviteCode() {

  return await AsyncStorage.getItem(
    KEY
  );

}

export async function clearInviteCode() {

  await AsyncStorage.removeItem(
    KEY
  );

}

export async function savePremiumToken(token: string) {
  await AsyncStorage.setItem(PREMIUM_KEY, token);
}

export async function getPremiumToken() {
  return await AsyncStorage.getItem(PREMIUM_KEY);
}

export async function clearPremiumToken() {
  await AsyncStorage.removeItem(PREMIUM_KEY);
}
